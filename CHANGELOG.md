# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.2.1] - 2026-12-30

### Fixed

- A WebSocket that closed while the server was still cleaning up after it could end with a stray cancellation error, about once in a thousand connections, which made two tests fail now and then. Each connection now runs its send and receive tasks in one task group.

## [1.2.0] - 2026-12-30

### Added

- Docker support: a Dockerfile and a Compose file that keeps the queue in a named volume.
- Start a new day on the admin page clears the queue and starts numbering again from 1.
- Call again on the counter page repeats the current number on the TV.
- The number page and the TV show how many people are waiting and an estimated wait based on recent service times.
- The estimated wait counts only staffed counters, and the number page shows the estimate for the number just issued.
- CI runs the frontend tests in Node and Chromium, installs the wheel, and checks that the container keeps its state across a restart.
- The README explains why nextup runs one worker, who owns the state files, and how to back up and restore a native or Docker install.

### Changed

- The README demo and screenshots show Call again and the estimated wait.

### Fixed

- A save that replaced the state file stays in effect even if the final folder sync fails.
- A slow display no longer delays saves or updates to the other screens. It reconnects instead.
- A late response on the counter page no longer replaces newer queue information.
- Open displays pick up a restored queue, and the TV follows calls from the restored state.
- An installed wheel serves the pages from any folder, and NEXTUP_DATA_DIR sets where the queue is stored.
- Screen readers can name the PIN fields and ticket controls and announce form errors.
- Staff see when an action is in progress or fails, and retrying a number that was not confirmed never issues a second ticket.
- Displays reconnect with a randomized backoff, and NEXTUP_MAX_WEBSOCKETS limits open connections (100 by default).
- The pages bundle Manrope and JetBrains Mono instead of loading them from Google Fonts, so a display without internet access looks the same. The README explains how to test sound on the TV.

### Security

- There are no default PINs anymore. Set them with environment variables, or read the PINs generated at first start in the server log.
- After five wrong PINs in a minute, logins to that page from the same address pause for 30 seconds.
- A corrupt state file no longer brings back known PINs: the server logs where it set the file aside and generates new PINs.
- On Linux and macOS, only the owner can open the data folder and its state files.
- Admin and number page actions check the session again after waiting their turn, so a session that ended meanwhile cannot change the queue.
- Staff sessions end after 30 minutes idle or 12 hours, set with NEXTUP_SESSION_IDLE_SECONDS and NEXTUP_SESSION_MAX_AGE_SECONDS.

## [1.1.0] - 2026-12-28

### Changed

- The tests need pytest-asyncio 0.24 or newer.
- README rewritten, with a demo, screenshots of the four pages and how to change the PINs.

### Fixed

- A save that fails no longer changes the queue, a cancelled request can no longer let an older save overwrite a newer one, and the state file is flushed to disk before it replaces the old one.
- A counter that was just removed or given a new PIN can no longer call or finish tickets, and Done only finishes the ticket the counter page shows.
- Counter PINs must be 1 to 8 digits, a PIN with other characters no longer causes a server error at login, and a malformed login request no longer echoes the PIN back.
- Each browser tab keeps its own counter session, and logging out only finishes once the server confirms it.
- A screen that stops reading no longer holds up the others, switching counters closes the old connection, and staff pages refresh every 15 seconds.
- The TV no longer goes back to an older number when a slow update arrives, announcements wait for each other instead of cutting off, and saving counters from an outdated admin page no longer undoes another admin's change.
- The number of counters must be a whole number from 1 to 20, and a huge number no longer freezes the admin page.
- The API docs title spells the name nextup.
- Each counter PIN field on the admin page says which counter it is for.

## [1.0.0] - 2026-09-15

### Added

- Apache 2.0 license, project setup with ruff and pytest.
- Ticket, settings and state models, and a public view of the state that never contains a PIN.
- The state is saved to `data/state.json` with an atomic write and loaded at startup.
- Sequential ticket numbers, and Call Next and Done for counters.
- Skip, requeue, delete and reorder for waiting tickets.
- PIN checks with constant-time comparison, and session tokens for each staff page.
- A `/ws` WebSocket that sends the queue to every connected page after each change.
- `POST /api/login`, `GET /api/state` and `POST /api/number/issue`.
- Counter routes for Call Next and Done, with a test that two clicks never claim the same ticket.
- Admin routes to skip, requeue, delete and reorder tickets and to change settings.
- The four pages are served by the app, with shared styles, an API client, a WebSocket client and a PIN pad.
- `/number` issues the next number and shows the last ones issued.
- `/counter` shows the ticket being served, with Call Next and Done.
- `/admin` lists the queue by status, with controls for each ticket.
- `/tv` shows what each counter is serving, how many are waiting and the numbers called recently.
- CI runs ruff and pytest on every push and pull request.
- README with the pages, how to run it and how to test it.
- The number of counters can be changed from the admin page, each with its own PIN.
- Call Previous brings back a counter's last ticket, and any ticket can be requeued.
- The TV can beep or speak the number when one is called, and every page works on a phone.
- The admin page can issue many numbers at once.
- Log out on every staff page ends the session on the server.

### Changed

- The pages are restyled to look like take-a-number tickets.
- README describes counters, recall and sound announcements.
- README badges match the app's colors.
- The counter page uses the same PIN pad as the other pages.

### Fixed

- Staff can switch which counter they serve, and Call Next says why it failed.
- Saving counter settings no longer needs every PIN typed again.
- The counter page shows its active ticket again after a reload.
- A counter session only works for the counter whose PIN was used.
- Changing a counter's PIN or removing the counter logs out its sessions.
- A broadcast no longer skips clients when one disconnects during it.
- Call Previous brings back the ticket the counter handled last, not the one with the highest number.
- Failed admin actions and a Done on a ticket that already moved now show an error.
- WebSocket connections are removed however they close.
- Saving the state no longer blocks other requests.
- The bulk issue form rejects counts over the limit before sending them.
- A requeued ticket gets its own place in line, removed counters leave no stale tickets, and counter pages follow counter changes live.
- A corrupt state file is set aside and the app starts fresh, and failed saves are reported.

[Unreleased]: https://github.com/DevBytAmir/nextup/compare/v1.2.1...HEAD
[1.2.1]: https://github.com/DevBytAmir/nextup/compare/v1.2.0...v1.2.1
[1.2.0]: https://github.com/DevBytAmir/nextup/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/DevBytAmir/nextup/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/DevBytAmir/nextup/releases/tag/v1.0.0
