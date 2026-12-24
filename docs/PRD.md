# Product Requirements Document

**Status:** Draft, 2026-12-23. Items marked *(proposed)* need your confirmation.

## Product

MibPulse: a network monitoring system built on SNMP, to be developed by Intrex Digital Hub.

## Problem

Running a fibre and IP network means watching routers, switches, firewalls, OLTs, ONUs,
servers and power equipment from different vendors. When device status, fibre light
levels, subscriber records and alerts are not joined together:

- faults are found late, often when a customer calls
- one fibre cut or power outage raises a flood of alerts
- technicians must search for which client an ONU belongs to
- address use and configuration changes go untracked

## Target Users

The team that runs our own network.

| User | Main need |
| --- | --- |
| Super Admin | Manage users, access and system settings |
| NOC Lead | See network health and act on alerts |
| Fiber Tech | Find faulty ONUs and links, with client details |
| IPAM Manager | Plan and track IP addresses |
| Read-Only Viewer | View dashboards and maps |

## Goal

One place that shows the health of the whole network, finds the likely cause of a
fault and tells the right person, with the affected clients, before they call.

## Scale

- 500 to 1,000 devices
- OLTs from several vendors
- One organisation: our own network
- Polling: device and interface up/down every 30 s, traffic, errors and
  discards every 60 s, CPU/memory/temperature every 5 min; optical levels every
  5 min *(proposed)*

## Core Features

| # | Feature | What | Why |
| --- | --- | --- | --- |
| 1 | Telemetry and discovery | SNMP v1, v2c and v3 polling and traps, gNMI, NETCONF, NetFlow, IPFIX, sFlow, MIB and OID tools, device templates | Monitor any vendor's device and see who uses the bandwidth |
| 2 | Interface and hardware health | Live traffic, errors, CPU, memory, disks, transceivers, fans, power, temperature, UPS | Spot failing hardware and full links early |
| 3 | OLT, ONU and subscribers | ONU status and light levels, LOS and dying-gasp grouping, Google Sheets and RADIUS sync | Tell fibre cuts from power outages and know which clients are affected |
| 4 | Topology and weather maps | Automatic L2/L3 maps, live weather maps, map editor, remote pollers | See where the problem is and what it affects |
| 5 | Path diagnostics | Ping, traceroute, MTR, path MTU, TCP, HTTP, DNS and jitter tests | Troubleshoot without switching tools |
| 6 | DNS, mail and domain | Lookups, DNSSEC, SPF, DKIM, DMARC, expiry and blacklist checks | Catch mail and domain problems before users do |
| 7 | Routing and BGP | IP, MAC and ASN lookups, prefixes, peers, RPKI, route alerts, Looking Glass | Detect hijacks, leaks and unstable routes |
| 8 | Public IP planner (IPAM) | IPv4 and IPv6 inventory, ownership, conflict checks, assign and release | Avoid duplicate addresses and full pools |
| 9 | Security and configuration | Config backup and change diffs, syslog and traps, time, port, community and certificate checks | Recover quickly and notice unapproved changes |
| 10 | Alerting and automation | Telegram bot, other alert channels, root-cause suppression, baselines, diagnostics, approved fixes | Act on one useful alert instead of many |
| 11 | Users and access | Roles, SSO, MFA, limits by site or OLT, hidden client details, audit trail, two-person approval | Protect the network and client data |
| 12 | Dashboards and embeds | Custom dashboards, TV wallboards, status pages, secure embeds | Share status without giving full access |

## MVP *(proposed)*

The first release proves monitoring and alerting work reliably.

- Login, roles and audit log
- Add and discover devices
- SNMP v2c and v3 polling and trap receiving
- Live interface traffic and history graphs
- Device and interface up/down
- CPU, memory and temperature where the device reports them
- Keep raw metrics 30 days, compress them after 7 days, and keep hourly and
  daily summaries for 2 years
- Telegram and email alerts with acknowledge
- One dashboard

Later releases, in order:

1. OLT and ONU monitoring, Google Sheets and RADIUS sync, full Telegram bot
2. Topology and weather maps
3. IPAM and configuration backup
4. Flow analytics, gNMI and NETCONF, BGP, diagnostics, DNS checks and automation

SNMP v1 support and the remaining items follow in the release where they fit.

## Requirements That Apply Everywhere

- Changes to devices need permission, confirmation and an audit entry.
- Passwords, community strings and keys are stored encrypted and never logged.
- Client contact details are shown only to roles that need them.
- Automated fixes are off until an administrator turns them on.
- A failed Google Sheets or RADIUS sync never wipes existing records.
- Runs on our own server with Docker.

## Out of Scope *(proposed)*

- Tenant or reseller isolation
- Billing and customer payments
- Replacing the RADIUS server or changing subscriber accounts
- Native mobile apps
- Blocking DDoS attacks (MibPulse detects and alerts only)
- Selling MibPulse as a hosted service

## Success Criteria *(proposed targets)*

For the MVP, a user should be able to:

1. Add a device and see its traffic within 5 minutes
2. Monitor 1,000 devices without missed polling cycles
3. Get an alert within 2 minutes of a device or link going down
4. Acknowledge an alert from Telegram
5. See who changed what in the audit log

After later releases, a user should also be able to:

6. Get one grouped alert, not one per ONU, for a fibre cut
7. See the client name and contact for a faulty ONU
8. Find a duplicate IP or nearly full pool
9. See what changed in a device configuration

## Open Questions

- Which OLT brands, models and firmware versions, in order of priority?
- How many ONUs, and are they counted in the 500 to 1,000 devices?
- What is the target date for the first release?
- Who may see client details in Telegram groups?
- Will the Looking Glass be open to the public?
