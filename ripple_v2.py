"""RIPPLE v2 governance workflow API.

This module is deliberately isolated from the legacy Campus Voice tables. It adds the
canonical PRD v2 workflow without rewriting legacy data or pretending unresolved
institutional policy decisions have been approved.
"""
import hashlib
import json
import math
import os
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import Blueprint, current_app, jsonify, request, session, render_template

ripple = Blueprint("ripple_v2", __name__)
DB_PATH = os.environ.get("RIPPLE_DB_PATH", os.path.join(os.path.dirname(__file__), "ripple_v2.db"))
ROLES = {"STUDENT", "COUNCIL", "TEACHER", "HOD", "HIGHER_AUTH", "PRINCIPAL", "ED", "IMPL_TEAM", "VERIFIER", "SYS_ADMIN"}
TASK_STATES = {"NOT_STARTED", "IN_PROGRESS", "ON_HOLD", "VERIFICATION_REQUIRED", "COMPLETED"}


def utcnow():
    return datetime.now(timezone.utc).replace(microsecond=0)

def shortlist_quota(valid_proposal_count):
    """Canonical HOD quota: min(N, max(2, ceil(0.20 × N)))."""
    n=max(0,int(valid_proposal_count))
    return min(n,max(2,math.ceil(0.20*n)))



def iso(dt):
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 30000")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def init_ripple_db():
    conn = connect()
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS departments (
      id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, division TEXT, active INTEGER NOT NULL DEFAULT 1
    );
    CREATE TABLE IF NOT EXISTS jurisdictions (
      id INTEGER PRIMARY KEY AUTOINCREMENT, department_id INTEGER NOT NULL UNIQUE,
      requires_council INTEGER NOT NULL DEFAULT 1, requires_teacher INTEGER NOT NULL DEFAULT 1,
      updated_at TEXT NOT NULL, updated_by TEXT,
      FOREIGN KEY(department_id) REFERENCES departments(id)
    );
    CREATE TABLE IF NOT EXISTS role_assignments (
      id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, role TEXT NOT NULL,
      department_id INTEGER, assigned_by TEXT, valid_from TEXT NOT NULL, valid_to TEXT,
      FOREIGN KEY(department_id) REFERENCES departments(id)
    );
    CREATE INDEX IF NOT EXISTS idx_roles_user ON role_assignments(user_id, role, department_id);
    CREATE TABLE IF NOT EXISTS problems (
      id INTEGER PRIMARY KEY AUTOINCREMENT, problem_code TEXT UNIQUE, submitter_id TEXT NOT NULL,
      department_id INTEGER NOT NULL, title TEXT NOT NULL, description TEXT NOT NULL,
      affected_count INTEGER NOT NULL, affected_groups TEXT NOT NULL, priority TEXT NOT NULL,
      visibility TEXT NOT NULL CHECK(visibility IN ('PUBLIC','PRIVATE')),
      location TEXT, attachments_json TEXT NOT NULL DEFAULT '[]',
      submitted_at TEXT NOT NULL, proposal_deadline TEXT NOT NULL, status TEXT NOT NULL,
      requires_council INTEGER NOT NULL DEFAULT 1, requires_teacher INTEGER NOT NULL DEFAULT 1,
      council_req_met INTEGER NOT NULL DEFAULT 0, teacher_req_met INTEGER NOT NULL DEFAULT 0,
      FOREIGN KEY(department_id) REFERENCES departments(id)
    );
    CREATE INDEX IF NOT EXISTS idx_problems_scope ON problems(department_id,status,proposal_deadline);
    CREATE TABLE IF NOT EXISTS solutions (
      id TEXT PRIMARY KEY, problem_id INTEGER NOT NULL, author_id TEXT NOT NULL,
      author_role TEXT NOT NULL CHECK(author_role IN ('COUNCIL','TEACHER')),
      title TEXT NOT NULL, approach TEXT NOT NULL, estimated_cost TEXT NOT NULL,
      estimated_days INTEGER NOT NULL, resources TEXT NOT NULL, current_version INTEGER NOT NULL DEFAULT 1,
      is_shortlisted INTEGER NOT NULL DEFAULT 0, shortlist_rank INTEGER, shortlist_reason TEXT,
      status TEXT NOT NULL DEFAULT 'SUBMITTED', submitted_at TEXT NOT NULL,
      FOREIGN KEY(problem_id) REFERENCES problems(id)
    );
    CREATE TABLE IF NOT EXISTS solution_versions (
      id INTEGER PRIMARY KEY AUTOINCREMENT, solution_id TEXT NOT NULL, version INTEGER NOT NULL,
      payload_json TEXT NOT NULL, created_by TEXT NOT NULL, created_at TEXT NOT NULL, reviewer_comment TEXT,
      UNIQUE(solution_id,version), FOREIGN KEY(solution_id) REFERENCES solutions(id)
    );
    CREATE TABLE IF NOT EXISTS approval_history (
      id INTEGER PRIMARY KEY AUTOINCREMENT, problem_id INTEGER NOT NULL, solution_id TEXT,
      actor_id TEXT NOT NULL, actor_role TEXT NOT NULL, action TEXT NOT NULL,
      from_state TEXT, to_state TEXT, comments TEXT NOT NULL, created_at TEXT NOT NULL,
      FOREIGN KEY(problem_id) REFERENCES problems(id)
    );
    CREATE TABLE IF NOT EXISTS implementation_tasks (
      id TEXT PRIMARY KEY, problem_id INTEGER NOT NULL UNIQUE, solution_id TEXT NOT NULL,
      owner_user_id TEXT, team_name TEXT, status TEXT NOT NULL DEFAULT 'NOT_STARTED',
      target_date TEXT, blocker_notes TEXT, milestones_json TEXT NOT NULL DEFAULT '[]',
      FOREIGN KEY(problem_id) REFERENCES problems(id), FOREIGN KEY(solution_id) REFERENCES solutions(id)
    );
    CREATE TABLE IF NOT EXISTS evidence (
      id TEXT PRIMARY KEY, task_id TEXT NOT NULL, uploaded_by TEXT NOT NULL,
      file_name TEXT NOT NULL, file_uri TEXT NOT NULL, file_hash_sha256 TEXT NOT NULL,
      description TEXT NOT NULL, uploaded_at TEXT NOT NULL,
      FOREIGN KEY(task_id) REFERENCES implementation_tasks(id)
    );
    CREATE TABLE IF NOT EXISTS verification_records (
      id TEXT PRIMARY KEY, task_id TEXT NOT NULL, verifier_id TEXT NOT NULL,
      outcome TEXT NOT NULL CHECK(outcome IN ('PASS','FAIL')), remarks TEXT NOT NULL, verified_at TEXT NOT NULL,
      FOREIGN KEY(task_id) REFERENCES implementation_tasks(id)
    );
    CREATE TABLE IF NOT EXISTS admin_audit_logs (
      id INTEGER PRIMARY KEY AUTOINCREMENT, admin_id TEXT NOT NULL, action TEXT NOT NULL,
      target_user_id TEXT, authorization_ref TEXT NOT NULL, reason TEXT NOT NULL, created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS notifications (
      id INTEGER PRIMARY KEY AUTOINCREMENT, recipient_id TEXT NOT NULL, problem_id INTEGER,
      event_type TEXT NOT NULL, payload_json TEXT NOT NULL, created_at TEXT NOT NULL, read_at TEXT
    );
    CREATE TABLE IF NOT EXISTS deadline_reminders (
      id INTEGER PRIMARY KEY AUTOINCREMENT, problem_id INTEGER NOT NULL, group_code TEXT NOT NULL,
      sent_at TEXT NOT NULL, UNIQUE(problem_id,group_code),
      FOREIGN KEY(problem_id) REFERENCES problems(id)
    );
    CREATE TRIGGER IF NOT EXISTS approval_history_no_update
      BEFORE UPDATE ON approval_history BEGIN SELECT RAISE(ABORT,'approval_history is append-only'); END;
    CREATE TRIGGER IF NOT EXISTS approval_history_no_delete
      BEFORE DELETE ON approval_history BEGIN SELECT RAISE(ABORT,'approval_history is append-only'); END;
    CREATE TRIGGER IF NOT EXISTS admin_audit_no_update
      BEFORE UPDATE ON admin_audit_logs BEGIN SELECT RAISE(ABORT,'admin_audit_logs is append-only'); END;
    CREATE TRIGGER IF NOT EXISTS admin_audit_no_delete
      BEFORE DELETE ON admin_audit_logs BEGIN SELECT RAISE(ABORT,'admin_audit_logs is append-only'); END;
    """)
    # Safe starter department; institutions can replace/add departments through their admin workflow.
    conn.execute("INSERT OR IGNORE INTO departments(name,division) VALUES('General','Institution-wide')")
    conn.execute("INSERT OR IGNORE INTO jurisdictions(department_id,requires_council,requires_teacher,updated_at) SELECT id,1,1,? FROM departments", (iso(utcnow()),))
    conn.commit()
    conn.close()



def seed_demo_cases(department_id):
    """Idempotently create realistic, clearly-labelled demo cases for hosted demos."""
    now = utcnow()
    cases = [
      ("RPL-DEMO-001", "Water refill points frequently run empty",
       "Students report that drinking-water refill points are sometimes unavailable during breaks. The demo case explores a refill rota, visible outage reporting and maintenance ownership. This is a sample scenario, not a report from this institution.",
       120, ["Students", "Teaching staff"], "HIGH", "PROPOSAL_WINDOW_OPEN", 7),
      ("RPL-DEMO-002", "Restroom cleanliness and maintenance reporting",
       "A sample concern about restroom cleaning schedules, broken fixtures, privacy and a clear way to report maintenance needs without exposing student identities.",
       85, ["Students"], "HIGH", "PROPOSAL_WINDOW_OPEN", 7),
      ("RPL-DEMO-003", "Limited access to reliable digital learning resources",
       "A sample case about students who cannot consistently access devices, electricity or internet for digital learning. Explore shared access, offline materials and equitable scheduling.",
       60, ["Students"], "MEDIUM", "HOD_SHORTLISTING", -1),
      ("RPL-DEMO-004", "Safer, more trusted bullying-reporting process",
       "A sample safeguarding concern: students need a confidential, accessible way to report bullying and receive timely support, with clear escalation and anti-retaliation safeguards.",
       30, ["Students"], "CRITICAL", "HIGHER_AUTHORITY_REVIEW", -1),
      ("RPL-DEMO-005", "Improve access for students with disabilities",
       "A sample accessibility case covering step-free routes, accessible toilets, classroom access and a structured way to request reasonable adjustments.",
       18, ["Students", "Visitors"], "HIGH", "IMPLEMENTATION_ASSIGNED", -1)
    ]
    solution_sets = {
      "RPL-DEMO-001": [
       ("DEMO-SOL-001A","Scheduled refill and daily water-point checks","Assign a rotating facilities check before each break, record outages on a simple log and display the responsible maintenance contact.","Low-cost pilot","7","Facilities staff; checklist; refill log","SUBMITTED",0,None),
       ("DEMO-SOL-001B","Water-point issue reporting and maintenance SLA","Add a QR and paper reporting option, route faults to facilities and publish a target response window.","Low-cost pilot","14","QR form; printed form; facilities owner","SUBMITTED",0,None)],
      "RPL-DEMO-002": [
       ("DEMO-SOL-002A","Daily inspection checklist and repair register","Use a signed cleaning checklist and a separate maintenance register for broken locks, taps and fixtures.","Low-cost pilot","10","Cleaning team; maintenance register","SUBMITTED",0,None)],
      "RPL-DEMO-003": [
       ("DEMO-SOL-003A","Shared device and offline resource library","Create supervised device slots and downloadable lesson packs for use when connectivity is unavailable.","Moderate; assess locally","21","Existing devices; teacher-curated offline materials","SUBMITTED",1,"Balances access and low-connectivity needs"),
       ("DEMO-SOL-003B","Scheduled digital access sessions","Offer timetable-based access to a computer room with a staff coordinator and equitable booking rules.","Low-cost if lab exists","14","Computer room; timetable; coordinator","SUBMITTED",1,"Can be piloted with existing infrastructure"),
       ("DEMO-SOL-003C","Connectivity and power audit","Map dead zones and power gaps before proposing any new equipment purchase.","Low-cost audit","7","Facilities team; simple survey","SUBMITTED",0,None)],
      "RPL-DEMO-004": [
       ("DEMO-SOL-004A","Confidential reporting and safeguarding response pathway","Provide private reporting routes, named safeguarding contacts, documented response times and age-appropriate support. Do not use public student-facing case details.","Requires safeguarding review","30","Designated safeguarding lead; counsellor; approved reporting channel","SUBMITTED",1,"Prioritises confidentiality and a documented support pathway"),
       ("DEMO-SOL-004B","Staff training and student awareness programme","Train relevant staff on receiving disclosures and explain trusted support routes to students.","Training and materials","21","Qualified safeguarding trainer; approved materials","SUBMITTED",1,"Builds staff readiness alongside reporting access")],
      "RPL-DEMO-005": [
       ("DEMO-SOL-005A","Accessibility walk-through and priority fixes","Conduct an accessibility audit with affected students and facilities staff, then prioritise feasible route, signage and access improvements.","Audit first; costs to be scoped","28","Accessibility advisor; facilities team; student consultation","APPROVED",1,"Start with an evidence-based audit and prioritised action plan")]
    }
    conn = connect()
    for code,title,description,count,groups,priority,status,days in cases:
        submitted = now - timedelta(days=2 if status != "PROPOSAL_WINDOW_OPEN" else 0)
        deadline = now + timedelta(days=days) if days > 0 else now - timedelta(days=1)
        conn.execute("""INSERT OR IGNORE INTO problems
          (problem_code,submitter_id,department_id,title,description,affected_count,affected_groups,priority,visibility,location,attachments_json,submitted_at,proposal_deadline,status,requires_council,requires_teacher)
          VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,1)""",
          (code,"DEMO_STUDENT",department_id,"[DEMO] "+title,description,count,json.dumps(groups),priority,"PUBLIC","Demo campus", "[]",iso(submitted),iso(deadline),status))
        problem = conn.execute("SELECT id FROM problems WHERE problem_code=?",(code,)).fetchone()
        if not problem:
            continue
        for sid,stitle,approach,cost,days_est,resources,sol_status,shortlisted,reason in solution_sets.get(code,[]):
            conn.execute("""INSERT OR IGNORE INTO solutions
              (id,problem_id,author_id,author_role,title,approach,estimated_cost,estimated_days,resources,is_shortlisted,shortlist_rank,shortlist_reason,status,submitted_at)
              VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
              (sid,problem["id"],"DEMO_"+("COUNCIL" if sid.endswith("A") else "TEACHER"),"COUNCIL" if sid.endswith("A") else "TEACHER",
               stitle,approach,cost,int(days_est),resources,shortlisted,1 if shortlisted else None,reason,sol_status,iso(submitted)))
            conn.execute("""INSERT OR IGNORE INTO solution_versions(solution_id,version,payload_json,created_by,created_at)
              VALUES(?,1,?,?,?)""",(sid,json.dumps({"title":stitle,"approach":approach,"estimated_cost":cost,"estimated_days":int(days_est),"resources":resources}),"DEMO_FIXTURE",iso(submitted)))
        if code == "RPL-DEMO-005":
            conn.execute("""INSERT OR IGNORE INTO implementation_tasks
              (id,problem_id,solution_id,team_name,status,target_date,milestones_json)
              VALUES(?,?,?,?,?,?,?)""",("DEMO-TASK-005",problem["id"],"DEMO-SOL-005A","Demo Facilities Team","IN_PROGRESS",iso(now+timedelta(days=27)),json.dumps(["Accessibility walk-through","Prioritise improvements","Report progress"])))
    conn.commit()
    conn.close()


def actor():
    return session.get("user") or {}


def actor_id():
    u = actor()
    return str(u.get("id") or u.get("email") or "")


def get_roles(conn, user):
    uid = actor_id()
    rows = conn.execute(
        "SELECT role,department_id FROM role_assignments WHERE user_id=? AND valid_from<=? AND (valid_to IS NULL OR valid_to>?)",
        (uid, iso(utcnow()), iso(utcnow()))
    ).fetchall()
    roles = {(r["role"], r["department_id"]) for r in rows}
    legacy = {"Student":"STUDENT","Admin":"SYS_ADMIN"}
    if user.get("role") in legacy:
        roles.add((legacy[user["role"]], None))
    return roles


def has_role(conn, role, department_id=None):
    roles = get_roles(conn, actor())
    # BR-16: a SYS_ADMIN account is technically isolated from every institutional
    # governance/implementation role, even if a conflicting assignment exists.
    if role != "SYS_ADMIN" and any(r == "SYS_ADMIN" for r,d in roles):
        return False
    return any(r == role and ((department_id is None and d is None) or (department_id is not None and (d is None or d == department_id))) for r,d in roles)


def require_login(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not actor_id():
            return jsonify(error="Authentication required"), 401
        return fn(*args, **kwargs)
    return wrapped


def audit(conn, problem_id, action, comments, solution_id=None, from_state=None, to_state=None):
    u = actor()
    roles = sorted({r for r,_ in get_roles(conn,u)})
    conn.execute("""INSERT INTO approval_history
      (problem_id,solution_id,actor_id,actor_role,action,from_state,to_state,comments,created_at)
      VALUES(?,?,?,?,?,?,?,?,?)""",
      (problem_id,solution_id,actor_id(),",".join(roles) or str(u.get("role","UNKNOWN")),
       action,from_state,to_state,comments,iso(utcnow())))


def problem_visible(conn, p):
    # Visibility of the case is controlled by role/scope in list_problems. PRIVATE
    # means reporter identity is redacted, not that the case disappears from its
    # authorized department workflow. OD-01 break-glass unmasking remains disabled.
    return True


def serialize_problem(conn, p):
    d = dict(p)
    d["affected_groups"] = json.loads(d["affected_groups"])
    d["attachments"] = json.loads(d.pop("attachments_json"))
    d["private"] = d["visibility"] == "PRIVATE"
    if d["private"] and d["submitter_id"] != actor_id():
        d.pop("submitter_id", None)
    else:
        d["submitter_id"] = d.get("submitter_id")
    d["council_status"] = "NOT_APPLICABLE" if not d["requires_council"] else ("MET" if d["council_req_met"] else "REQUIRED")
    d["teacher_status"] = "NOT_APPLICABLE" if not d["requires_teacher"] else ("MET" if d["teacher_req_met"] else "REQUIRED")
    return d


def problem_row(conn, pid):
    return conn.execute("SELECT * FROM problems WHERE id=? OR problem_code=?", (pid,pid)).fetchone()


def notify(conn, recipient, problem_id, event, payload):
    conn.execute("INSERT INTO notifications(recipient_id,problem_id,event_type,payload_json,created_at) VALUES(?,?,?,?,?)",
                 (str(recipient),problem_id,event,json.dumps(payload),iso(utcnow())))


def error(message, code=400):
    return jsonify(error=message), code

def close_expired_windows():
    """Idempotent deadline closer and 48-hour jurisdiction reminder worker."""
    conn = connect()
    now_dt=utcnow()
    now = iso(now_dt)
    upcoming=conn.execute("SELECT * FROM problems WHERE status='PROPOSAL_WINDOW_OPEN' AND proposal_deadline<=?",(iso(now_dt+timedelta(hours=48)),)).fetchall()
    for p in upcoming:
        for group,required,met in (("COUNCIL",p["requires_council"],p["council_req_met"]),("TEACHER",p["requires_teacher"],p["teacher_req_met"])):
            if not required or met:
                continue
            for hours in (48,24):
                if datetime.fromisoformat(p["proposal_deadline"].replace("Z","+00:00")) > now_dt+timedelta(hours=hours):
                    continue
                group_code=group+"_"+str(hours)+"H"
                inserted=conn.execute("INSERT OR IGNORE INTO deadline_reminders(problem_id,group_code,sent_at) VALUES(?,?,?)",(p["id"],group_code,now))
                if inserted.rowcount:
                    members=conn.execute("SELECT user_id FROM role_assignments WHERE role=? AND department_id=? AND valid_from<=? AND (valid_to IS NULL OR valid_to>?)",(group,p["department_id"],now,now)).fetchall()
                    event="CONTRIBUTION_REMINDER_"+str(hours)+"H"
                    for member in members:
                        notify(conn,member["user_id"],p["id"],event,{"problem_code":p["problem_code"],"group":group,"deadline":p["proposal_deadline"]})
                    hods=conn.execute("SELECT user_id FROM role_assignments WHERE role='HOD' AND department_id=? AND valid_from<=? AND (valid_to IS NULL OR valid_to>?)",(p["department_id"],now,now)).fetchall()
                    for hod in hods:
                        notify(conn,hod["user_id"],p["id"],"MISSING_CONTRIBUTION_ALERT",{"problem_code":p["problem_code"],"group":group,"deadline":p["proposal_deadline"]})
    rows = conn.execute("SELECT * FROM problems WHERE status='PROPOSAL_WINDOW_OPEN' AND proposal_deadline<=?", (now,)).fetchall()
    for p in rows:
        count = conn.execute("SELECT COUNT(*) n FROM solutions WHERE problem_id=?", (p["id"],)).fetchone()["n"]
        target = "HOD_SHORTLISTING" if count else "HOD_NO_PROPOSAL_REVIEW"
        note = f"Server deadline closer closed the 168-hour window; {count} valid proposals."
        changed=conn.execute("UPDATE problems SET status=? WHERE id=? AND status='PROPOSAL_WINDOW_OPEN'", (target,p["id"]))
        if changed.rowcount == 1:
            conn.execute("""INSERT INTO approval_history
              (problem_id,actor_id,actor_role,action,from_state,to_state,comments,created_at)
              VALUES(?,?,?,?,?,?,?,?)""",
              (p["id"],"SYSTEM_DEADLINE_CLOSER","SYSTEM","PROPOSAL_WINDOW_AUTO_CLOSED",
               "PROPOSAL_WINDOW_OPEN",target,note,now))
            recipients = conn.execute("SELECT user_id FROM role_assignments WHERE role='HOD' AND department_id=?",(p["department_id"],)).fetchall()
            for recipient in recipients:
                notify(conn,recipient["user_id"],p["id"],"PROPOSAL_WINDOW_CLOSED",
                       {"problem_code":p["problem_code"],"valid_proposals":count,"status":target})
    conn.commit()
    conn.close()


@ripple.before_app_request
def ripple_deadline_worker():
    close_expired_windows()



@ripple.get("/ripple")
@require_login
def ripple_home():
    return render_template("ripple_v2.html", user=actor())


@ripple.get("/api/ripple/me")
@require_login
def ripple_me():
    conn=connect()
    roles=sorted({r for r,_ in get_roles(conn,actor())})
    scopes=[{"role":r,"department_id":d} for r,d in get_roles(conn,actor())]
    conn.close()
    demo_mode = os.environ.get("ALLOW_DEMO_AUTH", "false").strip().lower() == "true" or not os.environ.get("PORT")
    return jsonify(user=actor(),roles=roles,scopes=scopes,can_simulate_time=demo_mode)


@ripple.get("/api/ripple/departments")
@require_login
def ripple_departments():
    conn=connect()
    rows=conn.execute("SELECT d.id,d.name,d.division,j.requires_council,j.requires_teacher FROM departments d LEFT JOIN jurisdictions j ON j.department_id=d.id WHERE d.active=1 ORDER BY d.name").fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


@ripple.post("/api/ripple/admin/departments")
@require_login
def create_department():
    conn=connect()
    if not has_role(conn,"SYS_ADMIN"):
        conn.close(); return error("System Administrator role required",403)
    data=request.get_json(silent=True) or {}
    name=(data.get("name") or "").strip()
    ref=(data.get("authorization_ref") or "").strip()
    reason=(data.get("reason") or "").strip()
    if not name or not ref or not reason:
        conn.close(); return error("Department name, institutional authorization reference, and audit reason are mandatory")
    try:
        cur=conn.execute("INSERT INTO departments(name,division) VALUES(?,?)",(name,(data.get("division") or "").strip()))
        conn.execute("INSERT INTO jurisdictions(department_id,requires_council,requires_teacher,updated_at,updated_by) VALUES(?,1,1,?,?)",(cur.lastrowid,iso(utcnow()),actor_id()))
        conn.execute("INSERT INTO admin_audit_logs(admin_id,action,authorization_ref,reason,created_at) VALUES(?,?,?,?,?)",
                     (actor_id(),"CREATE_DEPARTMENT",ref,reason,iso(utcnow())))
        conn.commit(); result={"id":cur.lastrowid,"name":name}
    except sqlite3.IntegrityError:
        conn.close(); return error("Department already exists",409)
    conn.close(); return jsonify(result),201


@ripple.post("/api/ripple/admin/campus-voice/profile")
@require_login
def campus_voice_schema_profile():
    conn=connect()
    if not has_role(conn,"SYS_ADMIN"):
        conn.close(); return error("System Administrator role required",403)
    data=request.get_json(silent=True) or {}
    ref=str(data.get("authorization_ref") or "").strip()
    reason=str(data.get("reason") or "").strip()
    if not ref or not reason:
        conn.close(); return error("Institutional authorization reference and audit reason are mandatory")
    legacy_path=os.environ.get("CAMPUS_VOICE_DB_PATH",os.path.join(os.path.dirname(__file__),"campus_voice.db"))
    if not os.path.isfile(legacy_path):
        conn.execute("INSERT INTO admin_audit_logs(admin_id,action,authorization_ref,reason,created_at) VALUES(?,?,?,?,?)",(actor_id(),"CAMPUS_VOICE_PROFILE_NOT_FOUND",ref,reason,iso(utcnow())))
        conn.commit(); conn.close()
        return jsonify(found=False,path_configured=bool(os.environ.get("CAMPUS_VOICE_DB_PATH")),tables=[],message="Campus Voice database file was not found at the configured path."),200
    try:
        legacy=sqlite3.connect("file:"+legacy_path+"?mode=ro",uri=True)
        legacy.row_factory=sqlite3.Row
        tables=legacy.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()
        report=[]
        for item in tables:
            table=item["name"].replace('"','""')
            columns=legacy.execute('PRAGMA table_info("'+table+'")').fetchall()
            report.append({"table":item["name"],"columns":[{"name":col["name"],"type":col["type"],"not_null":bool(col["notnull"]),"primary_key":bool(col["pk"])} for col in columns]})
        legacy.close()
    except sqlite3.Error as exc:
        conn.close(); return error("Read-only schema profiling failed: "+str(exc),500)
    conn.execute("INSERT INTO admin_audit_logs(admin_id,action,authorization_ref,reason,created_at) VALUES(?,?,?,?,?)",(actor_id(),"CAMPUS_VOICE_SCHEMA_PROFILED",ref,reason,iso(utcnow())))
    conn.commit(); conn.close()
    return jsonify(found=True,tables=report,table_count=len(report),message="Read-only schema profile completed. No records were migrated or modified; migration mode remains subject to OD-06."),200


@ripple.post("/api/ripple/admin/jurisdictions")
@require_login
def configure_jurisdiction():
    conn=connect()
    if not has_role(conn,"SYS_ADMIN"):
        conn.close(); return error("System Administrator role required",403)
    data=request.get_json(silent=True) or {}
    try: dept=int(data.get("department_id"))
    except (TypeError,ValueError): conn.close(); return error("Valid department_id is required")
    ref=str(data.get("authorization_ref") or "").strip()
    reason=str(data.get("reason") or "").strip()
    if not ref or not reason:
        conn.close(); return error("Institutional authorization reference and audit reason are mandatory")
    if not conn.execute("SELECT 1 FROM departments WHERE id=? AND active=1",(dept,)).fetchone():
        conn.close(); return error("Department not found",404)
    council=int(bool(data.get("requires_council")))
    teacher=int(bool(data.get("requires_teacher")))
    conn.execute("INSERT INTO jurisdictions(department_id,requires_council,requires_teacher,updated_at,updated_by) VALUES(?,?,?,?,?) ON CONFLICT(department_id) DO UPDATE SET requires_council=excluded.requires_council,requires_teacher=excluded.requires_teacher,updated_at=excluded.updated_at,updated_by=excluded.updated_by",(dept,council,teacher,iso(utcnow()),actor_id()))
    conn.execute("INSERT INTO admin_audit_logs(admin_id,action,target_user_id,authorization_ref,reason,created_at) VALUES(?,?,?,?,?,?)",(actor_id(),"CONFIGURE_JURISDICTION",str(dept),ref,reason,iso(utcnow())))
    conn.commit(); conn.close()
    return jsonify(success=True,department_id=dept,requires_council=bool(council),requires_teacher=bool(teacher))


@ripple.post("/api/ripple/admin/role-assignments")
@require_login
def assign_role():
    conn=connect()
    if not has_role(conn,"SYS_ADMIN"):
        conn.close(); return error("System Administrator role required",403)
    data=request.get_json(silent=True) or {}
    uid=str(data.get("user_id") or "").strip()
    role=str(data.get("role") or "").upper().strip()
    ref=str(data.get("authorization_ref") or "").strip()
    reason=str(data.get("reason") or "").strip()
    dept=data.get("department_id")
    if not uid or role not in ROLES or role=="SYS_ADMIN" and not ref or not ref or not reason:
        conn.close(); return error("Valid user_id, role, authorization reference, and audit reason are required")
    if dept is not None and not conn.execute("SELECT 1 FROM departments WHERE id=? AND active=1",(dept,)).fetchone():
        conn.close(); return error("Department not found",404)
    conn.execute("INSERT INTO role_assignments(user_id,role,department_id,assigned_by,valid_from) VALUES(?,?,?,?,?)",
                 (uid,role,dept,actor_id(),iso(utcnow())))
    conn.execute("INSERT INTO admin_audit_logs(admin_id,action,target_user_id,authorization_ref,reason,created_at) VALUES(?,?,?,?,?,?)",
                 (actor_id(),"ASSIGN_ROLE",uid,ref,reason,iso(utcnow())))
    conn.commit(); conn.close()
    return jsonify(success=True),201


@ripple.post("/api/ripple/problems")
@require_login
def submit_problem():
    conn=connect()
    if not has_role(conn,"STUDENT"):
        conn.close(); return error("Only authenticated students may submit problems",403)
    data=request.get_json(silent=True) or {}
    required=["title","description","department_id","affected_count","affected_groups","priority","visibility"]
    missing=[k for k in required if data.get(k) in (None,"",[])]
    if missing:
        conn.close(); return error("Missing required fields: "+", ".join(missing))
    title=str(data["title"]).strip()
    desc=str(data["description"]).strip()
    visibility=str(data["visibility"]).upper()
    priority=str(data["priority"]).upper()
    if not title or not desc or visibility not in {"PUBLIC","PRIVATE"} or priority not in {"LOW","MEDIUM","HIGH","CRITICAL"}:
        conn.close(); return error("Invalid title, description, visibility, or priority")
    try: affected=int(data["affected_count"])
    except (TypeError,ValueError): conn.close(); return error("affected_count must be an integer")
    if affected<1: conn.close(); return error("affected_count must be at least 1")
    dept=conn.execute("SELECT * FROM departments WHERE id=? AND active=1",(data["department_id"],)).fetchone()
    if not dept: conn.close(); return error("Department not found",404)
    now=utcnow(); deadline=now+timedelta(hours=168)
    jurisdiction=conn.execute("SELECT requires_council,requires_teacher FROM jurisdictions WHERE department_id=?",(dept["id"],)).fetchone()
    req_c=bool(jurisdiction["requires_council"]) if jurisdiction else True
    req_t=bool(jurisdiction["requires_teacher"]) if jurisdiction else True
    cur=conn.execute("""INSERT INTO problems(submitter_id,department_id,title,description,affected_count,affected_groups,priority,visibility,location,attachments_json,submitted_at,proposal_deadline,status,requires_council,requires_teacher)
      VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
      (actor_id(),dept["id"],title,desc,affected,json.dumps(data["affected_groups"]),priority,visibility,
       (data.get("location") or "").strip(),json.dumps(data.get("attachments") or []),iso(now),iso(deadline),"PROPOSAL_WINDOW_OPEN",int(req_c),int(req_t)))
    pid=cur.lastrowid; code=f"RPL-{now.year}-{pid:06d}"
    conn.execute("UPDATE problems SET problem_code=? WHERE id=?",(code,pid))
    audit(conn,pid,"PROBLEM_REGISTERED","Problem submitted by authenticated student",from_state=None,to_state="PROPOSAL_WINDOW_OPEN")
    payload={"problem_code":code,"title":title,"department_id":dept["id"],"proposal_deadline":iso(deadline),"visibility":visibility}
    recipients=conn.execute("SELECT user_id,role FROM role_assignments WHERE department_id=? AND role IN ('HOD','COUNCIL','TEACHER') AND valid_from<=? AND (valid_to IS NULL OR valid_to>?)",(dept["id"],iso(now),iso(now))).fetchall()
    for recipient in recipients:
        notify(conn,recipient["user_id"],pid,"PROBLEM_REGISTERED",payload)
    conn.commit()
    row=conn.execute("SELECT * FROM problems WHERE id=?",(pid,)).fetchone()
    result=serialize_problem(conn,row); conn.close()
    return jsonify(problem=result,message="Problem registered. The proposal window closes exactly 168 hours after server submission."),201


@ripple.get("/api/ripple/problems")
@require_login
def list_problems():
    conn=connect()
    roles=get_roles(conn,actor())
    if any(r=="SYS_ADMIN" for r,d in roles):
        conn.close(); return jsonify([])
    dept_ids={d for r,d in roles if d is not None}
    is_student=any(r=="STUDENT" for r,d in roles)
    is_global=any(r in {"PRINCIPAL","ED"} and d is None for r,d in roles)
    is_governance=any(r in {"COUNCIL","TEACHER","HOD","HIGHER_AUTH","IMPL_TEAM","VERIFIER"} for r,d in roles)
    rows=conn.execute("SELECT * FROM problems ORDER BY submitted_at DESC").fetchall()
    result=[]
    for p in rows:
        own=p["submitter_id"]==actor_id()
        if any(r=="ED" and d is None for r,d in roles):
            if p["status"]!="ED_ESCALATED_REVIEW": continue
        if is_global:
            pass
        elif is_student and not is_governance:
            if not own and p["visibility"]!="PUBLIC": continue
        elif is_governance:
            # Council members and teachers can see the institution-wide proposal
            # board; department jurisdiction controls required contribution flags,
            # not permission to contribute or review other departments' problems.
            pass
        elif not own:
            continue
        result.append(serialize_problem(conn,p))
    conn.close(); return jsonify(result)


@ripple.post("/api/ripple/problems/<pid>/solutions")
@require_login
def propose_solution(pid):
    conn=connect(); p=problem_row(conn,pid)
    if not p: conn.close(); return error("Problem not found",404)
    uroles=get_roles(conn,actor())
    role=next((r for r in ("COUNCIL","TEACHER") if any(x==r for x,d in uroles)),None)
    if not role: conn.close(); return error("Only authenticated Council Members or Teachers may propose solutions",403)
    is_responsible_group=any(x==role and (d is None or d==p["department_id"]) for x,d in uroles)
    if utcnow()>=datetime.fromisoformat(p["proposal_deadline"].replace("Z","+00:00")):
        conn.close(); return error("Proposal deadline has passed; submissions at or after the deadline are rejected",422)
    if p["status"]!="PROPOSAL_WINDOW_OPEN": conn.close(); return error("Proposal window is not open",409)
    data=request.get_json(silent=True) or {}
    fields=["title","approach","estimated_cost","estimated_days","resources"]
    if any(data.get(k) in (None,"") for k in fields): conn.close(); return error("Title, approach, cost, timeline, and resources are required")
    try: days=int(data["estimated_days"])
    except (TypeError,ValueError): conn.close(); return error("estimated_days must be an integer")
    if days<1: conn.close(); return error("estimated_days must be positive")
    sid="SOL-"+uuid.uuid4().hex[:12].upper(); now=iso(utcnow())
    conn.execute("""INSERT INTO solutions(id,problem_id,author_id,author_role,title,approach,estimated_cost,estimated_days,resources,submitted_at)
      VALUES(?,?,?,?,?,?,?,?,?,?)""",(sid,p["id"],actor_id(),role,str(data["title"]).strip(),str(data["approach"]).strip(),str(data["estimated_cost"]).strip(),days,str(data["resources"]).strip(),now))
    payload={k:data[k] for k in fields}
    conn.execute("INSERT INTO solution_versions(solution_id,version,payload_json,created_by,created_at) VALUES(?,?,?,?,?)",(sid,1,json.dumps(payload),actor_id(),now))
    # A cross-jurisdiction proposal is valid, but it satisfies the required
    # contribution indicator only when authored by the department's assigned group.
    if is_responsible_group and role=="COUNCIL" and p["requires_council"]:
        conn.execute("UPDATE problems SET council_req_met=1 WHERE id=?",(p["id"],))
    if is_responsible_group and role=="TEACHER" and p["requires_teacher"]:
        conn.execute("UPDATE problems SET teacher_req_met=1 WHERE id=?",(p["id"],))
    audit(conn,p["id"],"SOLUTION_SUBMITTED","Structured proposal submitted",sid,p["status"],p["status"])
    recipients=conn.execute("SELECT user_id FROM role_assignments WHERE role='HOD' AND department_id=?",(p["department_id"],)).fetchall()
    for recipient in recipients:
        notify(conn,recipient["user_id"],p["id"],"NEW_PROPOSAL",{"problem_code":p["problem_code"],"solution_id":sid,"author_role":role})
    conn.commit(); conn.close(); return jsonify(success=True,solution_id=sid),201


@ripple.post("/api/ripple/problems/<pid>/simulate-seven-day-skip")
@require_login
def simulate_seven_day_skip(pid):
    """Demo-only atomic simulation: expire and close a proposal window in one transaction."""
    demo_mode = os.environ.get("ALLOW_DEMO_AUTH", "false").strip().lower() == "true" or not os.environ.get("PORT")
    if not demo_mode:
        return error("Time simulation is disabled outside development/demo mode",403)
    conn=connect(); p=problem_row(conn,pid)
    if not p:
        conn.close(); return error("Problem not found",404)
    if not has_role(conn,"HOD",p["department_id"]):
        conn.close(); return error("Department HOD role required",403)
    if p["status"]!="PROPOSAL_WINDOW_OPEN":
        conn.close(); return error("Only an open proposal window can be time-skipped",409)
    now=utcnow()
    simulated_deadline=iso(now-timedelta(seconds=1))
    count=conn.execute("SELECT COUNT(*) n FROM solutions WHERE problem_id=?",(p["id"],)).fetchone()["n"]
    target="HOD_SHORTLISTING" if count else "HOD_NO_PROPOSAL_REVIEW"
    conn.execute("UPDATE problems SET proposal_deadline=?,status=? WHERE id=? AND status='PROPOSAL_WINDOW_OPEN'",
                 (simulated_deadline,target,p["id"]))
    audit(conn,p["id"],"DEMO_TIME_SKIP",f"Development simulation: advanced the 168-hour proposal deadline by seven days; {count} proposals found; case moved to {target}",from_state="PROPOSAL_WINDOW_OPEN",to_state=target)
    conn.commit(); conn.close()
    return jsonify(success=True,simulated_days=7,proposal_deadline=simulated_deadline,
                   valid_proposals=count,status=target,
                   message="Seven-day demo simulation complete. HOD review is now open.")


@ripple.post("/api/ripple/problems/<pid>/close-window")
@require_login
def close_window(pid):
    conn=connect(); p=problem_row(conn,pid)
    if not p: conn.close(); return error("Problem not found",404)
    if not has_role(conn,"HOD",p["department_id"]): conn.close(); return error("Department HOD role required",403)
    if utcnow()<datetime.fromisoformat(p["proposal_deadline"].replace("Z","+00:00")):
        conn.close(); return error("The 168-hour proposal window has not closed",409)
    if p["status"]!="PROPOSAL_WINDOW_OPEN": conn.close(); return error("Problem is not awaiting closure",409)
    count=conn.execute("SELECT COUNT(*) n FROM solutions WHERE problem_id=?",(p["id"],)).fetchone()["n"]
    if count==0:
        conn.execute("UPDATE problems SET status='HOD_NO_PROPOSAL_REVIEW' WHERE id=?",(p["id"],))
        audit(conn,p["id"],"ZERO_PROPOSAL_REVIEW_REQUIRED","No valid proposals received; documented HOD action and Higher Authority review required",from_state=p["status"],to_state="HOD_NO_PROPOSAL_REVIEW")
        conn.commit(); conn.close(); return jsonify(success=True,valid_proposals=0,shortlist_quota=0,status="HOD_NO_PROPOSAL_REVIEW")
    k=shortlist_quota(count)
    conn.execute("UPDATE problems SET status='HOD_SHORTLISTING' WHERE id=?",(p["id"],))
    audit(conn,p["id"],"PROPOSAL_WINDOW_CLOSED",f"{count} valid proposals; required shortlist count {k}",from_state=p["status"],to_state="HOD_SHORTLISTING")
    conn.commit(); conn.close(); return jsonify(success=True,valid_proposals=count,shortlist_quota=k,status="HOD_SHORTLISTING")


@ripple.post("/api/ripple/problems/<pid>/zero-proposal-review")
@require_login
def zero_proposal_review(pid):
    conn=connect(); p=problem_row(conn,pid)
    if not p: conn.close(); return error("Problem not found",404)
    if not has_role(conn,"HOD",p["department_id"]): conn.close(); return error("Department HOD role required",403)
    if p["status"]!="HOD_NO_PROPOSAL_REVIEW": conn.close(); return error("Problem is not in zero-proposal review",409)
    data=request.get_json(silent=True) or {}
    action=str(data.get("action") or "").upper()
    comments=str(data.get("comments") or "").strip()
    if action not in {"FORMAL_ZERO_PROPOSAL_RECOMMENDATION","REQUEST_EXTENSION"} or not comments:
        conn.close(); return error("Documented HOD recommendation or approved extension request and rationale are required")
    if action=="REQUEST_EXTENSION":
        # OD-05 is unresolved: extensions are intentionally not granted by software.
        conn.close(); return error("One-time extension policy is awaiting institutional approval (OD-05); no extension was granted",409)
    conn.execute("UPDATE problems SET status='HIGHER_AUTHORITY_REVIEW' WHERE id=?",(p["id"],))
    audit(conn,p["id"],action,comments,from_state=p["status"],to_state="HIGHER_AUTHORITY_REVIEW")
    conn.commit(); conn.close(); return jsonify(success=True,status="HIGHER_AUTHORITY_REVIEW")


@ripple.post("/api/ripple/problems/<pid>/shortlist")
@require_login
def shortlist(pid):
    conn=connect(); p=problem_row(conn,pid)
    if not p: conn.close(); return error("Problem not found",404)
    if not has_role(conn,"HOD",p["department_id"]): conn.close(); return error("Department HOD role required",403)
    if p["status"]!="HOD_SHORTLISTING": conn.close(); return error("Problem is not in HOD shortlisting",409)
    data=request.get_json(silent=True) or {}; selected=data.get("selected") or []; overall=(data.get("comments") or "").strip()
    rows=conn.execute("SELECT id FROM solutions WHERE problem_id=? ORDER BY submitted_at",(p["id"],)).fetchall()
    n=len(rows); k=shortlist_quota(n)
    if not overall:
        conn.close(); return error("Overall HOD review commentary is mandatory")
    if len(selected)!=k or len(set(x.get("solution_id") for x in selected))!=k:
        conn.close(); return error(f"Exactly {k} unique proposals must be selected")
    valid={r["id"] for r in conn.execute("SELECT id FROM solutions WHERE problem_id=?",(p["id"],))}
    if any(x.get("solution_id") not in valid or not str(x.get("reason") or "").strip() for x in selected):
        conn.close(); return error("Every selected proposal must belong to this problem and include a written reason")
    conn.execute("UPDATE solutions SET is_shortlisted=0,shortlist_rank=NULL,shortlist_reason=NULL WHERE problem_id=?",(p["id"],))
    for rank,item in enumerate(selected,1):
        conn.execute("UPDATE solutions SET is_shortlisted=1,shortlist_rank=?,shortlist_reason=? WHERE id=? AND problem_id=?",
                     (rank,item["reason"].strip(),item["solution_id"],p["id"]))
    conn.execute("UPDATE problems SET status='HIGHER_AUTHORITY_REVIEW' WHERE id=?",(p["id"],))
    audit(conn,p["id"],"HOD_SHORTLIST_FORWARDED",overall or "HOD shortlist forwarded with per-proposal rationale",from_state=p["status"],to_state="HIGHER_AUTHORITY_REVIEW")
    conn.commit(); conn.close(); return jsonify(success=True,shortlist_count=k),200


def authority_action(pid, allowed_role, actions, next_states):
    conn=connect(); p=problem_row(conn,pid)
    if not p: conn.close(); return error("Problem not found",404)
    if not has_role(conn,allowed_role,p["department_id"] if allowed_role in {"HOD","HIGHER_AUTH"} else None):
        conn.close(); return error(f"{allowed_role} role required",403)
    data=request.get_json(silent=True) or {}; action=str(data.get("action") or "").upper()
    comments=str(data.get("comments") or "").strip(); solution_id=data.get("solution_id")
    if action not in actions or not comments:
        conn.close(); return error("A permitted action and mandatory written rationale are required")
    if action in {"APPROVE","RETURN","REQUEST_INFO"} and allowed_role in {"HIGHER_AUTH","PRINCIPAL","ED"}:
        if action=="APPROVE" and allowed_role in {"PRINCIPAL","ED"} or action in {"RETURN","REQUEST_INFO"}:
            if not solution_id or not conn.execute("SELECT 1 FROM solutions WHERE id=? AND problem_id=?",(solution_id,p["id"])).fetchone():
                conn.close(); return error("Select the proposal this action concerns")
    if allowed_role=="HIGHER_AUTH" and p["status"]!="HIGHER_AUTHORITY_REVIEW":
        conn.close(); return error("Case is not in Higher Authority review",409)
    if allowed_role=="PRINCIPAL" and p["status"]!="PRINCIPAL_REVIEW":
        conn.close(); return error("Case is not in Principal review",409)
    if allowed_role=="ED" and p["status"]!="ED_ESCALATED_REVIEW":
        conn.close(); return error("Only Principal-escalated cases enter the ED queue",403)
    if allowed_role=="HIGHER_AUTH" and action=="REJECT":
        conn.close(); return error("Higher Authority cannot reject; only Principal issues formal rejection",403)
    if allowed_role=="PRINCIPAL" and action=="ESCALATE" and not comments:
        conn.close(); return error("Escalation justification is mandatory")
    state=next_states[action]
    if action=="RETURN":
        conn.execute("UPDATE solutions SET status='RETURNED' WHERE id=?",(solution_id,))
    if action=="APPROVE":
        team_name=str(data.get("team_name") or "").strip()
        target_date=str(data.get("target_date") or "").strip()
        if allowed_role in {"PRINCIPAL","ED"} and (not team_name or not target_date):
            conn.close(); return error("Implementation team and target completion date are mandatory for approval")
        conn.execute("UPDATE solutions SET status='APPROVED' WHERE id=?",(solution_id,))
        conn.execute("UPDATE solutions SET status='NOT_SELECTED' WHERE problem_id=? AND id<>?",(p["id"],solution_id))
        if allowed_role in {"PRINCIPAL","ED"}:
            task="TASK-"+uuid.uuid4().hex[:10].upper()
            conn.execute("INSERT OR IGNORE INTO implementation_tasks(id,problem_id,solution_id,owner_user_id,team_name,target_date) VALUES(?,?,?,?,?,?)",
                         (task,p["id"],solution_id,data.get("owner_user_id"),team_name,data.get("target_date")))
            state="IMPLEMENTATION_ASSIGNED"
    conn.execute("UPDATE problems SET status=? WHERE id=?",(state,p["id"]))
    audit(conn,p["id"],allowed_role+"_"+action,comments,solution_id,p["status"],state)
    conn.commit(); conn.close(); return jsonify(success=True,status=state),200


@ripple.post("/api/ripple/problems/<pid>/higher-authority")
@require_login
def higher_authority(pid):
    return authority_action(pid,"HIGHER_AUTH",{"FORWARD","RETURN","REQUEST_INFO"},
       {"FORWARD":"PRINCIPAL_REVIEW","RETURN":"REVISION_REQUESTED","REQUEST_INFO":"INFO_REQUESTED"})


@ripple.post("/api/ripple/problems/<pid>/principal")
@require_login
def principal_decision(pid):
    return authority_action(pid,"PRINCIPAL",{"APPROVE","REJECT","RETURN","REQUEST_INFO","ESCALATE"},
       {"APPROVE":"APPROVED_PENDING_ASSIGNMENT","REJECT":"REJECTED_CLOSED","RETURN":"REVISION_REQUESTED","REQUEST_INFO":"INFO_REQUESTED","ESCALATE":"ED_ESCALATED_REVIEW"})


@ripple.post("/api/ripple/problems/<pid>/executive-director")
@require_login
def executive_decision(pid):
    return authority_action(pid,"ED",{"APPROVE","REJECT","RETURN"},
       {"APPROVE":"APPROVED_PENDING_ASSIGNMENT","REJECT":"REJECTED_CLOSED","RETURN":"PRINCIPAL_REVIEW"})


@ripple.post("/api/ripple/tasks/<task_id>/status")
@require_login
def update_task(task_id):
    conn=connect(); task=conn.execute("SELECT * FROM implementation_tasks WHERE id=?",(task_id,)).fetchone()
    if not task: conn.close(); return error("Task not found",404)
    data=request.get_json(silent=True) or {}; state=str(data.get("status") or "").upper()
    if state not in TASK_STATES-{"COMPLETED"}: conn.close(); return error("Invalid implementation status",400)
    problem=conn.execute("SELECT department_id FROM problems WHERE id=?",(task["problem_id"],)).fetchone()
    if not has_role(conn,"IMPL_TEAM",problem["department_id"]):
        conn.close(); return error("Implementation Team assignment for this department required",403)
    if task["owner_user_id"] and task["owner_user_id"]!=actor_id() and not has_role(conn,"PRINCIPAL") and not has_role(conn,"ED"):
        conn.close(); return error("This implementation task is assigned to another owner",403)
    allowed={"NOT_STARTED":{"IN_PROGRESS"},"IN_PROGRESS":{"ON_HOLD","VERIFICATION_REQUIRED"},"ON_HOLD":{"IN_PROGRESS"},"VERIFICATION_REQUIRED":set()}
    if state not in allowed.get(task["status"],set()):
        conn.close(); return error(f"Invalid task transition: {task['status']} to {state}",409)
    note=str(data.get("note") or "").strip()
    if state=="ON_HOLD" and not note: conn.close(); return error("Blocker description is mandatory for ON_HOLD",400)
    if state=="VERIFICATION_REQUIRED":
        evidence=conn.execute("SELECT COUNT(*) n FROM evidence WHERE task_id=?",(task_id,)).fetchone()["n"]
        if evidence<1: conn.close(); return error("Completion evidence is required before verification",409)
    conn.execute("UPDATE implementation_tasks SET status=?,blocker_notes=CASE WHEN ?='ON_HOLD' THEN ? ELSE blocker_notes END WHERE id=?",
                 (state,state,note,task_id))
    if state=="IN_PROGRESS":
        conn.execute("UPDATE problems SET status='IMPLEMENTATION_IN_PROGRESS' WHERE id=?",(task["problem_id"],))
    audit(conn,task["problem_id"],"IMPLEMENTATION_"+state,note or "Implementation status updated",task["solution_id"],task["status"],state)
    conn.commit(); conn.close(); return jsonify(success=True,status=state)


@ripple.post("/api/ripple/tasks/<task_id>/evidence")
@require_login
def add_evidence(task_id):
    conn=connect(); task=conn.execute("SELECT * FROM implementation_tasks WHERE id=?",(task_id,)).fetchone()
    if not task: conn.close(); return error("Task not found",404)
    problem=conn.execute("SELECT department_id FROM problems WHERE id=?",(task["problem_id"],)).fetchone()
    if not has_role(conn,"IMPL_TEAM",problem["department_id"]): conn.close(); return error("Implementation Team assignment for this department required",403)
    if task["owner_user_id"] and task["owner_user_id"]!=actor_id(): conn.close(); return error("This implementation task is assigned to another owner",403)
    if task["status"] not in {"IN_PROGRESS","ON_HOLD"}:
        conn.close(); return error("Evidence can only be registered while implementation is active",409)
    data=request.get_json(silent=True) or {}
    name=str(data.get("file_name") or "").strip(); uri=str(data.get("file_uri") or "").strip()
    desc=str(data.get("description") or "").strip(); digest=str(data.get("sha256") or "").lower()
    if not name or not uri or not desc or len(digest)!=64 or any(c not in "0123456789abcdef" for c in digest):
        conn.close(); return error("File name, storage URI, description, and valid SHA-256 digest are required")
    eid=uuid.uuid4().hex
    conn.execute("INSERT INTO evidence(id,task_id,uploaded_by,file_name,file_uri,file_hash_sha256,description,uploaded_at) VALUES(?,?,?,?,?,?,?,?)",
                 (eid,task_id,actor_id(),name,uri,digest,desc,iso(utcnow())))
    audit(conn,task["problem_id"],"EVIDENCE_UPLOADED","Evidence metadata and SHA-256 digest recorded",task["solution_id"])
    conn.commit(); conn.close(); return jsonify(success=True,evidence_id=eid),201


@ripple.post("/api/ripple/tasks/<task_id>/verify")
@require_login
def verify_task(task_id):
    conn=connect(); task=conn.execute("SELECT * FROM implementation_tasks WHERE id=?",(task_id,)).fetchone()
    if not task: conn.close(); return error("Task not found",404)
    problem=conn.execute("SELECT department_id FROM problems WHERE id=?",(task["problem_id"],)).fetchone()
    if not has_role(conn,"VERIFIER",problem["department_id"]): conn.close(); return error("Authorized department-scoped independent Verifier role required",403)
    if task["status"]!="VERIFICATION_REQUIRED": conn.close(); return error("Task is not awaiting verification",409)
    evidence_rows=conn.execute("SELECT uploaded_by FROM evidence WHERE task_id=?",(task_id,)).fetchall()
    if not evidence_rows:
        conn.close(); return error("Evidence is required",409)
    if task["owner_user_id"]==actor_id() or any(x["uploaded_by"]==actor_id() for x in evidence_rows):
        conn.close(); return error("Independent verification must be performed by someone other than the implementation owner or evidence submitter",403)
    data=request.get_json(silent=True) or {}; outcome=str(data.get("outcome") or "").upper(); remarks=str(data.get("remarks") or "").strip()
    if outcome not in {"PASS","FAIL"} or not remarks: conn.close(); return error("PASS/FAIL outcome and remarks are required")
    now=iso(utcnow()); vid=uuid.uuid4().hex
    conn.execute("INSERT INTO verification_records(id,task_id,verifier_id,outcome,remarks,verified_at) VALUES(?,?,?,?,?,?)",
                 (vid,task_id,actor_id(),outcome,remarks,now))
    new_status="COMPLETED" if outcome=="PASS" else "IN_PROGRESS"
    conn.execute("UPDATE implementation_tasks SET status=? WHERE id=?",(new_status,task_id))
    conn.execute("UPDATE problems SET status=? WHERE id=?",
                 ("RESOLVED" if outcome=="PASS" else "IMPLEMENTATION_IN_PROGRESS",task["problem_id"]))
    audit(conn,task["problem_id"],"VERIFICATION_"+outcome,remarks,task["solution_id"],task["status"],new_status)
    conn.commit(); conn.close(); return jsonify(success=True,task_status=new_status,problem_status="RESOLVED" if outcome=="PASS" else "IMPLEMENTATION_IN_PROGRESS")


@ripple.get("/api/ripple/notifications")
@require_login
def ripple_notifications():
    conn=connect()
    rows=conn.execute("SELECT * FROM notifications WHERE recipient_id=? ORDER BY created_at DESC LIMIT 100",(actor_id(),)).fetchall()
    result=[dict(r) for r in rows]
    for item in result: item["payload"]=json.loads(item.pop("payload_json"))
    conn.close(); return jsonify(result)


@ripple.get("/api/ripple/problems/<pid>/dossier")
@require_login
def problem_dossier(pid):
    conn=connect()
    p=problem_row(conn,pid)
    if not p:
        conn.close(); return error("Problem not found",404)
    roles=get_roles(conn,actor())
    if any(r=="SYS_ADMIN" for r,d in roles):
        conn.close(); return error("System Administrators cannot access institutional case dossiers",403)
    dept_ids={d for _,d in roles if d is not None}
    global_access=any(r in {"PRINCIPAL","ED"} and d is None for r,d in roles)
    governance_access=any(r in {"COUNCIL","TEACHER","HOD","HIGHER_AUTH","IMPL_TEAM","VERIFIER"} for r,d in roles)
    own=p["submitter_id"]==actor_id()
    student=any(r=="STUDENT" for r,d in roles)
    if any(r=="ED" and d is None for r,d in roles) and p["status"]!="ED_ESCALATED_REVIEW":
        conn.close(); return error("Executive Director access is limited to Principal-escalated cases",403)
    if not (global_access or governance_access or own or p["department_id"] in dept_ids or (student and p["visibility"]=="PUBLIC")):
        conn.close(); return error("This case is outside your authorized scope",403)
    problem=serialize_problem(conn,p)
    student_only=student and not any(r in {"COUNCIL","TEACHER","HOD","HIGHER_AUTH","PRINCIPAL","ED","IMPL_TEAM","VERIFIER"} for r,d in roles)
    solution_query="SELECT * FROM solutions WHERE problem_id=? ORDER BY submitted_at"
    if student_only:
        # Demo fixtures are explicitly labelled training examples, so show their
        # sample proposals in every demo profile. Real student cases retain the
        # publication gate and reveal only approved solutions after authority review.
        if str(p["problem_code"]).startswith("RPL-DEMO-"):
            solutions=conn.execute("SELECT * FROM solutions WHERE problem_id=? ORDER BY submitted_at",(p["id"],)).fetchall()
        else:
            publishable={"APPROVED_PENDING_ASSIGNMENT","IMPLEMENTATION_ASSIGNED","IMPLEMENTATION_IN_PROGRESS","RESOLVED"}
            if p["status"] in publishable:
                solutions=conn.execute("SELECT * FROM solutions WHERE problem_id=? AND status='APPROVED' ORDER BY submitted_at",(p["id"],)).fetchall()
            else:
                solutions=[]
    else:
        solutions=conn.execute(solution_query,(p["id"],)).fetchall()
    items=[]
    for s in solutions:
        d=dict(s)
        d["versions"]=[dict(v) for v in conn.execute("SELECT version,payload_json,created_by,created_at,reviewer_comment FROM solution_versions WHERE solution_id=? ORDER BY version",(s["id"],))]
        for v in d["versions"]:
            v["payload"]=json.loads(v.pop("payload_json"))
        items.append(d)
    task=conn.execute("SELECT * FROM implementation_tasks WHERE problem_id=?",(p["id"],)).fetchone()
    task_data=dict(task) if task else None
    if task_data:
        task_data["evidence"]=[dict(x) for x in conn.execute("SELECT id,file_name,file_uri,file_hash_sha256,description,uploaded_at FROM evidence WHERE task_id=? ORDER BY uploaded_at",(task_data["id"],))]
        task_data["verifications"]=[dict(x) for x in conn.execute("SELECT outcome,remarks,verified_at FROM verification_records WHERE task_id=? ORDER BY verified_at",(task_data["id"],))]
    history=[dict(x) for x in conn.execute("SELECT actor_role,action,from_state,to_state,comments,created_at FROM approval_history WHERE problem_id=? ORDER BY created_at",(p["id"],))]
    if student_only:
        public_actions={"PROBLEM_REGISTERED","PRINCIPAL_APPROVE","PRINCIPAL_REJECT","ED_APPROVE","ED_REJECT","VERIFICATION_PASS"}
        history=[h for h in history if h["action"] in public_actions]
    conn.close()
    return jsonify(problem=problem,solutions=items,task=task_data,history=history)


@ripple.post("/api/ripple/problems/<pid>/solicit")
@require_login
def solicit_contribution(pid):
    conn=connect()
    p=problem_row(conn,pid)
    if not p:
        conn.close(); return error("Problem not found",404)
    if not has_role(conn,"HOD",p["department_id"]):
        conn.close(); return error("Department HOD role required",403)
    if p["status"]!="PROPOSAL_WINDOW_OPEN" or utcnow()>=datetime.fromisoformat(p["proposal_deadline"].replace("Z","+00:00")):
        conn.close(); return error("Contribution requests are only available while the proposal window is open",409)
    data=request.get_json(silent=True) or {}
    group=str(data.get("group") or "").upper()
    comments=str(data.get("comments") or "").strip()
    if group not in {"COUNCIL","TEACHER"} or not comments:
        conn.close(); return error("Choose COUNCIL or TEACHER and provide a written request",400)
    flag=p["council_req_met"] if group=="COUNCIL" else p["teacher_req_met"]
    required=p["requires_council"] if group=="COUNCIL" else p["requires_teacher"]
    if not required or flag:
        conn.close(); return error("This contribution is not currently outstanding",409)
    members=conn.execute("SELECT user_id FROM role_assignments WHERE role=? AND department_id=? AND valid_from<=? AND (valid_to IS NULL OR valid_to>?)",(group,p["department_id"],iso(utcnow()),iso(utcnow()))).fetchall()
    for m in members:
        notify(conn,m["user_id"],p["id"],"CONTRIBUTION_REQUEST",{"problem_code":p["problem_code"],"group":group,"comments":comments,"deadline":p["proposal_deadline"]})
    audit(conn,p["id"],"CONTRIBUTION_SOLICITED",group+": "+comments,from_state=p["status"],to_state=p["status"])
    conn.commit(); conn.close()
    return jsonify(success=True,notified=len(members)),200


@ripple.post("/api/ripple/solutions/<solution_id>/revise")
@require_login
def revise_solution(solution_id):
    conn=connect()
    s=conn.execute("SELECT * FROM solutions WHERE id=?",(solution_id,)).fetchone()
    if not s:
        conn.close(); return error("Proposal not found",404)
    if s["author_id"]!=actor_id():
        conn.close(); return error("Only the original proposer may revise this proposal",403)
    p=conn.execute("SELECT * FROM problems WHERE id=?",(s["problem_id"],)).fetchone()
    if p["status"] not in {"REVISION_REQUESTED","INFO_REQUESTED"} or s["status"] not in {"RETURNED","REVISION_REQUESTED","SUBMITTED"}:
        conn.close(); return error("This proposal has not been returned for revision",409)
    data=request.get_json(silent=True) or {}
    fields=["title","approach","estimated_cost","estimated_days","resources"]
    if any(data.get(k) in (None,"") for k in fields):
        conn.close(); return error("All proposal fields are required",400)
    try: days=int(data["estimated_days"])
    except (TypeError,ValueError): conn.close(); return error("estimated_days must be an integer",400)
    if days<1:
        conn.close(); return error("estimated_days must be positive",400)
    version=s["current_version"]+1
    payload={k:data[k] for k in fields}
    now=iso(utcnow())
    conn.execute("INSERT INTO solution_versions(solution_id,version,payload_json,created_by,created_at,reviewer_comment) VALUES(?,?,?,?,?,?)",(solution_id,version,json.dumps(payload),actor_id(),now,"Resubmitted after review"))
    conn.execute("UPDATE solutions SET title=?,approach=?,estimated_cost=?,estimated_days=?,resources=?,current_version=?,status='RESUBMITTED' WHERE id=?",(str(data["title"]).strip(),str(data["approach"]).strip(),str(data["estimated_cost"]).strip(),days,str(data["resources"]).strip(),version,solution_id))
    last=conn.execute("SELECT actor_role FROM approval_history WHERE problem_id=? ORDER BY id DESC LIMIT 1",(p["id"],)).fetchone()
    return_state="PRINCIPAL_REVIEW" if last and last["actor_role"] in {"PRINCIPAL","ED"} else "HIGHER_AUTHORITY_REVIEW"
    conn.execute("UPDATE problems SET status=? WHERE id=?",(return_state,p["id"]))
    audit(conn,p["id"],"SOLUTION_REVISION_SUBMITTED",f"Proposal revised as version {version}",solution_id,p["status"],return_state)
    conn.commit(); conn.close()
    return jsonify(success=True,version=version),200


@ripple.get("/api/ripple/tasks")
@require_login
def list_tasks():
    conn=connect()
    roles=get_roles(conn,actor())
    if any(r=="SYS_ADMIN" for r,d in roles):
        conn.close(); return jsonify([])
    dept_ids={d for _,d in roles if d is not None}
    global_access=any(r in {"PRINCIPAL","ED"} and d is None for r,d in roles)
    rows=conn.execute("SELECT t.*,p.problem_code,p.title AS problem_title,p.department_id,p.visibility,p.submitter_id FROM implementation_tasks t JOIN problems p ON p.id=t.problem_id ORDER BY t.rowid DESC").fetchall()
    out=[]
    for row in rows:
        if not global_access and row["department_id"] not in dept_ids and row["owner_user_id"]!=actor_id():
            continue
        item=dict(row)
        if item["visibility"]=="PRIVATE":
            item.pop("submitter_id",None)
        out.append(item)
    conn.close()
    return jsonify(out)


@ripple.post("/api/ripple/notifications/<int:notification_id>/read")
@require_login
def mark_notification_read(notification_id):
    conn=connect()
    cur=conn.execute("UPDATE notifications SET read_at=? WHERE id=? AND recipient_id=?",(iso(utcnow()),notification_id,actor_id()))
    conn.commit(); conn.close()
    if not cur.rowcount:
        return error("Notification not found",404)
    return jsonify(success=True)
