"""Counter delta calculation with explicit wrap and reset handling."""

from dataclasses import dataclass

from workers.metrics_stream import RawMetricSample

COUNTER_WIDTHS = frozenset({32, 64})


@dataclass(frozen=True)
class CounterDelta:
    value: int | None
    wrapped: bool = False
    reset: bool = False


def counter_delta(
    previous: RawMetricSample,
    current: RawMetricSample,
) -> CounterDelta:
    if (
        previous.device_id != current.device_id
        or previous.interface_id != current.interface_id
        or previous.metric != current.metric
    ):
        raise ValueError("Counter samples must identify the same metric.")
    width = previous.counter_bits
    if width is None or width not in COUNTER_WIDTHS:
        raise ValueError("Counter samples must declare a 32-bit or 64-bit width.")
    if current.counter_bits != width:
        raise ValueError("Counter width cannot change between adjacent samples.")
    if current.observed_at <= previous.observed_at:
        raise ValueError("Counter sample timestamps must be strictly increasing.")

    if (
        previous.sys_uptime is not None
        and current.sys_uptime is not None
        and current.sys_uptime < previous.sys_uptime
    ):
        return CounterDelta(value=None, reset=True)

    if current.value >= previous.value:
        return CounterDelta(value=current.value - previous.value)

    modulus = 1 << width
    if previous.value >= (modulus * 3 // 4) and current.value <= (modulus // 4):
        return CounterDelta(
            value=modulus - previous.value + current.value,
            wrapped=True,
        )
    return CounterDelta(value=None, reset=True)
