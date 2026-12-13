# WMATA Arrival Display

A minimalist, always-on Metrobus and optional Metrorail arrival board for any
machine capable of running Python 3.13. One Python process centrally polls WMATA,
stores last-good data in SQLite, and serves lightweight dashboard pages to every
screen on the LAN.

The dashboard intentionally distinguishes **fresh live**, **stale live**, and
**scheduled fallback** arrivals. It never declares that a bus served a stop based
only on a scheduled time passing.

## Quick start

Python 3.13 is required.

```bash
python3.13 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[test]'
cp .env.example .env
python run.py
```

Open `http://127.0.0.1:8080/admin` to configure stops and
`http://127.0.0.1:8080/dashboard/home` for the default display. With the default
`WMATA_BIND=0.0.0.0`, use the server's LAN IP from another device.

The WMATA API key can be entered in the admin interface or supplied through
`WMATA_API_KEY` in `.env`. Environment configuration takes precedence after an
application restart.

## What is included

- Multiple profiles and stable URLs (`/dashboard/home`, `/dashboard/office`, …)
- Row and grouped stop-card layouts
- LCD light/dark, monochrome e-Ink, and color e-Ink modes
- Bus stop discovery, route/direction/TripHeadsign selection, editing, ordering,
  disabling, and deletion
- Metrorail station discovery and mixed bus/rail boards
- Configurable arrival count, minute wording, near-arrival term, scheduled/stale
  notation, browser refresh, and stale threshold
- Centralized polling, TTL caches, last-good recovery, force refresh, and
  category-specific/all-cache purging
- Short-lived vehicle history and conservative last-bus inference
- Optional HTTP Basic authentication for admin and diagnostics
- Diagnostics for uptime, local time, WMATA requests, cache, and vehicle evidence
- Confirmed, clean server shutdown from the protected administration interface
- Nook 600×800 and Kindle Paperwhite 2 758×1024 e-reader render targets
- systemd backend and Chromium kiosk units

## Architecture and data correctness

The complete endpoint/field audit, schema, cache policy, state model, merge
algorithm, midnight handling, and known WMATA limitations are in
[`docs/WMATA_API_AND_DESIGN.md`](docs/WMATA_API_AND_DESIGN.md).

The source flow is:

```text
WMATA JSON + GTFS static and realtime
          ↓
  WMATAClient (bounded HTTP)
          ↓
 SQLite last-good cache ← PollingManager → VehicleStateTracker
          ↓
     PredictionEngine
          ↓
 Flask JSON endpoint → tiny browser poller → LCD / e-Ink layout
```

WMATA's official developer resources confirm that static GTFS provides official
schedule data and GTFS-RT contains arrival predictions, vehicle positions,
advisories, and crowding. The poller shares one Metrobus Trip Updates snapshot
across configured stops and reads headsigns from the static bus trip catalog.
The dashboard calculates remaining minutes from the predicted arrival timestamp.
Vehicle ID, route, and direction link these trips to the JSON position feed, which is
the source for GPS coordinates and `DateTime`. No explicit bus-at-stop event or
historical position endpoint exists, so the app records its own short history.

### Prediction merge

For each configured row the engine filters route, direction, and normalized
destination; matches live predictions to position and schedule by TripID (then
VehicleID/bounded fallback); classifies GPS age; prefers fresh live, then stale
live, then schedule; deduplicates; removes tracker-confirmed passed trips; sorts;
and caps to the profile count. A live and scheduled representation of the same
TripID is never shown twice.

### Stop-passage and “Last” logic

The tracker measures vehicle-to-stop distance and retains two hours of samples.
States are `approaching`, `near_stop` (≤120 m), `at_stop` (≤45 m), `passed`, and
`expired`. “Passed” requires prior proximity plus movement beyond 160 m and the
prediction disappearing. Distance alone or disappearance alone is insufficient.
The inferred timestamp, evidence, and confidence are visible in diagnostics.
Before sufficient evidence exists the board shows `Last —`, not a fabricated time.

### Freshness and failure recovery

Live TTLs are 20–30 seconds; schedules are 6 hours; route geometry is 12 hours;
stops, routes, and stations are 24 hours. Failed refreshes preserve last-good
payloads and attach an error. The board stays usable during an outage and displays
the age/warning. HTTP requests have connection/read timeouts, the poller catches
malformed responses, and systemd restarts the service after process failure.
All WMATA request starts share a process-wide pacing gate. HTTP 429 responses
honor WMATA's `Retry-After` value and are retried once; a single unavailable
prediction, schedule, or position feed no longer aborts the remaining poll cycle.
SQLite uses WAL journaling with `synchronous=FULL` and requests full filesystem
synchronization on platforms that support it. At startup the application runs an
integrity check; if corruption is found, it saves the damaged database, recovers
profiles, configured rows, settings, and credentials into a clean file, and
resets only the regenerable WMATA cache and vehicle history.

### Time and service days

All comparisons use aware datetimes. WMATA local timestamps are attached to
`America/New_York`; explicit offsets are preserved and values are normalized to
UTC internally. The poller caches the current and previous service dates, then
filters the actual returned timestamps. Together they cover service crossing
midnight without assuming 00:00 begins a new transit service day. WMATA sometimes
returns HTTP 400 with “No schedule data available for this date”; that specific
response is cached as an empty schedule while real-time polling continues.

### Occupancy

WMATA crowding is in its GTFS-RT feeds, not in the legacy JSON bus prediction or
position record. `OccupancyStatus` is rendered only when a GTFS-RT record matches
TripID or VehicleID; otherwise the UI omits it. No crowding state is guessed.

## Configuration

Environment variables are documented in `.env.example`:

| Variable | Default | Purpose |
|---|---|---|
| `WMATA_API_KEY` | empty | Required server-side WMATA subscription key |
| `WMATA_BIND` / `WMATA_PORT` | `0.0.0.0` / `8080` | LAN listener |
| `WMATA_DATABASE` | `instance/wmata-dashboard.sqlite3` | Persistent SQLite file |
| `WMATA_ADMIN_USER/PASSWORD` | empty | Enables Basic auth when user is set |
| `WMATA_POLL_INTERVAL` | `20` | Central poll cadence in seconds (minimum 10) |
| `WMATA_REQUEST_INTERVAL` | `0.25` | Minimum spacing between WMATA request starts; prevents startup bursts and HTTP 429 responses |
| `WMATA_START_POLLER` | `true` | Disable for tests or one-shot management |
| `WMATA_LOG_LEVEL` | `INFO` | Python logging level |
| `WMATA_LOG_FILE` | `instance/logs/wmata-dashboard.log` | Rotating application log; records older than 24 hours are pruned |
| `WMATA_LOG_MAX_BYTES` | `2000000` | Bytes before log rotation |
| `WMATA_LOG_BACKUP_COUNT` | `3` | Number of rotated logs retained |
| `WMATA_SECRET_KEY` | development value | Set a random production value |
| `WMATA_EINK_PROFILE` | `home` | Profile rendered for the backward-compatible Nook endpoint aliases |
| `WMATA_EINK_FRAME_DIR` | `instance/eink` | Atomic last-good PNG/RGB565 frame cache |
| `WMATA_EINK_REFRESH_SECONDS` | `30` | Minimum seconds between e-ink frame renders |
| `WMATA_EINK_FONT` | empty | Optional absolute TrueType font path |

The API key is only read server-side and is never emitted in HTML or JSON.
Keys entered through the admin page are stored in SQLite's separate
`secret_values` table, and the database file is restricted to mode `0600`. The
key field is always blank when the page loads; the UI reports only whether a key
is configured. Because browser submission still travels over the network, enable
admin authentication and use a trusted LAN or an HTTPS reverse proxy before
entering a key remotely. Keep `instance/` and database backups out of Git.

## Linux systemd deployment

The application is hardware-independent and requires Python 3.13 or newer. The
following example targets a Debian-family Linux server; use the equivalent Python,
virtual-environment, and service-management tools on other operating systems.
Verify the interpreter first with `python3 --version`.

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip chromium git
sudo mkdir -p /opt/wmata-dashboard
sudo chown "$USER":"$(id -gn)" /opt/wmata-dashboard
# copy this project into /opt/wmata-dashboard
cd /opt/wmata-dashboard
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install .
cp .env.example .env
chmod 600 .env
```

Edit `.env`, supply the API key and a random secret, and optionally set admin
credentials. Before installing the included backend service, create its dedicated
account and give it ownership of the installation:

```bash
sudo useradd --system --home /opt/wmata-dashboard --shell /usr/sbin/nologin wmata-dashboard
sudo chown -R wmata-dashboard:wmata-dashboard /opt/wmata-dashboard
```

Test with:

```bash
sudo -u wmata-dashboard .venv/bin/waitress-serve --host=0.0.0.0 --port=8080 --call app:create_app
```

Install automatic startup:

```bash
sudo cp wmata-dashboard.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now wmata-dashboard
sudo systemctl status wmata-dashboard
journalctl -u wmata-dashboard -f
```

If you use a different service account or installation directory, edit `User`,
`Group`, `WorkingDirectory`, and the paths in the service file. The SQLite
database survives application and operating-system restarts.

## Chromium kiosk

Edit `wmata-kiosk.service` to select the profile URL, graphical login account,
home directory, display server, and Chromium executable for the host, then:

```bash
sudo cp wmata-kiosk.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now wmata-kiosk
```

The kiosk unit uses `Restart=always`, suppresses Chromium crash UI, and waits for
the backend unit. For Wayland-based desktops, autostart Chromium from the desktop
session instead if `DISPLAY=:0` is unavailable. e-Ink profiles poll less
frequently, disable animation, and only replace the DOM when data changes;
hardware-specific partial/full refresh remains the display driver's responsibility.

## Generic e-reader and e-ink display frames

The server renders dedicated high-contrast portrait frames for constrained
e-readers and e-ink displays. Two targets are included: Nook at 600×800 and
Kindle Paperwhite 2 at 758×1024. Both offer PNG previews and little-endian,
top-to-bottom RGB565 output. The renderers are isolated from the normal
dashboards. The display never runs JavaScript, contacts WMATA, or receives the
API key. Every configured profile and target has its own frame URLs.
When its routes do not fit in one frame, the server creates additional numbered
pages; routes with active arrivals are placed first. Warnings are rendered as a
black text banner, and every page footer shows the last data time, age, and page
number.

Install the application normally; Pillow is the only additional dependency and
is installed automatically from `pyproject.toml`/`requirements.txt`. Start the
LAN server with either systemd (above) or:

```bash
.venv/bin/waitress-serve --host=0.0.0.0 --port=8080 --call app:create_app
```

For the `home` profile on a server whose LAN address is `192.168.1.50`, the
display-frame URLs are:

```text
Page gallery:  http://192.168.1.50:8080/eink/home/
Page manifest: http://192.168.1.50:8080/eink/home/manifest.json
Nook PNG:      http://192.168.1.50:8080/eink/home/dashboard.png
Nook raw:      http://192.168.1.50:8080/eink/home/dashboard.rgb565
PW2 gallery:   http://192.168.1.50:8080/eink/home/kindle-pw2/
PW2 manifest:  http://192.168.1.50:8080/eink/home/kindle-pw2/manifest.json
PW2 PNG:       http://192.168.1.50:8080/eink/home/kindle-pw2/dashboard.png
PW2 raw:       http://192.168.1.50:8080/eink/home/kindle-pw2/dashboard.rgb565
```

Replace `home` with any configured profile slug and replace the example address
with the server's actual LAN IP. Each manifest reports its target, dimensions,
raw byte count, page count, and PNG/RGB565 URL for every page. The unscoped
`/eink/dashboard.png` and `/eink/dashboard.rgb565` aliases, along with the
existing profile URLs without a target segment, remain the 600×800 Nook target.
These routes use ordinary HTTP for older clients. Keep them on a trusted local
network; admin authentication does not protect the display-frame routes.

Generate or refresh the two files manually from the SQLite last-good data:

```bash
.venv/bin/python -m app.eink --profile home --output-dir instance/eink
.venv/bin/python -m app.eink --profile home --target kindle-pw2 --output-dir instance/eink
```

The first command writes the Nook page set under `instance/eink/home/`; the
second writes the PW2 set under `instance/eink/home/kindle-pw2/`. Both use
`dashboard.png` and `dashboard.rgb565` for page 1 and numbered filenames for
later pages. Each file is written through a temporary file followed by atomic
replacement, and the manifest is published last. Requests are serialized,
completed page sets are cached for `WMATA_EINK_REFRESH_SECONDS`, and a rendering
or data-state failure preserves the last valid set.

Verify the generated artifacts:

```bash
.venv/bin/python -c 'from PIL import Image; p="instance/eink/home/dashboard.png"; im=Image.open(p); print(im.size, im.mode)'
wc -c instance/eink/home/dashboard.rgb565
shasum -a 256 instance/eink/home/dashboard.png instance/eink/home/dashboard.rgb565
```

Expected results are `(600, 800) RGB` and `960000` raw bytes. A display-side
update can download the raw URL to a temporary name, rename it after a successful
download, and pass it to the device's framebuffer loader, for example:

```sh
/path/to/framebuffer-loader load dashboard.rgb565 hidden full
```

## Administration and diagnostics

The admin StopID lookup fetches the full cached stop catalog, then the selected
stop's schedule and predictions to derive routes, directions, and TripHeadsigns.
Observed variants are retained so limited and express routes remain available
outside their service periods. Every route advertised by the stop catalog is
shown even when current direction details are unavailable; these route-only
options accept any direction and destination until WMATA supplies a detailed
variant. Static metadata can therefore be slightly stale without affecting a
live prediction; diagnostics labels each cache category separately. Cache purge
never touches profiles or entries.

Useful URLs:

- `/admin` — configuration and discovery
- `/diagnostics` — requests, cache and vehicle evidence
- `/health` — lightweight process health JSON
- `/api/dashboard/<slug>` — local dashboard state consumed by browsers
- `/eink/<slug>/` — gallery of all e-ink pages for one profile
- `/eink/<slug>/manifest.json` — Nook target manifest and page list
- `/eink/<slug>/dashboard.png` — exact 600×800 Nook page 1 preview
- `/eink/<slug>/dashboard.rgb565` — exact 960,000-byte Nook page 1 RGB565 frame
- `/eink/<slug>/dashboard-2.png` and `.rgb565` — additional pages as needed
- `/eink/<slug>/kindle-pw2/` — Kindle Paperwhite 2 target gallery
- `/eink/<slug>/kindle-pw2/manifest.json` — 758×1024 target manifest
- `/eink/<slug>/kindle-pw2/dashboard.png` — exact 758×1024 page 1 preview
- `/eink/<slug>/kindle-pw2/dashboard.rgb565` — exact 1,552,384-byte page 1 RGB565 frame

The bottom of `/admin` includes a **Stop dashboard** control. After confirmation,
it stops the central polling thread, flushes logging, returns a shutdown status
page, and terminates the server process with `SIGTERM`. With the supplied systemd
unit's `Restart=on-failure`, an intentional clean stop stays stopped; restart it
with `sudo systemctl start wmata-dashboard`. Protect the admin page before making
it available outside a trusted LAN.

The same System panel includes **Purge log files**. After confirmation, the app
closes its rotating file handler, removes only `wmata-dashboard.log` and its
numbered rotated backups, then opens a fresh owner-only log. It does not delete
other files in the log directory. Log files and rotated backups are excluded by
`.gitignore`.

The JSON dashboard endpoint is intentionally an application view, not a proxy for
the raw WMATA API.

## Testing

```bash
python -m pytest -q
```

Tests use mocked/pure inputs—no WMATA key or Internet access. They cover formatting,
fresh/stale/scheduled selection, filtering, TripID/vehicle deduplication, passed
removal, rail coexistence primitives, aware midnight parsing, cache expiration,
state thresholds, conservative passage inference, last-bus calculation, e-ink
dimensions, RGB565 byte packing, warning rendering, atomic fallback, concurrent
reads, and frame response headers.

## Troubleshooting

- **API key warning:** confirm `.env` is in the service working directory, then
  restart the unit. Never paste the key into the browser.
- **No destinations during discovery:** the stop may have no trips on today's
  service date. Confirm StopID and force refresh from Diagnostics.
- **Stale marker on otherwise plausible arrivals:** check GPS age in diagnostics;
  raising a profile threshold is possible, but hiding stale state is not.
- **`Last —`:** this is expected until the running process observes a vehicle near
  the stop and later obtains enough passage evidence.
- **Rate limiting/outage:** request starts are paced automatically. If an account
  tier still returns HTTP 429, increase `WMATA_REQUEST_INTERVAL` (for example,
  to `0.5`) and/or `WMATA_POLL_INTERVAL`. Existing clients share one cache and
  do not multiply WMATA calls.
- **Database corruption:** restart the application. Startup recovery preserves
  durable configuration, saves the damaged file beside the database with a
  `.corrupt-<timestamp>` suffix, and rebuilds transient cache/history. These
  backups contain credentials and must remain private. Repeated corruption can
  indicate a filesystem, storage, or power-stability problem.
- **Clock errors:** enable NTP (`timedatectl`) and confirm `America/New_York` data is
  installed. The application itself does not mutate the host timezone.

## Upstream references

- [WMATA API portal](https://developer.wmata.com/apis)
- [WMATA developer resources and GTFS/GTFS-RT notes](https://www.wmata.com/about/developers.html)
- [WMATA crowding feed notice](https://www.wmata.com/about/developers/crowding.html)
- [WMATA Train Position FAQ](https://developer.wmata.com/trainpositionsfaq)
- [Microsoft WMATA connector field reference](https://learn.microsoft.com/en-us/connectors/wmata/)
