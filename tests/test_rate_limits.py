"""Rate limits for signed-in accounts (SEC-02): builds, publishing, cloud, deploys and every change.

The limits live in security.LIMITS and security.WORK_LIMITS; here they are made small so a few
requests reach them.
"""

from __future__ import annotations

import importlib

from conftest import make_app

from prg32_construction_kit import security
from prg32_construction_kit.auth import create_user

kit_db = importlib.import_module("prg32_construction_kit.db")
PASSWORD = "student-password-1"


def app_with(tmp_path, **limits):
    app = make_app(tmp_path, THROTTLE_LIMITS={name: value for name, value in limits.items()})
    with app.app_context():
        create_user("ada", "ada@school.test", PASSWORD)
        create_user("bob", "bob@school.test", PASSWORD)
    return app


def student(app, name="ada"):
    return app.test_client(login=(name, PASSWORD))


def new_project(browser, title="Game"):
    return browser.post("/api/projects", json={"title": title})


def test_every_counted_action_is_a_real_route(app):
    routes = {(method, rule.rule) for rule in app.url_map.iter_rules() for method in rule.methods}
    missing = [key for key in security.WORK_LIMITS if key not in routes]
    assert missing == []
    assert set(security.WORK_LIMITS.values()) <= set(security.LIMITS)


def test_changes_are_limited_per_account_but_reading_is_not(tmp_path):
    app = app_with(tmp_path, api_write=(3, 3600))
    ada = student(app)
    for number in range(3):
        assert new_project(ada, f"Game {number}").status_code in (200, 201)
    refused = new_project(ada, "One too many")
    assert refused.status_code == 429
    assert 0 < int(refused.headers["Retry-After"]) <= 3600
    assert refused.get_json()["retry_after"] == int(refused.headers["Retry-After"])
    assert ada.get("/api/projects").status_code == 200          # reading still works
    assert new_project(student(app, "bob"), "Bob's").status_code in (200, 201)   # another student is not affected
    admin = app.test_client()
    for number in range(5):                                     # administrators are not counted
        assert new_project(admin, f"Admin {number}").status_code in (200, 201)


def test_a_limit_ends_with_its_window(tmp_path, monkeypatch):
    now = {"t": 1_000_000}
    monkeypatch.setattr(security, "_now", lambda: now["t"])
    app = app_with(tmp_path, api_write=(1, 600))
    ada = student(app)
    assert new_project(ada).status_code in (200, 201)
    assert new_project(ada).status_code == 429
    now["t"] += 600
    assert new_project(ada).status_code in (200, 201)


def test_builds_have_their_own_limit(tmp_path):
    app = app_with(tmp_path, build_user=(2, 3600))
    ada = student(app)
    project = new_project(ada).get_json()
    project_id = (project.get("project") or project)["id"]
    # Counted before the build starts, whatever happens next (here: no toolchain, or a refusal).
    for _ in range(2):
        assert ada.post(f"/api/projects/{project_id}/package", json={}).status_code != 429
    assert ada.post(f"/api/projects/{project_id}/run", json={}).status_code == 429
    assert ada.post(f"/api/projects/{project_id}/package", json={}).status_code == 429
    # Saving is a different limit, so the student can keep working on the game.
    assert ada.put(f"/api/projects/{project_id}", json={"title": "Still saving"}).status_code != 429


def test_a_refusal_is_in_the_audit_log_without_the_request(tmp_path):
    app = app_with(tmp_path, publish_user=(1, 3600))
    ada = student(app)
    ada.post("/api/publish", json={"secret_word": "do-not-keep"})
    assert ada.post("/api/publish", json={"secret_word": "do-not-keep"}).status_code == 429
    with app.app_context():
        rows = kit_db.db.session.execute(kit_db.text(
            "SELECT target_id, outcome, metadata FROM audit_events WHERE action = 'rate_limited'")).all()
    assert [(row[0], row[1]) for row in rows] == [("/api/publish", "denied")]
    assert "publish_user" in rows[0][2] and "do-not-keep" not in rows[0][2]


def test_signing_out_is_never_limited(tmp_path):
    app = app_with(tmp_path, api_write=(1, 3600))
    ada = student(app)
    new_project(ada)
    assert new_project(ada).status_code == 429
    assert ada.post("/auth/logout").status_code in (200, 302)


def test_wrong_current_passwords_lock_the_password_change(tmp_path):
    app = app_with(tmp_path)
    ada = student(app)
    for _ in range(5):
        answer = ada.post("/auth/password", json={"current_password": "guess", "new_password": "another-password-9"})
        assert answer.status_code == 400
    locked = ada.post("/auth/password", json={"current_password": PASSWORD, "new_password": "another-password-9"})
    assert locked.status_code == 429 and int(locked.headers["Retry-After"]) > 0
    # Bob's account is not affected.
    bob = student(app, "bob")
    assert bob.post("/auth/password", json={"current_password": PASSWORD,
                                            "new_password": "another-password-9"}).status_code == 200
    with app.app_context():
        denied = kit_db.db.session.execute(kit_db.text(
            "SELECT COUNT(*) FROM audit_events WHERE action = 'password_change' AND outcome = 'denied'")).scalar()
    assert denied == 5


def test_a_right_password_clears_the_wrong_ones(tmp_path):
    app = app_with(tmp_path)
    ada = student(app)
    for _ in range(4):
        ada.post("/auth/password", json={"current_password": "guess", "new_password": "another-password-9"})
    assert ada.post("/auth/password", json={"current_password": PASSWORD,
                                            "new_password": "another-password-9"}).status_code == 200
    for _ in range(4):
        assert ada.post("/auth/password", json={"current_password": "guess",
                                                "new_password": "third-password-77"}).status_code == 400
