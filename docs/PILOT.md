# TASK-039 lab pilot

This procedure is for the first live-device pilot. It does not authorize
production-network polling or changes to network equipment.

## Scope and authorization

- Start with 10 devices from the isolated lab, spanning multiple vendors and
  both SNMPv2c and SNMPv3.
- Record vendor, model, firmware, protocol, address, site, and assigned owner
  in the approved lab inventory. Do not put community strings, usernames,
  authentication keys, privacy keys, or tokens in this record.
- Before polling, record the exact target list and an approved start/end window
  with timezone. Use ISO 8601 timestamps with an explicit UTC offset; retain
  the original offset and also record UTC for comparison across timezones.
- Configure SNMP credentials only through MibPulse's authenticated device
  management UI. Verify the app stores credentials encrypted and does not
  return them in API responses.
- Use read-only SNMP access. Do not reboot, unplug, reconfigure, or otherwise
  change devices as part of this pilot.
- Take and verify a current application backup before using a persistent
  pilot deployment. Keep the pilot data separate from production.

## Procedure

1. Record the source commit, deployment environment, test operator, target
   inventory reference, and approved window. Confirm all targets are lab
   addresses and that no production devices are selected.
2. Confirm `/health/ready/` returns 200 and all required workers are healthy.
   Confirm the durable Redis queue and database have adequate capacity.
3. Add the 10 devices and credentials through the UI. Check that invalid
   credentials and unreachable targets produce sanitized errors. Confirm
   device changes appear in the audit log.
4. Start normal polling at the documented defaults: device/interface status
   every 30 seconds, traffic every 60 seconds, and hardware metrics every 300
   seconds where supported. Do not raise concurrency or shorten intervals for
   this initial pilot.
5. Observe for at least 30 minutes. Check that every reachable device reports
   status, known interfaces are represented, traffic samples appear within
   five minutes, unsupported optional MIBs do not create false zero values,
   and one unreachable device does not delay polling of the others.
6. For a lab-only outage test, use a device explicitly designated safe to
   disconnect by the lab owner. Confirm a device-down alert opens within two
   minutes, email/Telegram delivery reaches the configured test recipients,
   Telegram acknowledgement updates the alert, and recovery resolves the
   alert after the configured stability period. Restore connectivity
   immediately after observing the alert. If no device is approved for an
   outage test, verify alert delivery using a non-disruptive simulated
   condition and record that physical outage behavior remains unverified.
7. Stop the pilot at the approved end time. Export only redacted evidence:
   per-device reachability/sample counts, poll-cycle durations and failures,
   alert and delivery timestamps, acknowledgement history, and relevant
   worker health. Never include secrets, customer data, or raw credentials.
8. Record pass/fail/not-tested for each check, every incident, and the
   operator's decision. Deactivate pilot records if the lab is not continuing
   to use them; retain any required audit history.

## Stop conditions

Stop polling immediately if a target is not in the approved lab inventory, the
poller affects device responsiveness, polling misses a cycle, the durable
stream grows without draining, database capacity becomes constrained,
credentials appear in logs or responses, an unexpected alert is delivered to
a non-test recipient, or the approved window expires. Preserve redacted logs
and notify the lab owner before resuming.

## Pilot evidence

Store a dated, access-controlled run record outside version control. Use this
template; do not add credentials or customer information:

| Field | Value |
|---|---|
| Source commit | |
| Deployment/build | |
| Operator | |
| Lab inventory reference | |
| Approved window (local ISO 8601 with offset) | |
| Window in UTC | |
| Devices tested by vendor/protocol | |
| Reachable / unreachable | |
| Poll cycles / missed cycles | |
| Maximum and p95 cycle duration | |
| Samples persisted / stream pending | |
| Traffic visible within five minutes | |
| Alert latency | |
| Email/Telegram test delivery | |
| Telegram acknowledgement | |
| Audit and secret-redaction checks | |
| Incidents and stop conditions | |
| Result and approver | |

## Release gate

The pilot is evidence for device compatibility, not a waiver of the MVP release
criteria. Do not release until the [test plan](./TEST_PLAN.md) release gate is
satisfied, including the documented 24-hour 1,000-device load run, alert
latency, service-restart queue preservation, real Telegram delivery, and
remaining interface and operational checks. Record explicit evidence for each
gate. This runbook does not mark a check as passed.
