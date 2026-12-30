<div align="center">

# nextup

**A web app that hands out queue numbers, calls them at counters and shows them on a TV.**

[![CI](https://img.shields.io/github/actions/workflow/status/DevBytAmir/nextup/ci.yml?branch=main&style=flat-square&label=CI)](https://github.com/DevBytAmir/nextup/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/DevBytAmir/nextup?style=flat-square)](https://github.com/DevBytAmir/nextup/releases/latest)
[![License](https://img.shields.io/github/license/DevBytAmir/nextup?style=flat-square)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.11%2B-blue?style=flat-square)](pyproject.toml)

<img src="docs/demo.webp" alt="The number page issues four tickets, counters 1 and 2 call #1 and #2, counter 1 finishes #1, calls #3 and calls it again, and the TV on the right updates with each call" width="900">

</div>

nextup runs one shared line for a walk-up service desk. A screen at the door hands out numbers, any number of counters call them in order, and a TV shows who is being served. Every screen updates the moment something changes. It is one Python process with one JSON file for its data, so there is no database to set up.

## Screenshots

| TV | Admin |
| --- | --- |
| <img src="docs/screens/tv.png" alt="The TV page showing #5 at counter 1, #6 at counter 2, four waiting, a 9 minute estimated wait and the numbers called recently" width="420"> | <img src="docs/screens/admin.png" alt="The admin page with the waiting, called and served tickets and a control for each" width="420"> |
| **Issue number** | **Counter** |
| <img src="docs/screens/number.png" alt="The number page after issuing #10, with four waiting and a 9 minute estimated wait for #10" width="200"> | <img src="docs/screens/counter.png" alt="Counter 2 serving #6, with Call Next, Call Previous, Call again and Done" width="320"> |

## Features

- **One line, many counters.** Numbers are issued in order, and two counters pressing Call Next at the same moment never get the same ticket.
- **Live on every screen.** Changes go out over a WebSocket. A display that falls behind reconnects and gets the latest state without delaying the queue.
- **Staff pages behind PINs.** Each counter has its own PIN, and changing a PIN or removing a counter logs its sessions out. The TV is public and never receives a PIN.
- **Full control from the admin page.** Skip, requeue, reorder or delete tickets, issue numbers in bulk, and change the number of counters while the queue is running.
- **Start a new day.** Clear all tickets and start again at number 1 with the same PINs and settings.
- **Announcements on the TV.** A beep, or a spoken "Number 12, please go to counter 2", when a number is called. Staff can repeat the current call with Call again.
- **Wait information.** The number page and TV show how many people are waiting and an estimated wait when enough tickets have been served.
- **No database.** The queue lives in `data/state.json`, written atomically after every change, and the server archives corrupt files and logs the reason.
- **Docker support.** Run the app with Docker Compose and keep the queue in a named volume.

## The pages

| Page | URL | Who uses it |
| --- | --- | --- |
| Issue number | `/number` | The person at the door, with the numbering PIN. Shows an estimate for the latest ticket issued. |
| Counter | `/counter` | Staff at each counter, with that counter's PIN. Call the next ticket or repeat the current call. |
| Admin | `/admin` | Whoever runs the queue, with the admin PIN. Use this page to start a new day. |
| TV | `/tv` | Everyone waiting. Shows current calls and a queue-wide wait estimate. Public and read-only. |

Counter pages use the latest queue snapshot to show the active ticket. When a WebSocket
update is missed, the page can also fetch the current queue after an action.

Estimates use the median service time from the last 20 served tickets. They appear when at least
three of those tickets have valid timings and a counter is staffed. A counter counts once while
it has a valid counter session. The screens pick up staffing changes on their next refresh.

The TV uses the total number waiting. The number page uses the latest ticket's position in the
waiting line, so new tickets behind it do not increase its estimate. Each estimate multiplies
the median by the relevant count and divides by the number of staffed counters.

## Run it

Use Python 3.11 or newer. Run exactly one Uvicorn worker for each data directory.
Workers keep their own queue and can overwrite each other's changes.

```sh
git clone https://github.com/DevBytAmir/nextup.git
cd nextup
python -m venv .venv
./.venv/bin/pip install -e .       # .venv\Scripts\pip on Windows
./.venv/bin/python -m uvicorn backend.app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

Open `http://<this-computer>:8000/tv` on the TV and the other pages on the staff devices.

You can also install a built wheel and run the same Uvicorn command from any
directory with one worker. The frontend is included. State lives in `./data` under the current
working directory by default. Set `NEXTUP_DATA_DIR` to use a different directory.

### Run with Docker

With Docker and the Compose plugin installed, run this from the project directory.
The image runs one Uvicorn worker. Keep one nextup container per state volume.

```sh
docker compose up --build -d
```

Open `http://<this-computer>:8000/tv` on the TV and the other pages on the staff devices.
On the first start, run `docker compose logs nextup` to find any generated PINs.
To stop the app, run `docker compose down`. The `nextup-data` volume keeps the queue
and PINs across container replacements.

## Back up or restore state

Stop the server before copying or restoring state so no worker can write during
the operation. Backups include tickets, settings, and PINs. Keep backup files
readable only by their owner and store them somewhere private.

### Native backup and restore

Run these POSIX shell commands as the same account that starts nextup, from its
usual working directory. Export the same `NEXTUP_DATA_DIR` if you set it on
startup. The data directory must be owned by that account with mode `0700`, and
its state file should have mode `0600`. Use a dedicated directory.

To make a backup, run:

```sh
set -e
umask 077
data_dir=${NEXTUP_DATA_DIR:-./data}
backup=$(mktemp ./nextup-state.XXXXXX)
cat "$data_dir/state.json" > "$backup"
printf 'Backup saved to %s\n' "$backup"
```

To restore, set `backup` to the file you want if you opened a new shell. The
following commands replace the live file. Start nextup again with one worker
after they succeed.

```sh
set -e
umask 077
data_dir=${NEXTUP_DATA_DIR:-./data}
mkdir -p "$data_dir"
chmod 700 "$data_dir"
temp=$(mktemp "$data_dir/.state.json.XXXXXX")
cat "$backup" > "$temp"
mv "$temp" "$data_dir/state.json"
```

### Docker backup and restore

Compose mounts the named `nextup-data` volume at `/app/data`. Run these commands
from the same Compose project so they use the same volume. The `nextup` user
inside the image owns the data directory. If you bring your own volume or bind
mount, set its directory and state file ownership to that user's numeric UID
and GID. Run `docker compose run --rm --no-deps nextup id` to get the IDs. Use
mode `0700` for the directory and `0600` for the state file. If you override
`NEXTUP_DATA_DIR` in the container, mount the volume there and use the new
path in the commands.

To export a backup, run:

```sh
set -e
docker compose stop
umask 077
backup=$(mktemp ./nextup-state.XXXXXX)
docker compose run --rm --no-deps -T nextup cat /app/data/state.json > "$backup"
printf 'Backup saved to %s\n' "$backup"
```

To restore, set `backup` to the desired file, then run the commands below.
This replaces the live file and starts the app again. To edit the numbering
or admin PIN with Docker, edit a private copy of the backup and restore that
copy. Keep one nextup container and one worker on the volume.

```sh
set -e
docker compose stop
docker compose run --rm --no-deps -T nextup sh -c '
  temp=$(mktemp /app/data/.state.json.XXXXXX) &&
  cat > "$temp" &&
  mv "$temp" /app/data/state.json
' < "$backup"
docker compose up -d
```

Keep the named volume when stopping the service. `docker compose down -v`
deletes it.

## PINs and settings

On the first start, nextup reads any PINs you supply through these environment variables:

- `NEXTUP_ADMIN_PIN` for the admin page.
- `NEXTUP_NUMBER_PIN` for issuing numbers.
- `NEXTUP_COUNTER_PINS` for the counters, in counter order as a comma-separated list.

Use 1 to 8 ASCII digits per PIN and list up to 20 counter PINs. If you omit a variable,
nextup generates an eight-digit PIN for that role, or two PINs if you omit the counter
list. It prints generated PINs once to the server log, so keep that log private. With
Docker, use the commented environment section in `compose.yaml` to pass in your own PINs.

Existing state files keep their PINs even if you change the environment variables.
If the server cannot read the file as valid state, it logs the reason and the archive
path, then starts an empty queue. It uses any configured PINs and logs new random
PINs for the roles without configured values.

On POSIX systems, only the account running nextup can access the data directory
and read or write its state files. Use that account to edit or back up the state.

Five wrong PIN attempts within one minute pause login for 30 seconds for that client
address and page. Other addresses and pages can still log in.

Staff sessions end after 30 minutes without using a protected action or after
12 hours total. The page returns to the PIN pad when the session ends. Set
`NEXTUP_SESSION_IDLE_SECONDS` and `NEXTUP_SESSION_MAX_AGE_SECONDS` to override
these limits in seconds. Live queue updates do not keep a session active.

To change saved PINs:

- **Counter PINs** and the number of counters are changed on the admin page.
- **The numbering and admin PINs** live in `data/state.json`, which is created on the first start. Stop the app, edit `numbering_pin` and `admin_pin`, and start it again.

## Test the TV display and sound

The pages bundle their fonts, so a TV without internet access looks the same as one with it.

1. Open `/tv` in the browser on the TV or the device connected to it. Unmute the
   device and tap or click the display once to enable sound.
2. On the admin page, select **Beep** and save the sound setting. Issue a test
   number, call it at a counter, and use **Call again** to check that both calls beep.
3. Select **Voice announce** and save. Use **Call again** and check that the TV speaks
   the ticket and counter numbers. For an offline kiosk, repeat this with internet
   access disabled and the nextup server still reachable. If speech is unavailable,
   test the device's offline voices or use **Beep**.

If the server logs that it replaced state but could not sync the directory, the
operation is active in the queue. A sudden shutdown can still lose that write.

When a live connection drops, pages retry with increasing delays and a random
offset so displays do not all reconnect together. The server accepts up to 100
simultaneous WebSockets by default. Set `NEXTUP_MAX_WEBSOCKETS` to change that
limit. Screens can still fetch queue state while they wait to reconnect.

Open pages reconnect after a server restart and accept the restored queue even if
its revision is lower. The TV starts tracking announcements from the new baseline.

If the number page cannot confirm a request, use **Retry taking a number**.
The page reuses the request ID in that tab, so retrying a completed request
returns the same number. If the queue has started a new day, check it before
taking another number.

## API notes

Queue snapshots include a `lineage_id` stored with the queue and a `stream_id` that
changes on startup. Compare revisions within the same lineage and stream.

For safe retries on `POST /api/number/issue`, send a UUID as `request_id` and
the `day` and `stream_id` from the queue snapshot. Reuse the same request body
until the issue is confirmed. The app stores completed requests through the
end of the queue day.

Send the `day` from `GET /api/state` with the ticket `number` for admin skip, requeue,
delete and reorder, and for counter Done when it names a ticket. If the day
has changed, the server returns HTTP 409. Refresh the queue before trying again.

## Development

```sh
./.venv/bin/pip install -e .[dev]
./.venv/bin/ruff check backend
./.venv/bin/ruff format --check backend
./.venv/bin/pytest
```

Run the frontend tests with `node --test tests/frontend/*.test.cjs`. To run the
browser smoke test locally, install Chromium with
`./.venv/bin/python -m playwright install chromium`, then run
`./.venv/bin/pytest backend/tests/test_browser.py`. Pytest skips the browser test
if Playwright or Chromium is unavailable.

The backend is FastAPI, and the pages are plain HTML, CSS and JavaScript with no build step. See [CHANGELOG.md](CHANGELOG.md) for the release history.

## License

[Apache License 2.0](LICENSE)
