"""Optional login: cookie sessions, and the cross-site guard that is always on."""
import pytest

from backend import auth


@pytest.fixture()
def secured(client, monkeypatch):
    monkeypatch.setenv("WEB_USER", "admin")
    monkeypatch.setenv("WEB_PASSWORD", "žalias")
    monkeypatch.setattr(auth, "FAILED_LOGIN_DELAY_SECONDS", 0)
    monkeypatch.setattr(auth, "_sessions", {})
    return client


def log_in(client, password="žalias"):
    return client.post("/api/login", json={"username": "admin", "password": password})


class TestLogin:
    def test_open_without_credentials(self, client):
        assert client.get("/api/session").json() == {"auth_enabled": False, "logged_in": False}
        assert client.get("/api/users").status_code == 200

    def test_everything_needs_a_session(self, secured, fake_bridge):
        from backend import main
        for route in main.app.routes:
            if not route.path.startswith("/api/") or route.path in main.PUBLIC_API_PATHS:
                continue
            path = route.path.replace("{", "").replace("}", "")
            for method in route.methods - {"HEAD"}:
                assert secured.request(method, path).status_code == 401, (method, path)
        assert fake_bridge.calls == []

    def test_login_and_logout(self, secured):
        response = log_in(secured)
        cookie = response.headers["set-cookie"].lower()
        assert "httponly" in cookie and "samesite=strict" in cookie
        assert secured.get("/api/users").status_code == 200

        token = secured.cookies[auth.SESSION_COOKIE]
        secured.post("/api/logout")
        secured.cookies.set(auth.SESSION_COOKIE, token)
        assert secured.get("/api/users").status_code == 401  # the token itself is dead

    def test_wrong_password_and_made_up_token(self, secured):
        assert log_in(secured, "nope").status_code == 401
        secured.cookies.set(auth.SESSION_COOKIE, "made-up")
        assert secured.get("/api/users").status_code == 401

    def test_expired_session(self, secured, monkeypatch):
        monkeypatch.setattr(auth, "SESSION_SECONDS", -1)
        log_in(secured)
        assert not any(auth.is_valid_session(token) for token in auth._sessions)

    def test_half_configured_refuses_to_start(self, monkeypatch):
        monkeypatch.setenv("WEB_USER", "admin")
        monkeypatch.delenv("WEB_PASSWORD", raising=False)
        with pytest.raises(RuntimeError):
            auth.check_config()


class TestCrossSiteGuard:
    def test_other_site_cannot_open_a_door(self, client, fake_bridge):
        response = client.post("/api/relays/1/trigger", headers={"Origin": "https://evil.example"})
        assert response.status_code == 403 and fake_bridge.calls == []

    def test_own_page_and_scripts_can(self, client):
        own_page = {"Origin": "http://gateway:8000", "X-Requested-With": "zkt-gateway"}
        assert client.post("/api/relays/1/trigger", headers=own_page).json()["success"] is True
        assert client.post("/api/relays/1/trigger").json()["success"] is True
