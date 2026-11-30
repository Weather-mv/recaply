"""Developer mode: access levels, plans, trials, cancelling subscriptions, deleting users, the log and the page."""

import os
import re
import time

import pytest
from flask import Flask

import accounts

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setattr(accounts, "DB_PATH", str(tmp_path / "users.db"))
    monkeypatch.setattr(accounts._local, "con", None, raising=False)
    accounts.init()
    dev = accounts.create_user("dev@example.test", "Dev", "a-long-password")      # first account = developer
    ana = accounts.create_user("ana@example.test", "Ana", "a-long-password")
    yield dev, ana
    con = getattr(accounts._local, "con", None)
    if con:
        con.close()
    accounts._local.con = None


def test_full_access_and_blocking(db):
    dev, ana = db
    assert dev["is_admin"] and not ana["is_admin"]
    accounts.set_access(dev, ana["id"], "full")
    e = accounts.entitlements(accounts.get(ana["id"]))
    assert e["plan"] == "pro" and e["limit"] is None and e["can_create"] and not e["watermark"]

    token = accounts.issue_token(accounts.get(ana["id"]))
    assert accounts.user_for_token(token)
    accounts.set_access(dev, ana["id"], "blocked")
    blocked = accounts.get(ana["id"])
    assert accounts.is_blocked(blocked) and not accounts.entitlements(blocked)["can_create"]
    assert accounts.user_for_token(token) is None                          # signed out of the app
    with pytest.raises(ValueError):
        accounts.set_access(dev, dev["id"], "blocked")                     # never yourself


def test_plans_trials_and_cancelling(db):
    dev, ana = db
    accounts.give_plan(dev, ana["id"], "starter", 30)
    u = accounts.get(ana["id"])
    assert accounts.plan_of(u) == "starter" and u["period_ends"] > time.time() + 29 * 86400
    accounts.give_plan(dev, ana["id"], "pro")
    assert accounts.plan_of(accounts.get(ana["id"])) == "pro"

    accounts.cancel_subscription(dev, ana["id"], now=False)
    u = accounts.get(ana["id"])
    assert u["plan_status"] == "canceled" and accounts.plan_of(u) == "pro"     # lasts until the period ends
    accounts.cancel_subscription(dev, ana["id"], now=True)
    assert accounts.plan_of(accounts.get(ana["id"])) == "free"
    with pytest.raises(ValueError):
        accounts.cancel_subscription(dev, ana["id"])                         # nothing left to cancel

    accounts.charge(accounts.get(ana["id"]), ["a", "b"])
    before = accounts.get(ana["id"])["trial_ends"]
    accounts.extend_trial(dev, ana["id"], 7)
    u = accounts.get(ana["id"])
    assert u["trial_ends"] >= before + 7 * 86400 - 1 and accounts.used(u, "free") == 0


def test_cancelling_with_stripe_cancels_there_too(db, monkeypatch):
    dev, ana = db
    calls = []
    monkeypatch.setattr(accounts, "STRIPE_KEY", "sk_test_x")
    monkeypatch.setattr(accounts, "stripe", lambda method, path, params=None: calls.append((method, path, params)) or {})
    accounts.update(ana["id"], plan="pro", plan_status="active", stripe_sub="sub_123")
    accounts.cancel_subscription(dev, ana["id"], now=False)
    accounts.update(ana["id"], plan_status="active")
    accounts.cancel_subscription(dev, ana["id"], now=True)
    assert calls == [("POST", "subscriptions/sub_123", {"cancel_at_period_end": True}), ("DELETE", "subscriptions/sub_123", None)]
    assert accounts.get(ana["id"])["stripe_sub"] is None


def test_developers_and_deleting(db):
    dev, ana = db
    with pytest.raises(ValueError):
        accounts.set_admin(dev, dev["id"], False)                            # the last developer stays
    accounts.set_admin(dev, ana["id"], True)
    assert accounts.get(ana["id"])["is_admin"]
    with pytest.raises(ValueError):
        accounts.admin_delete_user(dev, dev["id"])
    accounts.admin_delete_user(dev, ana["id"])
    assert accounts.get(ana["id"]) is None
    log = accounts.admin_log()
    assert [e["action"] for e in log][:2] == ["deleted", "developer"] and log[0]["target_email"] == "ana@example.test"


def test_admin_password_reset(db):
    dev, ana = db
    old_hash = accounts.get(ana["id"])["pw_hash"]
    new_password = accounts.admin_reset_password(dev, ana["id"])
    user = accounts.get(ana["id"])
    assert user["pw_hash"] != old_hash                                   # changed, and never the old one
    assert accounts.authenticate(ana["email"], new_password)             # the new one works
    assert not accounts.authenticate(ana["email"], "a-long-password")    # the old one doesn't
    log = accounts.admin_log()
    assert log[0]["action"] == "password reset" and new_password not in str(log[0])   # never logged
    with pytest.raises(ValueError):
        accounts.admin_reset_password(dev, 999999)


def test_list_and_stats(db):
    dev, ana = db
    accounts.set_access(dev, ana["id"], "full")
    assert [u["email"] for u in accounts.list_users("ana")] == ["ana@example.test"]
    assert [u["email"] for u in accounts.list_users(flt="full")] == ["ana@example.test"]
    assert "pw_hash" not in accounts.list_users()[0]
    s = accounts.stats()
    assert s["users"] == 2 and s["full"] == 1 and s["admins"] == 1


# ---------------------------------------------------------------- the page

@pytest.fixture
def web(db):
    import auth
    app = Flask(__name__, template_folder=os.path.join(ROOT, "templates"), static_folder=os.path.join(ROOT, "static"))
    app.add_url_rule("/", "landing", lambda: "home")
    app.add_url_rule("/studio", "app_home", lambda: "studio")
    auth.init_app(app)
    c = app.test_client()

    def login(user):
        with c.session_transaction() as s:
            s.update(uid=user["id"], sv=accounts.get(user["id"])["session_ver"], csrf="tok")
    return c, login


def test_only_developers_see_the_page(web, db):
    c, login = web
    dev, ana = db
    login(ana)
    assert c.get("/dev").status_code == 404
    assert c.post(f"/dev/users/{dev['id']}/access", data={"csrf_token": "tok", "access": "blocked"}).status_code == 404
    login(dev)
    r = c.get("/dev")
    assert r.status_code == 200 and b"ana@example.test" in r.data and b"Developer mode" in r.data


def test_page_actions(web, db):
    c, login = web
    dev, ana = db
    login(dev)
    r = c.post(f"/dev/users/{ana['id']}/access", data={"csrf_token": "tok", "access": "full"})
    assert r.status_code == 302 and accounts.get(ana["id"])["access"] == "full"
    assert c.post(f"/dev/users/{ana['id']}/access", data={"access": ""}).status_code == 302       # no CSRF token: refused
    assert accounts.get(ana["id"])["access"] == "full"

    c.post(f"/dev/users/{ana['id']}/delete", data={"csrf_token": "tok", "confirm": "wrong@example.test"})
    assert accounts.get(ana["id"])                                                                # not deleted
    c.post(f"/dev/users/{ana['id']}/delete", data={"csrf_token": "tok", "confirm": "ANA@example.test"})
    assert accounts.get(ana["id"]) is None
    page = c.get("/dev").data.decode()
    assert "ana@example.test was deleted" in page and re.search(r"deleted.*ana@example\.test", page, re.S)


def test_page_password_reset(web, db):
    c, login = web
    dev, ana = db
    login(dev)
    r = c.post(f"/dev/users/{ana['id']}/password", data={"csrf_token": "tok"})
    assert r.status_code == 302
    page = c.get("/dev").data.decode()
    assert f"{ana['email']}&#39;s password is now:" in page
    match = re.search(r"password is now: (\S+)", page)
    assert match and accounts.authenticate(ana["email"], match.group(1))


def test_blocked_user_cannot_log_in(web, db):
    c, login = web
    dev, ana = db
    login(ana)
    accounts.set_access(dev, ana["id"], "blocked")
    assert c.get("/dev").status_code in (302, 401)                     # the old session is gone
    with c.session_transaction() as s:
        s["csrf"] = "tok"
    r = c.post("/login", data={"csrf_token": "tok", "email": "ana@example.test", "password": "a-long-password"})
    assert r.status_code == 401 and b"disabled" in r.data
