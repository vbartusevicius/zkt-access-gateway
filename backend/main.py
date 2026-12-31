import os
import re
import time
import logging
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from typing import Literal
from fastapi import FastAPI, Body, Query, Request, Response
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from starlette.concurrency import run_in_threadpool
from apscheduler.schedulers.background import BackgroundScheduler

from backend import auth
from backend.database import init_db, save_events, save_users, save_hardware, save_user_name, \
    save_user, remove_user, get_names, save_name, \
    get_events_filtered, count_events_per_day, get_latest_event_timestamp, get_latest_event_per_door, get_door_contacts, \
    get_users, get_hardware, cache_get, cache_set, cache_invalidate
from backend.bridge_manager import run_zk_command
from backend.mqtt_manager import mqtt, EVENT_TYPE_MAP
from backend.wine_script.zk_commands import REGISTRY
from backend.wine_script.zk_commands.spec import TABLE_SCHEMAS, DOOR_PARAM_SPECS, DEVICE_PARAM_SPECS

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Global state
app_state = {
    "zk_connected": False,
    "zk_ip": "",
    "zk_sn": "",
    "users_count": 0,
    "door_states": {},  # sensor states last reported by the controller
}
WRITE_SYNC_DELAY_SECONDS = 3

def _ingest_events(events):
    """Save events from pyzkaccess into the local database (single source of truth)."""
    if not events:
        return
    save_events(events)

def _door_contacts():
    """Door sensor states: the controller's own report wins over old events."""
    return {**get_door_contacts(), **app_state["door_states"]}

def _publish_door_states():
    """Read the latest event per door from the database and publish to MQTT.
    Called every poll cycle so HA never falls into 'Unknown' state."""
    for event in get_latest_event_per_door():
        if not event["door_id"]:
            continue  # skip device-level events (no door context for HA)
        mqtt.publish_event(
            event["timestamp"],
            event["door_id"],
            event["card_id"],
            event["event_type"],
            user_name=event.get("user_name") or ""
        )
    for door_id, state in _door_contacts().items():
        mqtt.publish_contact(door_id, state)

def _log_read_errors(res):
    for key in ("users_error", "events_error"):
        if res.get(key):
            logger.warning("Device read was incomplete, %s: %s", key, res[key])

def poll_job():
    """Event job — pulls new events via the SDK RTLog (fast snapshot; full
    history is backfilled by full_sync_job from the Transaction table, so
    events survive gateway downtimes). Set ZK_EVENT_SOURCE=table to poll the
    Transaction table directly instead."""
    connstr = os.environ.get("ZKT_CONNSTR")
    if not connstr:
        return

    if os.environ.get("ZK_EVENT_SOURCE", "rt") == "table":
        res = run_zk_command(connstr, "poll_events", since=get_latest_event_timestamp())
    else:
        rt_timeout = int(os.environ.get("ZK_RT_POLL_TIMEOUT", 3))
        res = run_zk_command(connstr, "rt_events", timeout=rt_timeout)
    if res and res.get("success"):
        app_state["zk_connected"] = True
        app_state["door_states"] = {int(door): state for door, state in res.get("door_states", {}).items()}
        _log_read_errors(res)
        _ingest_events(res.get("events", []))
        _publish_door_states()
        mqtt.publish_status(True, app_state["zk_ip"], app_state["zk_sn"])
    else:
        app_state["zk_connected"] = False
        mqtt.publish_status(False)

def _ensure_mqtt(serial=""):
    """Connect MQTT once after device info is known."""
    if mqtt.client:
        return  # already set up; the client reconnects by itself
    broker = os.environ.get("MQTT_BROKER")
    if not broker:
        return
    port = int(os.environ.get("MQTT_PORT", 1883))
    user = os.environ.get("MQTT_USER")
    password = os.environ.get("MQTT_PASSWORD")
    mqtt.connect(broker, port, user, password, serial=serial, on_command_callback=_queue_mqtt_command)
    for _ in range(50):
        if mqtt.connected:
            break
        time.sleep(0.1)

def full_sync_job():
    """Heavy job — pulls hardware, users, doors, events and the batched
    door/device parameters, then warms the caches the UI reads from.
    Runs on startup, on ZK_FULL_SYNC_INTERVAL, and after mutating commands."""
    connstr = os.environ.get("ZKT_CONNSTR")
    if not connstr:
        return

    res = run_zk_command(connstr, "state_dump")
    if res and res.get("success"):
        app_state["zk_connected"] = True
        hw = res.get("hardware", {})
        app_state["zk_ip"] = hw.get("ip", "")
        app_state["zk_sn"] = hw.get("serial_number", "")
        _log_read_errors(res)
        if not res.get("users_error"):
            app_state["users_count"] = len(res.get("users", []))
            save_users(res.get("users", []))
        save_hardware(hw, res.get("doors", []))

        for key in ("door_params", "device_params"):
            if res.get(key):
                cache_set(key, res[key])

        _ensure_mqtt(serial=app_state["zk_sn"])
        mqtt.publish_hardware_discovery(hw, res.get("doors", []))
        _ingest_events(res.get("events", []))
        _publish_door_states()
        mqtt.publish_status(True, app_state["zk_ip"], app_state["zk_sn"])
    else:
        app_state["zk_connected"] = False
        mqtt.publish_status(False)

scheduler = BackgroundScheduler()

def _schedule_write_sync():
    """Full sync shortly after the last write; a burst of writes shares one."""
    scheduler.add_job(
        full_sync_job, "date", id="write_sync", replace_existing=True,
        run_date=datetime.now() + timedelta(seconds=WRITE_SYNC_DELAY_SECONDS),
        max_instances=2,  # a write during a running sync still gets its own
        misfire_grace_time=None,
    )

def _cache_key_for(cmd_cls, kwargs):
    if not cmd_cls.cache_key:
        return None
    try:
        return cmd_cls.cache_key.format(**kwargs)
    except (KeyError, IndexError):
        return None

def _execute_command(cmd_cls, kwargs, refresh=False):
    """Uniform command executor for both HTTP routes and MQTT commands.

    Cache-backed reads are served from the database unless `refresh` is set;
    successful writes drop the cache entries they invalidate so the next read
    goes back to the controller."""
    cache_key = _cache_key_for(cmd_cls, kwargs)
    if cache_key and not refresh:
        value, fetched_at = cache_get(cache_key)
        if value is not None:
            return {**value, "success": True, "cached": True, "fetched_at": fetched_at}

    connstr = os.environ.get("ZKT_CONNSTR", "")
    if cmd_cls.needs_connection and not connstr:
        return {"success": False, "detail": "Missing connection string"}

    try:
        args = cmd_cls.validate(kwargs)
    except ValueError as e:
        return {"success": False, "detail": str(e)}
    res = run_zk_command(connstr, cmd_cls.name, **args)
    if res and res.get("success"):
        if cache_key:
            cache_set(cache_key, {k: v for k, v in res.items() if k != "success"})
        for template in cmd_cls.invalidates:
            try:
                cache_invalidate(template.format(**kwargs))
            except (KeyError, IndexError):
                logger.warning("Could not resolve cache invalidation '%s' for %s",
                               template, cmd_cls.name)
        if cmd_cls.refresh_after:
            _schedule_write_sync()
        return {**res, "cached": False}
    return {"success": False, "detail": (res or {}).get("error", "Unknown error")}

# Compile MQTT command topics declared by WriteCommands into matchers:
# pattern like "relay_{relay_id}" matches the middle of zkt/<device>/<pattern>/set
MQTT_COMMANDS = [
    (
        re.compile(re.sub(r"\{(\w+)\}", lambda m: f"(?P<{m.group(1)}>[^/]+)", cmd_cls.mqtt_topic)),
        cmd_cls
    )
    for cmd_cls in REGISTRY.values()
    if cmd_cls.mqtt_topic
]

def _queue_mqtt_command(topic: str):
    """Runs on the MQTT network thread, which must not wait for the controller."""
    scheduler.add_job(handle_mqtt_command, args=[topic], misfire_grace_time=None)

def handle_mqtt_command(topic: str):
    logger.info(f"Received MQTT command via {topic}")
    prefix = f"zkt/{mqtt.device_id}/"
    if not topic.startswith(prefix) or not topic.endswith("/set"):
        return
    middle = topic[len(prefix):-len("/set")]

    for matcher, cmd_cls in MQTT_COMMANDS:
        match = matcher.fullmatch(middle)
        if match:
            result = _execute_command(cmd_cls, match.groupdict())
            if not result.get("success"):
                logger.error(f"MQTT command {cmd_cls.name} failed: {result.get('detail')}")
            return

    logger.warning(f"Unhandled MQTT command topic: {topic}")

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    logger.info("Starting ZKAccess Gateway...")
    auth.check_config()
    if not auth.is_enabled():
        logger.warning("Login is OFF: anyone on the network can open doors. "
                       "Set WEB_USER and WEB_PASSWORD to require a login.")
    init_db()

    poll_interval = int(os.environ.get("ZK_SYNC_INTERVAL", 60))
    full_sync_interval = int(os.environ.get("ZK_FULL_SYNC_INTERVAL", 600))
    scheduler.add_job(full_sync_job, 'interval', seconds=full_sync_interval, next_run_time=datetime.now(),
                       id='full_sync', coalesce=True, misfire_grace_time=full_sync_interval)
    scheduler.add_job(poll_job, 'interval', seconds=poll_interval,
                       id='poll', coalesce=True, misfire_grace_time=poll_interval)
    scheduler.start()

    yield
    # Shutdown
    scheduler.shutdown()
    if mqtt.client:
        mqtt.client.disconnect()
        mqtt.client.loop_stop()

app = FastAPI(lifespan=lifespan)

PUBLIC_API_PATHS = {"/api/login", "/api/session"}

@app.middleware("http")
async def guard_api(request: Request, call_next):
    path = request.url.path
    if not path.startswith("/api/"):
        return await call_next(request)
    # Browsers add Origin to every cross-site write, and a page on another site
    # cannot add a custom header without a CORS permission we never give.
    if request.method not in ("GET", "HEAD", "OPTIONS") and "origin" in request.headers \
            and "x-requested-with" not in request.headers:
        return JSONResponse({"detail": "Cross-site request blocked"}, status_code=403)
    if auth.is_enabled() and path not in PUBLIC_API_PATHS \
            and not auth.is_valid_session(request.cookies.get(auth.SESSION_COOKIE)):
        return JSONResponse({"detail": "Login required"}, status_code=401)
    return await call_next(request)

@app.get("/api/session")
def get_session(request: Request):
    return {
        "auth_enabled": auth.is_enabled(),
        "logged_in": auth.is_valid_session(request.cookies.get(auth.SESSION_COOKIE)),
    }

@app.post("/api/login")
async def login(request: Request, response: Response,
                username: str = Body(...), password: str = Body(...)):
    if not auth.is_enabled():
        return {"success": True}
    token = await auth.login(username, password)
    if token is None:
        return JSONResponse({"success": False, "detail": "Wrong username or password"}, status_code=401)
    response.set_cookie(auth.SESSION_COOKIE, token, max_age=auth.SESSION_SECONDS, httponly=True,
                        samesite="strict", secure=request.url.scheme == "https")
    return {"success": True}

@app.post("/api/logout")
def logout(request: Request, response: Response):
    auth.logout(request.cookies.get(auth.SESSION_COOKIE))
    response.delete_cookie(auth.SESSION_COOKIE)
    return {"success": True}

# --- Generated command routes declared by WriteCommands in zk_commands ---
def _make_command_handler(cmd_cls):
    async def handler(request: Request):
        payload = {}
        if request.headers.get("content-type", "").startswith("application/json"):
            try:
                body = await request.json()
                if isinstance(body, dict):
                    payload = body
            except Exception:
                payload = {}
        kwargs = {**request.path_params, **payload}
        refresh = request.query_params.get("refresh", "").lower() in ("1", "true", "yes")
        return await run_in_threadpool(_execute_command, cmd_cls, kwargs, refresh)
    handler.__name__ = f"cmd_{cmd_cls.name}"
    return handler

for _cmd_cls in REGISTRY.values():
    if _cmd_cls.http_path:
        app.add_api_route(
            f"/api/{_cmd_cls.http_path}",
            _make_command_handler(_cmd_cls),
            methods=[_cmd_cls.http_method.upper()]
        )

# --- Queries served from the local cache/database ---
@app.get("/api/status")
def get_status():
    return {
        "connected": app_state["zk_connected"],
        "ip": app_state["zk_ip"],
        "serial_number": app_state["zk_sn"],
        "users_count": app_state["users_count"],
        "mqtt_connected": mqtt.connected,
        "door_contacts": _door_contacts(),
    }

@app.get("/api/events")
def get_events(limit: int = 100, door_id: int = None, event_type: list[int] = Query(None),
               q: str = None, dt_from: str = None, dt_to: str = None):
    events = get_events_filtered({
        "limit": limit, "door_id": door_id, "event_types": event_type,
        "q": q, "dt_from": dt_from, "dt_to": dt_to,
    })
    for ev in events:
        ev["description"] = EVENT_TYPE_MAP.get(ev.get("event_type"), f"Unknown ({ev.get('event_type')})")
    return {"events": events}

@app.get("/api/events/daily")
def get_daily_events(first_day: date):
    return {"counts": count_events_per_day(first_day.isoformat())}

@app.get("/api/schemas")
def get_schemas():
    """Pure-data specs that drive form generation in the UI (and the REST of the app)."""
    return {
        "tables": TABLE_SCHEMAS,
        "door_params": DOOR_PARAM_SPECS,
        "device_params": DEVICE_PARAM_SPECS,
        "event_types": EVENT_TYPE_MAP,
    }

@app.get("/api/users")
def get_users_api():
    return {"users": get_users()}

@app.post("/api/users")
def create_or_update_user(payload: dict = Body(...)):
    """Explicit route (supersedes registry generation for create_user) so the
    gateway-local cardholder name is persisted alongside the device write."""
    result = _execute_command(REGISTRY["create_user"], payload)
    if result.get("success"):
        save_user(REGISTRY["create_user"].validate(payload))
        if "name" in payload:
            save_user_name(payload.get("pin", ""), payload.get("name") or "")
    return result

@app.delete("/api/users/{pin}")
def delete_user(pin: str):
    """Explicit route: also removes the gateway-local cardholder name."""
    result = _execute_command(REGISTRY["delete_user"], {"pin": pin})
    if result.get("success"):
        remove_user(pin)
    return result

@app.get("/api/names")
def get_names_api():
    """Door and schedule names, kept on the gateway only."""
    return get_names()

@app.post("/api/names")
def set_name(kind: Literal["door", "schedule"] = Body(...), id: int = Body(...),
             name: str = Body(..., max_length=60)):
    save_name(kind, id, name)
    return {"success": True}

@app.get("/api/hardware")
def get_hardware_api():
    return get_hardware()

# Serve frontend if exists
STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")

def resolve_static_file(full_path, static_dir=None):
    """Resolve a request path to a file inside the static directory.

    Returns None for anything that isn't a contained regular file, so SPA
    routes fall through to index.html and '..' segments can't escape."""
    static_dir = static_dir or STATIC_DIR
    root = os.path.realpath(static_dir)
    candidate = os.path.realpath(os.path.join(root, full_path.lstrip("/")))
    if candidate != root and not candidate.startswith(root + os.sep):
        return None
    return candidate if os.path.isfile(candidate) else None

if os.path.exists(STATIC_DIR):
    assets_dir = os.path.join(STATIC_DIR, "assets")
    if os.path.exists(assets_dir):
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/{full_path:path}")
    def serve_frontend(full_path: str):
        path = resolve_static_file(full_path)
        if path:
            return FileResponse(path)
        # Unknown path -> hand it to the SPA router (deep links, reloads)
        return FileResponse(os.path.join(STATIC_DIR, "index.html"))
