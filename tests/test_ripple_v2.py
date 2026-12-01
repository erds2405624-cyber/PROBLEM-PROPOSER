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


@pytest.mark.parametrize("count,expected", [
    (0, 0), (1, 1), (2, 2), (5, 2), (10, 2),
    (15, 3), (20, 4), (30, 6), (100, 20)
])
def test_canonical_hod_shortlist_quota(count, expected):
    assert ripple_v2.shortlist_quota(count) == expected


def test_jurisdiction_is_department_configured_not_student_selected(client):
    with client.session_transaction() as sess:
        sess["user"] = {"id": "admin-1", "email": "admin@school.test", "name": "Admin", "role": "Admin"}
    configured = client.post("/api/ripple/admin/jurisdictions", json={
        "department_id": 2, "requires_council": True, "requires_teacher": False,
        "authorization_ref": "GOV-2026-01", "reason": "Science department governance setup"
    })
    assert configured.status_code == 200
    response = submit_private_problem(client, "student-jurisdiction")
    assert response.status_code == 201
    problem = response.get_json()["problem"]
    assert problem["requires_council"] == 1
    assert problem["requires_teacher"] == 0


def test_system_admin_cannot_execute_governance_shortlist(client):
    submit_private_problem(client, "student-4")
    conn = sqlite3.connect(ripple_v2.DB_PATH)
    conn.execute("UPDATE problems SET status='HOD_SHORTLISTING' WHERE submitter_id='student-4'")
    conn.commit()
    conn.close()
    problem = sqlite3.connect(ripple_v2.DB_PATH).execute("SELECT problem_code FROM problems WHERE submitter_id='student-4'").fetchone()[0]
    with client.session_transaction() as sess:
        sess["user"] = {"id": "admin-2", "email": "admin@school.test", "name": "Admin", "role": "Admin"}
    response = client.post(f"/api/ripple/problems/{problem}/shortlist", json={"selected": [], "comments": "Not allowed"})
    assert response.status_code == 403


def _assign_role(user_id, role, department_id=2):
    conn = sqlite3.connect(ripple_v2.DB_PATH)
    conn.execute(
        "INSERT INTO role_assignments(user_id,role,department_id,assigned_by,valid_from) VALUES(?,?,?,?,?)",
        (user_id, role, department_id, "admin-test", datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"))
    )
    conn.commit()
    conn.close()


def _login_as(client, user_id, role="Council"):
    with client.session_transaction() as sess:
        sess["user"] = {"id": user_id, "email": user_id + "@school.test", "name": user_id, "role": role}


def test_full_governance_to_verified_resolution(client):
    created = submit_private_problem(client, "student-full")
    assert created.status_code == 201
    problem = created.get_json()["problem"]
    code = problem["problem_code"]

    for uid, role, dept in [
        ("council-full", "COUNCIL", 2), ("teacher-full", "TEACHER", 2),
        ("hod-full", "HOD", 2), ("ha-full", "HIGHER_AUTH", 2),
        ("principal-full", "PRINCIPAL", None), ("impl-full", "IMPL_TEAM", 2),
        ("verifier-full", "VERIFIER", 2)
    ]:
        _assign_role(uid, role, dept)

    _login_as(client, "council-full")
    council = client.post(f"/api/ripple/problems/{code}/solutions", json={
        "title": "Council lighting plan", "approach": "Replace the fixtures.",
        "estimated_cost": "INR 12000", "estimated_days": 10, "resources": "Facilities team"
    })
    assert council.status_code == 201

    _login_as(client, "teacher-full", "Teacher")
    teacher = client.post(f"/api/ripple/problems/{code}/solutions", json={
        "title": "Faculty lighting plan", "approach": "Audit the circuits and replace fixtures.",
        "estimated_cost": "INR 15000", "estimated_days": 12, "resources": "Electrical contractor"
    })
    assert teacher.status_code == 201

    conn = sqlite3.connect(ripple_v2.DB_PATH)
    conn.execute("UPDATE problems SET proposal_deadline=? WHERE problem_code=?",
                 ((datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat().replace("+00:00", "Z"), code))
    conn.commit()
    conn.close()
    ripple_v2.close_expired_windows()

    _login_as(client, "hod-full", "HOD")
    conn = sqlite3.connect(ripple_v2.DB_PATH)
    solution_ids = [r[0] for r in conn.execute("SELECT id FROM solutions WHERE problem_id=(SELECT id FROM problems WHERE problem_code=?)", (code,))]
    conn.close()
    shortlisted = client.post(f"/api/ripple/problems/{code}/shortlist", json={
        "selected": [{"solution_id": sid, "reason": "Meets feasibility and timeline criteria."} for sid in solution_ids],
        "comments": "Both proposals meet the departmental shortlist threshold."
    })
    assert shortlisted.status_code == 200

    _login_as(client, "ha-full", "Higher Authority")
    forwarded = client.post(f"/api/ripple/problems/{code}/higher-authority", json={
        "action": "FORWARD", "comments": "Institutional suitability reviewed; forwarding to Principal."
    })
    assert forwarded.status_code == 200

    _login_as(client, "principal-full", "Principal")
    approved = client.post(f"/api/ripple/problems/{code}/principal", json={
        "action": "APPROVE", "solution_id": solution_ids[0],
        "team_name": "Facilities Implementation Team", "owner_user_id": "impl-full",
        "target_date": "2027-01-15", "comments": "Approved for implementation with assigned owner."
    })
    assert approved.status_code == 200

    conn = sqlite3.connect(ripple_v2.DB_PATH)
    task_id = conn.execute("SELECT id FROM implementation_tasks WHERE problem_id=(SELECT id FROM problems WHERE problem_code=?)", (code,)).fetchone()[0]
    conn.close()

    _login_as(client, "impl-full", "Implementation Team")
    progress = client.post(f"/api/ripple/tasks/{task_id}/status", json={"status": "IN_PROGRESS", "note": "Work started."})
    assert progress.status_code == 200
    evidence = client.post(f"/api/ripple/tasks/{task_id}/evidence", json={
        "file_name": "completion.pdf", "file_uri": "s3://institutional-evidence/completion.pdf",
        "sha256": "a" * 64, "description": "Completion report"
    })
    assert evidence.status_code == 201
    submitted_for_verification = client.post(f"/api/ripple/tasks/{task_id}/status", json={
        "status": "VERIFICATION_REQUIRED", "note": "Implementation evidence submitted for independent review."
    })
    assert submitted_for_verification.status_code == 200

    _login_as(client, "verifier-full", "Verifier")
    verified = client.post(f"/api/ripple/tasks/{task_id}/verify", json={
        "outcome": "PASS", "remarks": "Evidence reviewed; work meets the approved scope."
    })
    assert verified.status_code == 200
    assert verified.get_json()["problem_status"] == "RESOLVED"


def test_council_and_teachers_can_view_and_propose_across_departments_without_fulfilling_required_group(client):
    # Department 2 is the fixture department; create a separate destination department.
    conn = sqlite3.connect(ripple_v2.DB_PATH)
    conn.execute("INSERT INTO departments(name,division) VALUES('Arts','Academics')")
    destination_id = conn.execute("SELECT id FROM departments WHERE name='Arts'").fetchone()[0]
    conn.execute(
        "INSERT INTO role_assignments(user_id,role,department_id,assigned_by,valid_from) VALUES(?,?,?,?,?)",
        ("cross-council", "COUNCIL", 2, "admin-test", datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"))
    )
    conn.commit()
    conn.close()

    with client.session_transaction() as sess:
        sess["user"] = {"id": "student-arts", "email": "student@school.test", "name": "Student", "role": "Student"}
    created = client.post("/api/ripple/problems", json={
        "title": "Arts studio equipment",
        "description": "Shared equipment needs maintenance.",
        "department_id": destination_id,
        "affected_count": 12,
        "affected_groups": ["Arts students"],
        "priority": "MEDIUM",
        "visibility": "PRIVATE"
    })
    assert created.status_code == 201
    code = created.get_json()["problem"]["problem_code"]

    with client.session_transaction() as sess:
        sess["user"] = {"id": "cross-council", "email": "council@school.test", "name": "Council", "role": "Council"}
    visible = client.get("/api/ripple/problems")
    assert any(p["problem_code"] == code for p in visible.get_json())

    proposal = client.post(f"/api/ripple/problems/{code}/solutions", json={
        "title": "Shared equipment maintenance",
        "approach": "Schedule inspection and repair.",
        "estimated_cost": "INR 5000",
        "estimated_days": 7,
        "resources": "Maintenance team"
    })
    assert proposal.status_code == 201

    conn = sqlite3.connect(ripple_v2.DB_PATH)
    flags = conn.execute(
        "SELECT council_req_met,teacher_req_met FROM problems WHERE problem_code=?", (code,)
    ).fetchone()
    conn.close()
    assert flags == (0, 0)


def test_student_can_see_approved_solution_after_final_decision_before_resolution(client):
    created = submit_private_problem(client, "student-publication")
    assert created.status_code == 201
    code = created.get_json()["problem"]["problem_code"]
    conn = sqlite3.connect(ripple_v2.DB_PATH)
    conn.execute(
        "INSERT INTO solutions(id,problem_id,author_id,author_role,title,approach,estimated_cost,estimated_days,resources,submitted_at,status) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        ("SOL-PUBLISHED", conn.execute("SELECT id FROM problems WHERE problem_code=?", (code,)).fetchone()[0],
         "council-1", "COUNCIL", "Approved lighting plan", "Replace the lights.", "INR 10000", 5,
         "Facilities", datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"), "APPROVED")
    )
    conn.execute("UPDATE problems SET status='IMPLEMENTATION_IN_PROGRESS' WHERE problem_code=?", (code,))
    conn.commit()
    conn.close()
    with client.session_transaction() as sess:
        sess["user"] = {"id": "student-publication", "email": "student@school.test", "name": "Student", "role": "Student"}
    dossier = client.get(f"/api/ripple/problems/{code}/dossier").get_json()
    assert [s["id"] for s in dossier["solutions"]] == ["SOL-PUBLISHED"]
