"""Read-only device commands. SDK imports stay lazy so the native backend
can import this module for REGISTRY without pyzkaccess installed."""

import json
import re
import time
from datetime import datetime

from .base import ReadCommand
from .models import detect_model, table_model
from .spec import WRITABLE_TABLES, DEVICE_PARAM_SPECS, DOOR_PARAM_SPECS, table_schema
from .util import dt_to_str, SafeJSONEncoder


def _as_int(value, default=0):
    """Coerce SDK values (ints, enums, DocValue strings) to int, best effort."""
    if value is None:
        return default
    if hasattr(value, 'value'):
        try:
            return int(value.value)
        except (TypeError, ValueError):
            pass
    try:
        return int(value)
    except (TypeError, ValueError):
        match = re.search(r'\d+', str(value))
        return int(match.group()) if match else default


def _value(value):
    """Generic SDK value → JSON-friendly python value."""
    if hasattr(value, 'name') and hasattr(value, 'value'):
        return "%s (%s)" % (value.name, _as_int(value))
    if isinstance(value, (tuple, list)):
        return list(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return value


SDK_PARAMS_PER_CALL = 30  # PULL SDK GetDeviceParam limit


def _prop_meta(owner, name):
    """Extract (query_template, data_type, prop_type) from a pyzkaccess
    parameter property so many params can be fetched in one SDK call.

    Returns None when the property doesn't follow the _make_prop shape, in
    which case callers fall back to a plain getattr (one call per param).
    """
    prop = getattr(type(owner), name, None)
    if not isinstance(prop, property) or prop.fget is None or not prop.fget.__closure__:
        return None
    cells = dict(zip(prop.fget.__code__.co_freevars,
                     [c.cell_contents for c in prop.fget.__closure__]))
    tpl = cells.get("query_tpl")
    if not isinstance(tpl, str):
        return None
    return tpl, cells.get("data_type"), cells.get("prop_type")


def _convert_raw(raw, data_type, prop_type):
    """Mirror pyzkaccess _make_prop read(): data_type(raw) then prop_type()."""
    value = data_type(raw) if data_type else raw
    if prop_type and data_type is not prop_type:
        value = prop_type(value)
    return value


def _batch_read_params(zk, requests):
    """Fetch many device parameters in as few SDK calls as possible.

    requests: list of (key, owner, spec) where `owner` is the parameters
    object (zk.parameters or door.parameters) and `key` identifies the result.
    Returns {key: (value, error)}.
    """
    resolved, fallback = {}, []
    owners = {key: owner for key, owner, _ in requests}
    buffer_size = 4096
    for key, owner, spec in requests:
        buffer_size = max(buffer_size, getattr(owner, "buffer_size", 4096))
        meta = _prop_meta(owner, spec["name"])
        if meta is None:
            fallback.append((key, owner, spec))
            continue
        tpl, data_type, prop_type = meta
        try:
            query = tpl.format(self=owner)
        except Exception:
            fallback.append((key, owner, spec))
            continue
        resolved[key] = (query, data_type, prop_type, spec)

    results = {}
    queries = [v[0] for v in resolved.values()]
    raw_values = {}
    for i in range(0, len(queries), SDK_PARAMS_PER_CALL):
        chunk = queries[i:i + SDK_PARAMS_PER_CALL]
        try:
            raw_values.update(zk.sdk.get_device_param(parameters=tuple(chunk),
                                                      buffer_size=buffer_size))
        except ValueError:
            # The SDK wrapper rejects the whole answer when the controller does
            # not know one of the parameters, so read this chunk one by one.
            for key, (query, _, _, spec) in list(resolved.items()):
                if query in chunk:
                    fallback.append((key, owners[key], spec))
                    del resolved[key]
        except Exception as e:
            for key, (query, _, _, _) in resolved.items():
                if query in chunk:
                    results[key] = (None, str(e))

    for key, (query, data_type, prop_type, spec) in resolved.items():
        if key in results:
            continue
        if query not in raw_values:
            results[key] = (None, "parameter not returned by device")
            continue
        try:
            results[key] = (_spec_value(spec, _convert_raw(raw_values[query], data_type, prop_type)), "")
        except Exception as e:
            results[key] = (None, str(e))

    # Params whose shape we couldn't introspect: one call each
    for key, owner, spec in fallback:
        try:
            results[key] = (_spec_value(spec, getattr(owner, spec["name"])), "")
        except Exception as e:
            results[key] = (None, str(e))

    return results


def _spec_value(spec, value):
    """Convert an SDK parameter value by its spec type — selects/ints stay
    numeric so UI select inputs can be prefilled."""
    if value is None:
        return None
    spec_type = spec["type"]
    if spec_type in ("int", "select"):
        return _as_int(value)
    if spec_type == "bool":
        return bool(value) if isinstance(value, bool) else bool(_as_int(value))
    return _value(value)


LINKAGE_EVENT = 6
DOOR_STATUS_EVENT = 255
MAX_SYNC_EVENTS = 10000  # the gateway database keeps no more than this


def _enum_name(enum_cls, code):
    """Enum name, or the raw code when pyzkaccess does not know it."""
    try:
        return enum_cls(int(code)).name
    except ValueError:
        return str(code)


def _event(timestamp, pin, card, door, event_type, in_out, verified):
    """Build one event from raw SDK values. Both event sources go through here,
    so the same event always gets the same shape and is stored once."""
    from pyzkaccess.enums import PassageDirection, VerifyMode

    event_type = int(event_type)
    if event_type == LINKAGE_EVENT:
        # Linkage records reuse Pin for the rule ID and Verified for the
        # trigger event (PULL SDK guide, attached table 7, note 4).
        pin, verify_mode = "", ""
    else:
        verify_mode = _enum_name(VerifyMode, verified)
    return {
        "timestamp": dt_to_str(timestamp),
        "door_id": int(door),
        "card_id": "" if card == "0" else card,
        "pin": "" if pin == "0" else pin,
        "event_type": event_type,
        "entry_exit": _enum_name(PassageDirection, in_out),
        "verify_mode": verify_mode,
    }


def fetch_transactions(zk, since_str=""):
    """Fetch transactions from the device, optionally filtering by timestamp.

    Returns (events, error). Unreadable records are skipped and reported in
    the error, so one bad record cannot hide the rest of the history.
    """
    since_dt = datetime.fromisoformat(since_str) if since_str else None
    events, bad_records, last_error = [], 0, ""
    try:
        for tx in zk.table('Transaction'):
            try:
                timestamp = tx.time
                if since_dt and timestamp <= since_dt:
                    continue
                raw = tx.raw_data
                events.append(_event(timestamp, raw["Pin"], raw["Cardno"], raw["DoorID"],
                                     raw["EventType"], raw["InOutState"], raw["Verified"]))
            except (TypeError, ValueError) as e:
                bad_records += 1
                last_error = str(e)
    except Exception as e:
        return events, str(e)
    if bad_records:
        return events, "skipped %d unreadable record(s), last: %s" % (bad_records, last_error)
    return events, ""


def _parse_rt_lines(lines):
    """Split GetRTLog lines into (events, door_states, error).

    The library parser raises on linkage events and drops the door status
    record, so the lines are parsed here (PULL SDK guide, attached table 7).
    """
    events, door_states, error = [], {}, ""
    for line in lines:
        try:
            stamp, pin, card, door, event_type, in_out, verified = line.strip().split(",")
            if int(event_type) == DOOR_STATUS_EVENT:
                door_states = _door_states(int(pin))
            else:
                timestamp = datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S")
                events.append(_event(timestamp, pin, card, door, event_type, in_out, verified))
        except ValueError as e:
            error = "unreadable record '%s': %s" % (line, e)
    return events, door_states, error


def _door_states(status):
    """Decode the door status word: one byte per door, lowest byte is door 1,
    0 = no sensor, 1 = closed, 2 = open."""
    names = {1: "closed", 2: "open"}
    states = {}
    for index in range(4):
        code = (status >> (8 * index)) & 0xFF
        if code in names:
            states[str(index + 1)] = names[code]
    return states


class PollEvents(ReadCommand):
    name = "poll_events"
    args = {"since": str}

    def execute(self, zk, since=""):
        events, error = fetch_transactions(zk, since)
        payload = {"events": events}
        if error:
            payload["events_error"] = error
        return payload


class StateDump(ReadCommand):
    name = "state_dump"

    def execute(self, zk):
        detect_model(zk)
        hw = {
            "ip": zk.parameters.ip_address,
            "serial_number": zk.parameters.serial_number,
            "device_name": getattr(zk.device_model, 'name', 'Access Controller'),
            "door_count": len(zk.doors),
            "relay_count": len(zk.relays),
            "reader_count": len(zk.readers),
            "aux_input_count": len(zk.aux_inputs)
        }

        doors_data = []
        for i, door in enumerate(zk.doors):
            door_info = {"door_id": i + 1}

            try:
                vm = door.parameters.verify_mode
                door_info["verify_mode"] = str(vm.name) if hasattr(vm, 'name') else str(vm)
            except ValueError as ve:
                door_info["verify_mode"] = "Custom/Unsupported (%s)" % str(ve).split(' ')[0]
            except Exception:
                door_info["verify_mode"] = "Unknown"

            door_info["active"] = not door_info["verify_mode"].startswith(("Custom/Unsupported", "Unknown"))

            for attr in ("lock_on_close", "lock_driver_time", "magnet_alarm_duration"):
                try:
                    val = getattr(door.parameters, attr)
                    door_info[attr] = str(val.name) if hasattr(val, 'name') else val
                except Exception:
                    door_info[attr] = None

            door_info["lock_relay_count"] = len(door.relays.lock)
            door_info["aux_relay_count"] = len(door.relays.aux)
            rn = door.reader.number if hasattr(door.reader, 'number') else None
            door_info["reader"] = "Reader %s" % rn if rn is not None else "Unknown"
            doors_data.append(door_info)

        users, users_error = [], ""
        try:
            users = [u.dict for u in zk.table('User')]
        except Exception as e:
            users_error = str(e)

        # No "since" filter: the gateway drops known events itself, and a filter
        # would hide older events that were missed while it was offline.
        events, events_error = fetch_transactions(zk)
        events = sorted(events, key=lambda e: e["timestamp"])[-MAX_SYNC_EVENTS:]

        # Warm the parameter caches in this same subprocess: batched SDK reads
        # cost a few round-trips here but save a whole Wine start per page view.
        door_params = DoorParams().execute(zk)
        device_params = DeviceParams().execute(zk)

        payload = {
            "hardware": hw,
            "doors": doors_data,
            "users": users,
            "events": events,
            "door_params": door_params,
            "device_params": device_params,
        }
        if users_error:
            payload["users_error"] = users_error
        if events_error:
            payload["events_error"] = events_error
        return payload


class RtEvents(ReadCommand):
    """Realtime event log (GetRTLog). GetRTLog consumes the device-side read
    pointer, so each call yields only events not delivered to any prior call.

    timeout > 0  → keep the (ephemeral) Wine process waiting up to N seconds
                   for events, 1s cadence
    timeout <= 0 → single non-blocking snapshot; the process returns as fast
                   as one round-trip takes (minimal Wine residency)

    `door_states` is the door sensor state reported by the controller; doors
    without a sensor are absent.
    """
    name = "rt_events"
    args = {"timeout": int}

    def execute(self, zk, timeout=3):
        deadline = time.monotonic() + timeout
        events, door_states, error = [], {}, ""
        while True:
            try:
                lines = zk.sdk.get_rt_log(zk.buffer_size)
            except Exception as e:
                if not events:
                    raise
                error = str(e)  # keep events the device already handed over
                break
            new_events, states, parse_error = _parse_rt_lines(lines)
            events.extend(new_events)
            door_states = states or door_states
            error = parse_error or error
            if new_events:
                continue  # the device returns at most 30 records per call
            if events or time.monotonic() >= deadline:
                break
            time.sleep(1)

        payload = {"events": events, "door_states": door_states}
        if error:
            payload["events_error"] = error
        return payload


class SearchDevices(ReadCommand):
    """Broadcast-scan the local subnet for ZKAccess controllers (no connection needed)."""
    name = "search_devices"
    needs_connection = False
    http_path = "device/search"
    http_method = "post"

    def execute(self, zk):
        from pyzkaccess import ZKAccess

        devices = []
        for dev in ZKAccess.search_devices():
            devices.append({
                "ip": str(getattr(dev, "ip", "")),
                "mac": str(getattr(dev, "mac", "")),
                "model": dev.model.name,
                "serial_number": str(getattr(dev, "serial_number", "")),
                "version": str(getattr(dev, "version", "")),
            })
        return {"devices": devices}


def _rule_choices(rules):
    return [[code, value.doc] for code, value in sorted(rules.items())]


class DeviceParams(ReadCommand):
    """Dump all known device-wide parameters."""
    name = "device_params"
    http_path = "device/params"
    http_method = "get"
    cache_key = "device_params"

    def execute(self, zk):
        detect_model(zk)
        owner = zk.parameters
        results = _batch_read_params(
            zk, [(spec["name"], owner, spec) for spec in DEVICE_PARAM_SPECS])

        params, errors = {}, {}
        for spec in DEVICE_PARAM_SPECS:
            value, error = results.get(spec["name"], (None, "not read"))
            params[spec["name"]] = value
            if error:
                errors[spec["name"]] = error
        model = zk.device_model
        payload = {
            "params": params,
            "choices": {
                "anti_passback_rule": _rule_choices(model.anti_passback_rules),
                "interlock": _rule_choices(model.interlock_rules),
            },
        }
        if errors:
            payload["param_errors"] = errors
        return payload


class DoorParams(ReadCommand):
    """Dump the full parameter set for every door."""
    name = "door_params"
    http_path = "doors/params"
    http_method = "get"
    cache_key = "door_params"

    def execute(self, zk):
        detect_model(zk)
        door_list = list(zk.doors)

        # One batched SDK read for every param of every door
        requests = []
        for i, door in enumerate(door_list):
            for spec in DOOR_PARAM_SPECS:
                requests.append(((i, spec["name"]), door.parameters, spec))
        results = _batch_read_params(zk, requests)

        doors = []
        for i, _door in enumerate(door_list):
            entry = {"door_id": i + 1, "params": {}, "param_errors": {}}
            for spec in DOOR_PARAM_SPECS:
                value, error = results.get((i, spec["name"]), (None, "not read"))
                entry["params"][spec["name"]] = value
                if error:
                    entry["param_errors"][spec["name"]] = error
            if not entry["param_errors"]:
                del entry["param_errors"]
            doors.append(entry)
        return {"doors": doors}


def _row_to_dict(schema, row):
    """Table row as the types declared in the schema (e.g. door bitmask as int).

    Raw values are used because pyzkaccess 1.1 decodes every door as allowed
    and cannot decode the linkage output type. Unset fields are left out.
    """
    if schema is None:
        return row.dict
    raw_names = row.fields_mapping()
    raw_data = row.raw_data
    result = {}
    for field in schema["fields"]:
        name = field["name"]
        raw = raw_data[raw_names[name]]
        if raw == "":
            continue
        if field["type"] == "timerange":
            result[name] = getattr(row, name)
        elif field["type"] in ("int", "select", "door_mask"):
            result[name] = int(raw)
        else:
            result[name] = raw
    return result


class ReadTable(ReadCommand):
    """Dump a whole access table (schema-gated)."""
    name = "read_table"
    args = {"table": str}
    http_path = "tables/{table}"
    http_method = "get"
    cache_key = "table:{table}"

    ALLOWED = {"User", "Transaction"} | set(WRITABLE_TABLES)

    WIDE_TABLES = {"Timezone": 1 << 18, "UserAuthorize": 1 << 16,
                   "MultiCard": 1 << 16, "InOutFun": 1 << 16}

    def execute(self, zk, table=""):
        if table not in self.ALLOWED:
            return {"success": False, "error": "Unknown or disallowed table '%s'" % table}

        start = self.WIDE_TABLES.get(table)
        attempts = [start, 1 << 20, 1 << 22] if start else [None, 1 << 18, 1 << 20, 1 << 22]

        last_error = None
        for buffer_size in attempts:
            zk.query_buffer_size = buffer_size
            try:
                rows = []
                for row in zk.table(table_model(table)):
                    rows.append(_row_to_dict(table_schema(table), row))
                # Normalize enums/datetimes/tuples to JSON-friendly values
                return {"rows": json.loads(json.dumps(rows, cls=SafeJSONEncoder)),
                        "buffer_size": buffer_size}
            except Exception as e:
                last_error = e

        return {"success": False,
                "error": "Failed to read table %s (retried with larger buffers): %s" % (table, last_error)}
