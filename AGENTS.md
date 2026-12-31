# zkt-access-gateway — project notes

Dockerized gateway bridging one ZKTeco C3 controller (Windows PULL SDK via Wine) to
MQTT/Home Assistant and a web UI. Replaces ZKAccess 3.5 for daily work; no fingerprint
enrolment, no export.

## Commands

- Install deps: `uv sync` (dev group includes pytest/httpx/pyzkaccess for tests)
- Tests: `uv run pytest` (native, no Wine needed — SDK calls are stubbed; real
  pyzkaccess models/enums validate data shapes), or replicated inside the
  production image: `docker build --target test -t zkt-access-gateway:test . &&
  docker run --rm zkt-access-gateway:test` (CI/publish workflows use this form)
- Compile check: `uv run python -m compileall -q backend tests`
- Frontend: `cd frontend && npm ci && npm test && npm run build`
- Docker build/publish: `.github/workflows/docker.yml` (Docker Hub, version = UTC build time `yyyy.mm.dd.hhmm`, linux/amd64 only;
  ARM hosts run it through QEMU — compose pins `platform: linux/amd64`)
- Run locally (needs a device and Wine): only inside the Docker image —
  `docker build --platform linux/amd64 -t valentas/zkt-access-gateway . && docker compose up -d`

## Architecture rules (keep when extending)

1. **One command registry.** All device operations are `ReadCommand`/`WriteCommand`
   subclasses in `backend/wine_script/zk_commands/` (`read.py`, `write.py`). The
   class metadata (`name`, `args`, `http_path`, `http_method`, `mqtt_topic`,
   `refresh_after`) auto-generates: CLI `argparse` choices, REST routes
   (`backend/main.py`), and MQTT command topics. Never hand-add a route or MQTT
   parser for a new command.
2. **`zk_commands/` must stay pyzkaccess-import-free at module level** — the same
   files cross the Wine boundary (Wine Python 3.8 runs `zk_client.py`, native
   Python imports the registry). Import SDK classes lazily inside `execute()`.
   Keep all type syntax Python 3.8 compatible (no PEP 604 `X | None`, etc.).
3. **All device SDK calls are short-lived subprocesses** (`bridge_manager.py`,
   serialized via `ZK_LOCK`). Never spawn long-lived Wine *python/SDK*
   processes; process exit is the memory-leak defense. `wineserver -p` (started
   in the Dockerfile CMD) is the exception and is required: it holds only
   Wine's own service daemon, and without it each call re-bootstraps the Wine
   prefix (measured 10.1s -> 5.3s per request).
   **Latency budget per device command:** ~1.2s python+pyzkaccess import,
   plus the SDK round-trips, plus queue wait behind `ZK_LOCK`. Because of this,
   prefer ONE command that returns everything a page needs over several small
   ones, and batch SDK reads (see `_batch_read_params`: all door+device params
   in <=3 `get_device_param` calls instead of one call per property).
   **Never call the bridge from the event loop.** `run_zk_command` blocks for
   seconds; `async def` routes must wrap it in `run_in_threadpool` (sync `def`
   routes are fine — FastAPI threadpools them). Regression coverage:
   `tests/test_concurrency.py`. Symptom if broken: DB-only endpoints return
   empty bodies / NetworkError while a device read is in flight.
   Correspondingly, the UI only auto-refreshes DB-backed data (`loadLive` in
   `frontend/src/store.js`); controller reads (`loadRead`) run once per page and
   again on "Read again".
   All device-backed calls from the UI must go through `readDevice`/`sendDevice`
   in `frontend/src/api.js`, which run them one by one. Browsers allow only ~6
   connections per host, so unqueued multi-second device requests head-of-line
   block even DB calls.
   Wide tables (Timezone etc.) need a bigger query buffer than pyzkaccess
   estimates or the SDK fails with errors like -112 — see `ReadTable.WIDE_TABLES`
   and its escalating retry.
4. **Schemas with free/SPEC data** live in `zk_commands/spec.py` (`TABLE_SCHEMAS`,
   `DOOR_PARAM_SPECS`, `DEVICE_PARAM_SPECS`) — it drives backend validation *and*
   the web UI form generation via `/api/schemas`.
5. **Names are gateway-side only**: people in `user_names`, doors and schedules in
   `names` (`/api/names`); the device has no place for them. Door access = `UserAuthorize`
   table (doors is a bitmask, bit0 = Door 1). `create_user` owns it: `access` is the
   complete list of `{timezone_id, doors}`, `[]` = revoke, absent = leave alone;
   `doors` + `timezone_id` is the short form for one schedule. The bitmask is
   converted to pyzkaccess' tuple only in `write.py`.
6. **Read path is cache-first.** Device reads that back UI pages declare
   `cache_key` (e.g. `ReadTable.cache_key = "table:{table}"`); `_execute_command`
   serves them from the `device_cache` table and only talks to the controller
   when the cache is empty or `?refresh=1` is passed. Mutating commands declare
   `invalidates` (templates, trailing `*` clears a family) so the next read is
   authoritative. `state_dump` also returns the batched door/device params, so
   one full-sync subprocess warms every parameter cache. Cached page loads are
   ~5-20ms vs ~5s for a controller round-trip.
   In the UI, only the "Read again" button asks for a refresh; it shows the
   data's age next to it.
   Recurring device traffic is the event poll (`ZK_SYNC_INTERVAL`) and the full sync
   (`ZK_FULL_SYNC_INTERVAL`). Never add a third job.
7. **Events**: poll uses RTLog (`rt_events` command, `GetRTLog` consumes the
   device read pointer) — full history backfill from the Transaction table in
   `full_sync`, unfiltered: the unique index drops known events. Both sources build
   events with `_event()` in `read.py`; keep it that way or events are stored twice.
   RTLog lines are parsed here because the library drops the door status record
   and raises on linkage events. `ZK_EVENT_SOURCE=table` reverts to polling the table directly.
   `EVENT_TYPE_MAP` mirrors `pyzkaccess.enums.EVENT_TYPES` — the API/HA/frontend
   share it via `/api/schemas`; do not re-duplicate it on the frontend.
8. Event descriptions in HA come from the DB (`get_latest_event_per_door`),
   re-published each cycle so HA sensors never go Unknown. Door contact comes from the
   controller's door status record, with the last 200/201 event as fallback.
9. **pyzkaccess is pinned to 1.1** in the Dockerfile (Wine, Python 3.8) and in the dev
   group; change both together. Its known mistakes are worked around in
   `zk_commands/models.py` and `_row_to_dict`; get models through `table_model()`.
   The official SDK guide is inside `resources/pull_sdk.zip` (`Doc-V2.0.1/`).
10. **Python under Wine ignores `TZ`** and reports UTC. Pass times in from the gateway
    side (see `SyncTime.validate`).
11. **Login** (`backend/auth.py`) is on when `WEB_USER` and `WEB_PASSWORD` are set. The
    `guard_api` middleware covers every `/api/` path; UI calls go through `apiFetch`.
12. MQTT callbacks run on the network thread: queue work on the scheduler, never call the
    bridge there. Create the MQTT client once; it reconnects by itself.
13. **Frontend** (`frontend/src`, no framework): `store.js` holds data and unsaved edits
    ("drafts", keyed like `user/5/access.1`), `model.js` is pure logic with tests, `views/`
    has one file per page. Inputs carry `data-key` (the draft they edit), buttons
    `data-act` (the action they run); `main.js` handles both. Build HTML only with the
    `html` tag from `html.js`, it escapes values. Colours are `light-dark()` variables in
    `style.css`; check both themes. In the UI say "schedule", never "time zone".

## Documentation

`README.md` is the only page for people. The table in its "Settings" section lists every
environment variable; a new one also goes into `docker-compose.yml`. Not listed there:
`DB_PATH` (default `data/gateway.db`), for tests and running outside Docker.
After changing behaviour, settings, commands or the UI, update the README and run the
`docs-reviewer` agent (`.claude/agents/docs-reviewer.md`). Screenshots in `docs/` use
made-up people, never data from a real controller. The UI and the README refer to each other by
name: keep the heading "Network search".
