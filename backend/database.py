import sqlite3
import json
import os
from contextlib import contextmanager

DB_PATH = os.getenv("DB_PATH", "data/gateway.db")

def init_db():
    os.makedirs(os.path.dirname(DB_PATH) if os.path.dirname(DB_PATH) else '.', exist_ok=True)
    with get_db() as conn:
        cursor = conn.cursor()

        cursor.execute('''
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT,
                door_id INTEGER,
                card_id TEXT,
                pin TEXT,
                event_type INTEGER
            )
        ''')
            
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS users (
                pin TEXT PRIMARY KEY,
                card TEXT,
                password TEXT,
                group_id TEXT,
                start_time TEXT,
                end_time TEXT,
                super_authorize BOOLEAN
            )
        ''')
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS hardware (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        ''')
        # Gateway-side enrichment: the device User table has no name field,
        # so cardholder names live here keyed by pin and never hit the device
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS user_names (
                pin TEXT PRIMARY KEY,
                name TEXT
            )
        ''')
        # Door and schedule names: the controller only knows numbers
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS names (
                kind TEXT,
                id INTEGER,
                name TEXT NOT NULL,
                PRIMARY KEY (kind, id)
            )
        ''')
        # Cached device reads (params, access tables). The API serves these
        # without touching the controller until a write invalidates them or
        # the user explicitly refreshes.
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS device_cache (
                key TEXT PRIMARY KEY,
                value TEXT,
                fetched_at TEXT
            )
        ''')
        # Migrate: add event detail columns if coming from an older schema
        for column, ddl in (("entry_exit", "TEXT"), ("verify_mode", "TEXT")):
            cols = [r[1] for r in cursor.execute("PRAGMA table_info(events)")]
            if column not in cols:
                cursor.execute(f"ALTER TABLE events ADD COLUMN {column} {ddl}")

        # Older versions stored "no card"/"no PIN" as "0" in some rows
        for column in ("card_id", "pin"):
            cursor.execute(f"UPDATE OR REPLACE events SET {column} = '' WHERE {column} = '0'")

        # The cached shape may differ between releases; re-read after a restart
        cursor.execute("DELETE FROM device_cache")

        # Remove duplicates before enforcing uniqueness (keeps earliest row)
        cursor.execute('''
            DELETE FROM events WHERE id NOT IN (
                SELECT MIN(id) FROM events
                GROUP BY timestamp, door_id, event_type, card_id, pin
            )
        ''')
        cursor.execute('DROP INDEX IF EXISTS idx_events_dedup')
        cursor.execute('''
            CREATE UNIQUE INDEX IF NOT EXISTS idx_events_dedup
            ON events (timestamp, door_id, event_type, card_id, pin)
        ''')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_events_pin ON events (pin, timestamp)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_events_card ON events (card_id, timestamp)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_users_card ON users (card)')
        conn.commit()

@contextmanager
def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    try:
        yield conn
    finally:
        conn.close()


MAX_EVENTS = 10000
NAMED_KINDS = ("door", "schedule")

def save_events(events_list):
    """Insert events atomically; the UNIQUE index on idx_events_dedup handles dedup."""
    rows = [
        (ev['timestamp'], ev.get('door_id', 0), ev.get('card_id', ''), ev.get('pin', ''),
         ev.get('event_type', 0), ev.get('entry_exit', ''), ev.get('verify_mode', ''))
        for ev in events_list
    ]
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.executemany('''
            INSERT OR IGNORE INTO events (timestamp, door_id, card_id, pin, event_type, entry_exit, verify_mode)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', rows)
        cursor.execute('''
            DELETE FROM events WHERE id NOT IN (
                SELECT id FROM events ORDER BY timestamp DESC LIMIT ?
            )
        ''', (MAX_EVENTS,))
        conn.commit()

def _write_user(conn, u):
    conn.execute('''
        INSERT OR REPLACE INTO users (pin, card, password, group_id, start_time, end_time, super_authorize)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    ''', (
        u.get('pin', ''),
        u.get('card', ''),
        u.get('password', ''),
        str(u.get('group', '')),
        u.get('start_time', ''),
        u.get('end_time', ''),
        u.get('super_authorize', False)
    ))

def save_users(users_list):
    with get_db() as conn:
        # Full sync: clear users if they've been deleted on device
        conn.execute('DELETE FROM users')
        for u in users_list:
            _write_user(conn, u)
        conn.commit()

def save_user(user):
    """Show a saved user right away instead of after the next full sync."""
    with get_db() as conn:
        _write_user(conn, user)
        conn.commit()

def remove_user(pin):
    with get_db() as conn:
        conn.execute('DELETE FROM users WHERE pin = ?', (str(pin),))
        conn.execute('DELETE FROM user_names WHERE pin = ?', (str(pin),))
        conn.commit()

def save_hardware(hw_dict, doors_list):
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("REPLACE INTO hardware (key, value) VALUES (?, ?)", ("state", json.dumps({
            "hw": hw_dict,
            "doors": doors_list
        })))
        conn.commit()

def cache_set(key, value):
    """Store a device read. `value` must be JSON-serializable."""
    from datetime import datetime, timezone
    with get_db() as conn:
        conn.execute("REPLACE INTO device_cache (key, value, fetched_at) VALUES (?, ?, ?)",
                     (key, json.dumps(value), datetime.now(timezone.utc).isoformat()))
        conn.commit()

def cache_get(key):
    """Return (value, fetched_at) or (None, None) when not cached."""
    with get_db() as conn:
        row = conn.execute("SELECT value, fetched_at FROM device_cache WHERE key = ?",
                           (key,)).fetchone()
    if not row:
        return None, None
    try:
        return json.loads(row["value"]), row["fetched_at"]
    except (ValueError, TypeError):
        return None, None

def cache_invalidate(key):
    """Drop a cache entry, or a whole family when key ends with '*'."""
    with get_db() as conn:
        if key.endswith("*"):
            conn.execute("DELETE FROM device_cache WHERE key LIKE ?", (key[:-1] + "%",))
        else:
            conn.execute("DELETE FROM device_cache WHERE key = ?", (key,))
        conn.commit()

def save_user_name(pin, name):
    with get_db() as conn:
        cursor = conn.cursor()
        if name and str(name).strip():
            cursor.execute("REPLACE INTO user_names (pin, name) VALUES (?, ?)", (str(pin), str(name).strip()))
        else:
            cursor.execute("DELETE FROM user_names WHERE pin = ?", (str(pin),))
        conn.commit()

def get_names():
    """{"door": {id: name}, "schedule": {id: name}}"""
    names = {kind: {} for kind in NAMED_KINDS}
    with get_db() as conn:
        for row in conn.execute("SELECT kind, id, name FROM names"):
            names[row["kind"]][row["id"]] = row["name"]
    return names

def save_name(kind, item_id, name):
    """Store a gateway-side name; an empty name removes it."""
    if kind not in NAMED_KINDS:
        raise ValueError(f"Unknown kind '{kind}'")
    with get_db() as conn:
        if name.strip():
            conn.execute("REPLACE INTO names (kind, id, name) VALUES (?, ?, ?)", (kind, item_id, name.strip()))
        else:
            conn.execute("DELETE FROM names WHERE kind = ? AND id = ?", (kind, item_id))
        conn.commit()

def get_events_name_join():
    """Shared JOIN fragment resolving event -> cardholder name by pin, or by
    card when the event has no pin. Never yields more than one user."""
    return """
        LEFT JOIN users u ON u.pin = CASE WHEN e.pin != '' THEN e.pin ELSE (
            SELECT pin FROM users WHERE card = e.card_id AND card != '' LIMIT 1
        ) END
        LEFT JOIN user_names un ON un.pin = u.pin
    """

def get_latest_event_timestamp():
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT MAX(timestamp) as ts FROM events")
        row = cursor.fetchone()
        return row["ts"] if row and row["ts"] else ""

def get_events_filtered(filters):
    """Filterable event query. Supported filters: limit, door_id, event_types (list),
    q (card/pin substring), dt_from, dt_to (inclusive ISO bounds)."""
    where, params = ["1=1"], []
    if filters.get("door_id"):
        where.append("e.door_id = ?")
        params.append(int(filters["door_id"]))
    if filters.get("event_types"):
        where.append(f"e.event_type IN ({','.join('?' * len(filters['event_types']))})")
        params.extend(filters["event_types"])
    if filters.get("q"):
        where.append("(e.card_id LIKE ? OR e.pin LIKE ? OR un.name LIKE ?)")
        q = f"%{filters['q']}%"
        params.extend((q, q, q))
    if filters.get("dt_from"):
        where.append("e.timestamp >= ?")
        params.append(filters["dt_from"])
    if filters.get("dt_to"):
        where.append("e.timestamp <= ?")
        params.append(filters["dt_to"])
    limit = min(int(filters.get("limit") or 100), 1000)

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            f"SELECT e.*, COALESCE(un.name, '') AS user_name FROM events e "
            f"{get_events_name_join()} "
            f"WHERE {' AND '.join(where)} "
            f"ORDER BY e.timestamp DESC LIMIT ?", (*params, limit)
        )
        return [dict(row) for row in cursor.fetchall()]

def count_events_per_day(first_day):
    """[{day, event_type, count}] from first_day (YYYY-MM-DD) on."""
    with get_db() as conn:
        rows = conn.execute("""
            SELECT substr(timestamp, 1, 10) AS day, event_type, COUNT(*) AS count
            FROM events WHERE timestamp >= ? GROUP BY day, event_type ORDER BY day, event_type
        """, (first_day,)).fetchall()
    return [dict(row) for row in rows]

def get_users():
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute('''
            SELECT u.*,
                   NULLIF(MAX(
                       COALESCE((SELECT MAX(timestamp) FROM events WHERE pin = u.pin), ''),
                       COALESCE((SELECT MAX(timestamp) FROM events
                                 WHERE card_id = u.card AND u.card != ''), '')
                   ), '') AS last_used,
                   COALESCE((SELECT name FROM user_names WHERE pin = u.pin), '') AS name
            FROM users u
        ''')
        return [dict(row) for row in cursor.fetchall()]

def get_hardware():
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT value FROM hardware WHERE key = 'state'")
        row = cursor.fetchone()
        return json.loads(row['value']) if row else {"hw": {}, "doors": []}

def get_latest_event_per_door():
    """Retrieve the single most recent recorded event for each distinct door"""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(f'''
            SELECT e.*, COALESCE(un.name, '') AS user_name
            FROM events e
            {get_events_name_join()}
            WHERE e.id IN (
                SELECT id FROM (
                    SELECT id, ROW_NUMBER() OVER (
                        PARTITION BY door_id ORDER BY timestamp DESC, id DESC
                    ) AS position FROM events
                ) WHERE position = 1
            )
        ''')
        return [dict(row) for row in cursor.fetchall()]

def get_door_contacts():
    """Last known sensor state per door ({door_id: "open"|"closed"}) from
    the door opened (200) / door closed (201) events."""
    with get_db() as conn:
        rows = conn.execute('''
            SELECT door_id, event_type FROM events
            WHERE event_type IN (200, 201) ORDER BY timestamp, id
        ''').fetchall()
    return {row["door_id"]: "open" if row["event_type"] == 200 else "closed" for row in rows}
