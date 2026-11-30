import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from flask import Flask

import ripple_v2


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(ripple_v2, "DB_PATH", str(tmp_path / "ripple-test.db"))
    ripple_v2.init_ripple_db()
    conn = sqlite3.connect(ripple_v2.DB_PATH)
    conn.execute("INSERT INTO departments(name,division) VALUES('Science','Academics')")
    conn.commit()
    conn.close()
    app = Flask(__name__)
    app.secret_key = "test-only"
    app.register_blueprint(ripple_v2.ripple)
    app.config.update(TESTING=True)
    return app.test_client()


def submit_private_problem(client, user_id="student-1"):
    with client.session_transaction() as sess:
        sess["user"] = {"id": user_id, "email": user_id + "@school.test", "name": "Student", "role": "Student"}
    return client.post("/api/ripple/problems", json={
        "title": "Library study space",
        "description": "The study area needs better lighting.",
        "department_id": 2,
        "affected_count": 35,
        "affected_groups": ["Students"],
        "priority": "MEDIUM",
        "visibility": "PRIVATE"
    })


def test_private_intake_uses_server_utc_and_masks_identity(client):
    response = submit_private_problem(client)
    assert response.status_code == 201
    problem = response.get_json()["problem"]
    submitted = datetime.fromisoformat(problem["submitted_at"].replace("Z", "+00:00"))
    deadline = datetime.fromisoformat(problem["proposal_deadline"].replace("Z", "+00:00"))
    assert deadline - submitted == timedelta(hours=168)
    assert problem["problem_code"].startswith(f"RPL-{submitted.year}-")
    assert problem["submitter_id"] == "student-1"

    with client.session_transaction() as sess:
        sess["user"] = {"id": "student-2", "email": "student-2@school.test", "name": "Peer", "role": "Student"}
    assert client.get("/api/ripple/problems").get_json() == []


def test_proposals_are_rejected_at_or_after_deadline(client):
    response = submit_private_problem(client, "student-3")
    assert response.status_code == 201
    problem = response.get_json()["problem"]
    conn = sqlite3.connect(ripple_v2.DB_PATH)
    conn.execute(
        "INSERT INTO role_assignments(user_id,role,department_id,assigned_by,valid_from) VALUES(?,?,?,?,?)",
        ("council-1", "COUNCIL", 2, "admin-1", datetime.now(timezone.utc).isoformat())
    )
    conn.execute(
        "UPDATE problems SET proposal_deadline=? WHERE problem_code=?",
        ((datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat().replace("+00:00", "Z"), problem["problem_code"])
    )
    conn.commit()
    conn.close()
    with client.session_transaction() as sess:
        sess["user"] = {"id": "council-1", "email": "council@school.test", "name": "Council", "role": "Council"}
    result = client.post(f"/api/ripple/problems/{problem['problem_code']}/solutions", json={
        "title": "Lighting upgrade",
        "approach": "Replace old lights with efficient fixtures.",
        "estimated_cost": "Institutional estimate required",
        "estimated_days": 14,
        "resources": "Facilities team"
    })
    assert result.status_code == 422
