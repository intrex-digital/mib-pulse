"""At-least-once Redis Streams consumer for metric persistence."""

import asyncio
import logging
import re
import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime
from decimal import Decimal
from functools import reduce
from operator import or_

from apps.metrics.models import MetricSample
from asgiref.sync import sync_to_async
from django.db import close_old_connections, transaction
from django.db.models import F, Q, Window
from django.db.models.functions import RowNumber
from redis.asyncio import Redis
from redis.exceptions import ResponseError

from workers.alert_evaluator import evaluate_metric_samples
from workers.counters import counter_delta
from workers.metrics_stream import RAW_METRIC_STREAM, RawMetricSample

LOGGER = logging.getLogger(__name__)
METRIC_WRITER_GROUP = "metric-sample-writer"
DEFAULT_BATCH_SIZE = 500
MAX_BATCH_SIZE = 1000
READ_BLOCK_MILLISECONDS = 5000
PENDING_IDLE_MILLISECONDS = 60_000
_INTEGER = re.compile(r"^(?:0|[1-9][0-9]*|-[1-9][0-9]*)$")
_MAX_UNSIGNED_INTEGER_DIGITS = 20
StreamEntry = tuple[str, Mapping[str, str]]
SampleEntry = tuple[str, RawMetricSample]


class MetricStreamConsumer:
    """Persists stream batches before acknowledging and deleting their entries."""

    def __init__(
        self,
        client: Redis,
        *,
        consumer_name: str,
        batch_size: int = DEFAULT_BATCH_SIZE,
    ) -> None:
        if not consumer_name.strip():
            raise ValueError("A Redis consumer name is required.")
        if not 1 <= batch_size <= MAX_BATCH_SIZE:
            raise ValueError(f"Batch size must be between 1 and {MAX_BATCH_SIZE}.")
        self._client = client
        self.consumer_name = consumer_name
        self.batch_size = batch_size
        self._group_ready = False

    async def ensure_group(self) -> None:
        if self._group_ready:
            return
        try:
            await self._client.xgroup_create(
                name=RAW_METRIC_STREAM,
                groupname=METRIC_WRITER_GROUP,
                id="0-0",
                mkstream=True,
            )
        except ResponseError as error:
            if "BUSYGROUP" not in str(error):
                raise
        self._group_ready = True

    async def process_once(self) -> int:
        await self.ensure_group()
        entries = await self._read_entries()
        if not entries:
            return 0

        valid_entries: list[SampleEntry] = []
        entry_ids: list[str] = []
        for entry_id, fields in entries:
            entry_ids.append(entry_id)
            try:
                sample = parse_raw_metric_sample(fields)
            except (KeyError, TypeError, ValueError) as error:
                LOGGER.error(
                    "Metric stream entry rejected",
                    extra={
                        "entry_id": entry_id,
                        "failure_type": type(error).__name__,
                    },
                )
                continue
            valid_entries.append((entry_id, sample))

        if valid_entries:
            await sync_to_async(
                persist_metric_entries,
                thread_sensitive=True,
            )(valid_entries)

        pipeline = self._client.pipeline(transaction=True)
        pipeline.xack(RAW_METRIC_STREAM, METRIC_WRITER_GROUP, *entry_ids)
        pipeline.xdel(RAW_METRIC_STREAM, *entry_ids)
        await pipeline.execute()
        return len(entries)

    async def run(self, stop_event: asyncio.Event) -> None:
        await self.ensure_group()
        LOGGER.info(
            "Metric stream consumer started",
            extra={
                "stream": RAW_METRIC_STREAM,
                "consumer_group": METRIC_WRITER_GROUP,
                "consumer_name": self.consumer_name,
                "batch_size": self.batch_size,
            },
        )
        while not stop_event.is_set():
            await self.process_once()
        LOGGER.info("Metric stream consumer stopped")

    async def _read_entries(self) -> list[StreamEntry]:
        pending = await self._client.xautoclaim(
            name=RAW_METRIC_STREAM,
            groupname=METRIC_WRITER_GROUP,
            consumername=self.consumer_name,
            min_idle_time=PENDING_IDLE_MILLISECONDS,
            start_id="0-0",
            count=self.batch_size,
        )
        if pending[1]:
            return pending[1]

        response = await self._client.xreadgroup(
            groupname=METRIC_WRITER_GROUP,
            consumername=self.consumer_name,
            streams={RAW_METRIC_STREAM: ">"},
            count=self.batch_size,
            block=READ_BLOCK_MILLISECONDS,
        )
        return [
            (entry_id, fields)
            for _, stream_entries in response
            for entry_id, fields in stream_entries
        ]


def parse_raw_metric_sample(fields: Mapping[str, str]) -> RawMetricSample:
    if fields.get("schema_version") != "1":
        raise ValueError("Unsupported metric sample schema version.")

    def parse_integer(name: str, *, optional: bool = False) -> int | None:
        value = fields.get(name)
        if optional and value == "":
            return None
        if (
            not isinstance(value, str)
            or len(value) > _MAX_UNSIGNED_INTEGER_DIGITS
            or not _INTEGER.fullmatch(value)
        ):
            raise ValueError(f"Metric field {name} must be a supported integer.")
        return int(value)

    timestamp = fields.get("observed_at")
    if not isinstance(timestamp, str):
        raise ValueError("Metric sample timestamp is required.")
    observed_at = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    interface_id = parse_integer("interface_id", optional=True)
    counter_bits = parse_integer("counter_bits", optional=True)
    sys_uptime = parse_integer("sys_uptime", optional=True)
    metric = fields.get("metric")
    if not isinstance(metric, str):
        raise ValueError("Metric sample name is required.")
    device_id = parse_integer("device_id")
    value = parse_integer("value")
    if device_id is None or value is None:
        raise ValueError("Metric sample device ID and value are required.")
    return RawMetricSample(
        device_id=device_id,
        interface_id=interface_id,
        metric=metric,
        value=value,
        observed_at=observed_at,
        counter_bits=counter_bits,
        sys_uptime=sys_uptime,
    )


def persist_metric_entries(entries: Sequence[SampleEntry]) -> None:
    close_old_connections()
    try:
        with transaction.atomic():
            sample_ids = [
                uuid.uuid5(
                    uuid.NAMESPACE_URL,
                    f"{RAW_METRIC_STREAM}:{entry_id}",
                )
                for entry_id, _ in entries
            ]
            existing_ids = set(
                MetricSample.objects.filter(id__in=sample_ids).values_list(
                    "id",
                    flat=True,
                )
            )
            unseen_entries = [
                (entry, sample_id)
                for entry, sample_id in zip(entries, sample_ids, strict=True)
                if sample_id not in existing_ids
            ]
            if not unseen_entries:
                return

            new_entries = [entry for entry, _ in unseen_entries]
            latest = _latest_samples_for_entries(new_entries)
            records = []
            for (_, sample), sample_id in unseen_entries:
                key = _series_key(sample)
                previous = latest.get(key)
                delta_value: Decimal | None = None
                counter_reset = False
                counter_wrapped = False
                if (
                    previous is not None
                    and sample.counter_bits is not None
                    and previous.counter_bits is not None
                ):
                    try:
                        delta = counter_delta(previous, sample)
                    except ValueError as error:
                        LOGGER.warning(
                            "Counter delta omitted for out-of-order or incompatible sample",
                            extra={
                                "device_id": sample.device_id,
                                "metric": sample.metric,
                                "failure_type": type(error).__name__,
                            },
                        )
                    else:
                        if delta.value is not None:
                            delta_value = Decimal(delta.value)
                        counter_reset = delta.reset
                        counter_wrapped = delta.wrapped

                records.append(
                    MetricSample(
                        id=sample_id,
                        observed_at=sample.observed_at,
                        device_id=sample.device_id,
                        interface_id=sample.interface_id,
                        metric=sample.metric,
                        value=Decimal(sample.value),
                        schema_version=1,
                        counter_bits=sample.counter_bits,
                        sys_uptime=sample.sys_uptime,
                        delta_value=delta_value,
                        counter_reset=counter_reset,
                        counter_wrapped=counter_wrapped,
                    )
                )
                if previous is None or sample.observed_at > previous.observed_at:
                    latest[key] = sample

            MetricSample.objects.bulk_create(
                records,
                batch_size=MAX_BATCH_SIZE,
                ignore_conflicts=True,
            )
            evaluate_metric_samples(records)
    finally:
        close_old_connections()


def _latest_samples_for_entries(
    entries: Sequence[SampleEntry],
) -> dict[tuple[int, int | None, str], RawMetricSample]:
    conditions = []
    for _, sample in entries:
        condition = Q(device_id=sample.device_id, metric=sample.metric)
        if sample.interface_id is None:
            condition &= Q(interface_id__isnull=True)
        else:
            condition &= Q(interface_id=sample.interface_id)
        conditions.append(condition)
    series_filter = reduce(or_, conditions)
    rows = (
        MetricSample.objects.filter(series_filter)
        .annotate(
            series_row=Window(
                expression=RowNumber(),
                partition_by=(
                    F("device_id"),
                    F("interface_id"),
                    F("metric"),
                ),
                order_by=F("observed_at").desc(),
            )
        )
        .filter(series_row=1)
    )
    return {
        (row.device_id, row.interface_id, row.metric): RawMetricSample(
            device_id=row.device_id,
            interface_id=row.interface_id,
            metric=row.metric,
            value=int(row.value),
            observed_at=row.observed_at,
            counter_bits=row.counter_bits,
            sys_uptime=row.sys_uptime,
        )
        for row in rows
    }


def _series_key(sample: RawMetricSample) -> tuple[int, int | None, str]:
    return sample.device_id, sample.interface_id, sample.metric
