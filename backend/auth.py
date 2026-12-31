"""Optional login for the web UI and REST API.

Enabled when WEB_USER and WEB_PASSWORD are set. A successful login hands out a
random session token in an HttpOnly cookie; the API accepts nothing else.
"""
import asyncio
import hmac
import os
import secrets
import time
from typing import Dict, Optional, Tuple

SESSION_COOKIE = "zkt_session"
SESSION_SECONDS = 7 * 24 * 3600
FAILED_LOGIN_DELAY_SECONDS = 1.0

# shortcut: sessions live in this process, so a restart logs everyone out;
# move them to the database if the API ever runs with more than one worker
_sessions: Dict[str, float] = {}
_login_lock = asyncio.Lock()


def _credentials() -> Tuple[str, str]:
    return os.environ.get("WEB_USER", ""), os.environ.get("WEB_PASSWORD", "")


def is_enabled() -> bool:
    return any(_credentials())


def check_config() -> None:
    """Refuse to start half-configured instead of silently running open."""
    if is_enabled() and not all(_credentials()):
        raise RuntimeError("Set both WEB_USER and WEB_PASSWORD, or neither")


def _matches(username: str, password: str) -> bool:
    expected_user, expected_password = _credentials()
    user_ok = hmac.compare_digest(username.encode(), expected_user.encode())
    password_ok = hmac.compare_digest(password.encode(), expected_password.encode())
    return user_ok and password_ok


async def login(username: str, password: str) -> Optional[str]:
    """Return a new session token, or None for wrong credentials."""
    # One attempt at a time, so parallel guesses cannot skip the delay
    async with _login_lock:
        if not _matches(username, password):
            await asyncio.sleep(FAILED_LOGIN_DELAY_SECONDS)
            return None
    now = time.time()
    for token in [t for t, expires in _sessions.items() if expires <= now]:
        del _sessions[token]
    token = secrets.token_urlsafe(32)
    _sessions[token] = now + SESSION_SECONDS
    return token


def logout(token: Optional[str]) -> None:
    _sessions.pop(token, None)


def is_valid_session(token: Optional[str]) -> bool:
    return _sessions.get(token, 0) > time.time()
