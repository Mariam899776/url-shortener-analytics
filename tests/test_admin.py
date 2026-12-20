import pytest
from app.db import Setting, SessionLocal


@pytest.fixture(autouse=True)
def fresh_admin():
    with SessionLocal() as db:
        db.query(Setting).delete()
        db.commit()


def auth(tok):
    return {"authorization": f"Bearer {tok}"}


def test_first_run_sets_password_once(client):
    assert client.get("/api/admin/status").json() == {"configured": False}
    assert client.post("/api/admin/setup", json={"password": "short", "setup_token": "test-setup-token"}).status_code == 422
    r = client.post("/api/admin/setup", json={"password": "correct horse", "setup_token": "test-setup-token"})
    assert r.status_code == 200 and r.json()["token"]
    assert client.get("/api/admin/status").json() == {"configured": True}
    assert client.post("/api/admin/setup", json={"password": "attacker pw 1", "setup_token": "test-setup-token"}).status_code == 409


def test_first_run_needs_the_setup_token(client):
    assert client.post("/api/admin/setup", json={"password": "correct horse"}).status_code == 403
    assert client.post("/api/admin/setup",
                       json={"password": "correct horse", "setup_token": "wrong"}).status_code == 403
    assert client.get("/api/admin/status").json() == {"configured": False}


def test_login_and_protection(client):
    client.post("/api/admin/setup", json={"password": "correct horse", "setup_token": "test-setup-token"})
    assert client.get("/api/admin/overview").status_code == 401
    assert client.get("/api/admin/overview", headers=auth("garbage")).status_code == 401
    assert client.post("/api/admin/login", json={"password": "wrong"}).status_code == 401
    tok = client.post("/api/admin/login", json={"password": "correct horse"}).json()["token"]
    assert client.get("/api/admin/overview", headers=auth(tok)).status_code == 200


def test_login_rate_limited(client):
    client.post("/api/admin/setup", json={"password": "correct horse", "setup_token": "test-setup-token"})
    codes = [client.post("/api/admin/login", json={"password": "bad"}).status_code for _ in range(12)]
    assert codes[:9].count(401) == 9 and 429 in codes


def test_moderation_flow(client, make):
    tok = client.post("/api/admin/setup", json={"password": "correct horse", "setup_token": "test-setup-token"}).json()["token"]
    link = make("https://example.com/x")
    ov = client.get("/api/admin/overview", headers=auth(tok)).json()
    assert any(l["code"] == link["code"] for l in ov["links"]) and ov["totals"]["links"] >= 1
    assert client.post(f"/api/admin/links/{link['code']}/disable", headers=auth(tok)).status_code == 200
    assert client.get("/" + link["code"]).status_code == 451
    assert client.post(f"/api/admin/links/{link['code']}/enable", headers=auth(tok)).status_code == 200
    assert client.get("/" + link["code"]).status_code == 302
    assert client.delete(f"/api/admin/links/{link['code']}", headers=auth(tok)).status_code == 200
    assert client.get("/" + link["code"]).status_code == 404
    assert client.post("/api/admin/links/nope/disable", headers=auth(tok)).status_code == 404


def test_moderation_requires_login(client, make):
    link = make()
    assert client.post(f"/api/admin/links/{link['code']}/disable").status_code == 401
    assert client.delete(f"/api/admin/links/{link['code']}").status_code == 401


def test_only_this_machine_may_create_the_first_admin(monkeypatch):
    from app.admin import first_admin_allowed

    class Req:
        def __init__(self, host):
            self.client = type("C", (), {"host": host})()

    monkeypatch.delenv("ADMIN_SETUP_TOKEN", raising=False)
    assert first_admin_allowed(Req("127.0.0.1"), "") is True
    assert first_admin_allowed(Req("::1"), "") is True
    assert first_admin_allowed(Req("203.0.113.9"), "") is False

    monkeypatch.setenv("ADMIN_SETUP_TOKEN", "deploy-token")
    assert first_admin_allowed(Req("203.0.113.9"), "deploy-token") is True
    assert first_admin_allowed(Req("203.0.113.9"), "wrong") is False


def test_lost_password_can_be_replaced_with_the_reset_token(client, monkeypatch):
    monkeypatch.delenv("ADMIN_RESET_TOKEN", raising=False)
    client.post("/api/admin/setup", json={"password": "correct horse", "setup_token": "test-setup-token"})
    assert client.post("/api/admin/setup", json={"password": "new password 1"}).status_code == 409
    assert client.post("/api/admin/setup", json={"password": "new password 1", "setup_token": "nope"}).status_code == 409
    assert client.post("/api/admin/login", json={"password": "correct horse"}).status_code == 200

    monkeypatch.setenv("ADMIN_RESET_TOKEN", "deploy-reset")
    r = client.post("/api/admin/setup", json={"password": "new password 1", "setup_token": "deploy-reset"})
    assert r.status_code == 200 and r.json()["token"]
    assert client.post("/api/admin/login", json={"password": "correct horse"}).status_code == 401
    tok = client.post("/api/admin/login", json={"password": "new password 1"}).json()["token"]
    assert client.get("/api/admin/overview", headers=auth(tok)).status_code == 200


def test_reset_token_does_not_create_the_first_admin(client, monkeypatch):
    monkeypatch.setenv("ADMIN_RESET_TOKEN", "deploy-reset")
    monkeypatch.delenv("ADMIN_SETUP_TOKEN", raising=False)
    assert client.post("/api/admin/setup", json={"password": "correct horse", "setup_token": "deploy-reset"}).status_code == 403
    assert client.get("/api/admin/status").json() == {"configured": False}
