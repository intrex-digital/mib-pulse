# Design System

How MibPulse should look and feel.

**Status:** Draft, 2026-12-23. Items marked *(proposed)* need your confirmation.

## Style

Modern, minimal, professional. A network operations tool: problems stand out,
healthy things stay quiet, and there is little decoration.

## Typography

Inter for the interface, JetBrains Mono for IPs, MACs, serials, OIDs, logs and
configs. Both are bundled, so the app works without internet access. Numbers in
tables and graphs use tabular figures.

| Use | Size / line height | Weight |
| --- | --- | --- |
| Wallboard number | 48 / 56 px | 700 |
| Page title | 24 / 32 px | 600 |
| Section title | 18 / 28 px | 600 |
| Body | 14 / 20 px | 400 |
| Table and helper text | 13 / 18 px | 400 |
| Label | 12 / 16 px | 500 |
| Code and logs | 13 / 20 px | 400, mono |

## Colors

Use token names in code, never raw values. Dark is the default theme *(proposed)*;
light is available.

| Token | Light | Dark |
| --- | --- | --- |
| `primary` | #4F46E5 | #818CF8 |
| `on-primary` | #FFFFFF | #0F172A |
| `background` | #F8FAFC | #0B1120 |
| `surface` | #FFFFFF | #111827 |
| `border` | #E2E8F0 | #1F2937 |
| `text` | #0F172A | #E2E8F0 |
| `muted` | #64748B | #94A3B8 |
| `success` | #15803D | #4ADE80 |
| `warning` | #B45309 | #FBBF24 |
| `major` | #C2410C | #FB923C |
| `danger` | #B91C1C | #F87171 |
| `info` | #1D4ED8 | #60A5FA |
| `chart-rx` | #0E7490 | #22D3EE |
| `chart-tx` | #7E22CE | #C084FC |

#6366F1 is the brand accent, for icons and highlights. Filled buttons and links in
the light theme use #4F46E5, because white text on #6366F1 falls just short of the
accessibility contrast minimum.

## Status

Every status shows colour, icon and word together.

| Status | Token | Icon (Lucide) | Meaning |
| --- | --- | --- | --- |
| Up | `success` | `circle-check` | Working |
| Warning | `warning` | `triangle-alert` | Needs attention soon |
| Major | `major` | `circle-alert` | Service degraded |
| Down | `danger` | `circle-x` | Not working |
| Acknowledged | `info` | `eye` | Someone is handling it |
| Suppressed | `muted` | `bell-off` | Hidden behind a root cause |
| Maintenance | `muted` | `wrench` | Planned work |
| Unknown | `muted` | `circle-help` | No recent data |

Old data is never shown as healthy. Show the last update time and mark it Unknown.

ONU faults are named in words: LOS, Dying gasp, LOFi, Admin down.

## Weather Map Scale *(proposed defaults, editable)*

| Utilization | Color | Line |
| --- | --- | --- |
| 0 to 49% | `success` | Solid |
| 50 to 74% | `warning` | Solid |
| 75 to 89% | `major` | Solid |
| 90 to 100% | `danger` | Solid, pulsing |
| Link down | `danger` | Dashed, with a cross icon |
| No data | `muted` | Dotted |

Each link also shows its percentage or rate as text.

## Spacing and Shape

- Spacing steps: 4, 8, 12, 16, 24, 32 px
- Cards: 12 px radius, 1 px border, 16 px padding, no heavy shadow
- Buttons and inputs: 8 px radius, 36 px high on desktop, 44 px on touch screens
- Icons: Lucide, 18 px

## Layout

- Top bar: name, global search, active alert count, theme switch, user menu
- Left sidebar: 240 px, collapses to icons
- Content: page title, one-line description, filters, results
- Detail pages: status header, then tabs

| Screen | Behaviour |
| --- | --- |
| Phone (under 768 px) | Menu drawer; tables become cards; alerts first |
| Tablet and laptop | Collapsed or full sidebar |
| TV wallboard | No sidebar, larger type, auto-cycle, readable across a room |

Global search finds a device, IP, MAC, ONU serial or client.

## Buttons

| Type | Look | Use |
| --- | --- | --- |
| Primary | Filled `primary` | The main action, one per view |
| Secondary | Bordered, `surface` fill | Other actions |
| Destructive | Filled `danger`, text `on-primary` | Delete, reboot, reset, port shutdown |
| Ghost | No border | Toolbar and table row actions |

## Components

- **Cards:** dashboard numbers and grouped settings.
- **Tables:** sticky header, search, filters, sorting, 36 px rows, paging.
- **Graphs:** units on axes, time range picker, values on hover. Rx is a solid line
  and Tx a dashed line, so colour is not the only difference.
- **Confirmation dialog:** names the device and port and says what will happen. The
  button repeats the verb, such as "Reset ONU". Cancel is focused by default.
- **Client details:** masked for roles without permission.

## UX Requirements

- **Mobile responsive:** technicians can check alerts and ONUs on a phone.
- **Loading:** skeleton rows for tables, progress for long tasks.
- **Empty:** say why it is empty and offer the next action.
- **Error:** say what failed, why if known, and what to try.
- **Live updates:** never move rows or reset scroll while someone is reading.
- **Connection lost:** show a banner and the time of the last data.
- **Accessible forms:** visible labels, inline errors, full keyboard use, visible
  focus ring, contrast of at least 4.5:1 for text.
- **Motion:** 150 ms; pulsing and animation stop when reduced motion is set.
- **Time:** shown in the user's time zone, with relative time such as "4 min ago".

## Telegram Messages

- First line: status word, device and fault.
- Then: location, start time, affected ONU or client count.
- Buttons: Ack, Mute, Optics.
- One message per incident, edited when acknowledged or resolved.

## Writing Style

- Plain words and sentence case.
- Buttons start with a verb.
- Warnings state the consequence: "This disconnects 24 clients."
