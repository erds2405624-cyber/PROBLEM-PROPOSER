import os
import io
import csv
import json
from functools import wraps
from datetime import datetime, timedelta
from flask import Flask, render_template, request, jsonify, session, redirect, url_for, flash, Response
from werkzeug.security import check_password_hash
import database as db
from database import (
    init_db, get_db_connection, auto_check_deadlines, get_campus_voice_db,
    get_all_issues, get_issue_by_id, get_issue_by_ticket_id, create_issue,
    add_solution, vote_solution, adopt_solution, update_issue_status,
    get_issue_stats, get_leaderboard_data, get_students, get_student_by_exam_no
)

app = Flask(__name__)
# Production sessions must use a deployment secret, never a committed fallback.
_secret = os.environ.get('SECRET_KEY')
if os.environ.get('PORT') and not _secret:
    raise RuntimeError('SECRET_KEY must be configured in the deployment environment')
app.config.update(SECRET_KEY=_secret or os.urandom(32), SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax', SESSION_COOKIE_SECURE=bool(os.environ.get('PORT')), PERMANENT_SESSION_LIFETIME=timedelta(hours=8))
GOOGLE_CLIENT_ID = os.environ.get('GOOGLE_CLIENT_ID', '483274118325-5q5ar7erphdfs41hpmdhb511gmiedcet.apps.googleusercontent.com')

init_db()

# RIPPLE PRD v2 workflow is isolated from legacy Campus Voice data.
import ripple_v2 as ripple_core
from ripple_v2 import ripple as ripple_v2_blueprint, init_ripple_db
init_ripple_db()

# Development-only demo fixtures. They are never created on hosted deployments
# unless ALLOW_DEMO_AUTH=true is explicitly set in the Render environment.
DEMO_ROLE_BY_EMAIL = {
    "demo.student@ripple.test": "STUDENT",
    "demo.council@ripple.test": "COUNCIL",
    "demo.teacher@ripple.test": "TEACHER",
    "demo.hod@ripple.test": "HOD",
    "demo.higherauthority@ripple.test": "HIGHER_AUTH",
    "demo.principal@ripple.test": "PRINCIPAL",
    "demo.executivedirector@ripple.test": "ED",
    "demo.implementation@ripple.test": "IMPL_TEAM",
    "demo.verifier@ripple.test": "VERIFIER",
    "demo.admin@ripple.test": "SYS_ADMIN",
}
DEMO_ROLE_NAMES = {
    "STUDENT": "Demo Student",
    "COUNCIL": "Demo Student Council",
    "TEACHER": "Demo Faculty Member",
    "HOD": "Demo Head of Department",
    "HIGHER_AUTH": "Demo Higher Authority",
    "PRINCIPAL": "Demo Principal",
    "ED": "Demo Executive Director",
    "IMPL_TEAM": "Demo Implementation Team",
    "VERIFIER": "Demo Independent Verifier",
}

def demo_auth_allowed():
    return os.environ.get("ALLOW_DEMO_AUTH", "false").strip().lower() == "true" or not os.environ.get("PORT")

def ensure_demo_department():
    conn = ripple_core.connect()
    conn.execute("INSERT OR IGNORE INTO departments(name,division) VALUES('RIPPLE Demo Department','Development')")
    dept = conn.execute("SELECT id FROM departments WHERE name='RIPPLE Demo Department'").fetchone()
    conn.execute("INSERT OR IGNORE INTO jurisdictions(department_id,requires_council,requires_teacher,updated_at,updated_by) VALUES(?,1,1,?,?)",
                 (dept["id"], ripple_core.iso(ripple_core.utcnow()), "DEMO_FIXTURE"))
    conn.commit()
    conn.close()
    return dept["id"]

if demo_auth_allowed():
    demo_department_id = ensure_demo_department()
    ripple_core.seed_demo_cases(demo_department_id)
app.register_blueprint(ripple_v2_blueprint)

# The deadline closer also runs independently of user traffic. Its database writes
# are idempotent, so multiple web workers cannot double-close a case or duplicate reminders.
_ripple_scheduler = None
_scheduler_enabled = os.environ.get(
    'ENABLE_RIPPLE_SCHEDULER', 'true' if os.environ.get('PORT') else 'false'
).lower() == 'true'
if _scheduler_enabled:
    from apscheduler.schedulers.background import BackgroundScheduler
    from ripple_v2 import close_expired_windows
    _ripple_scheduler = BackgroundScheduler(timezone='UTC')
    _ripple_scheduler.add_job(
        close_expired_windows, 'interval', minutes=1,
        id='ripple_deadline_closer', max_instances=1, coalesce=True,
        replace_existing=True
    )
    _ripple_scheduler.start()

def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user' not in session:
            if request.path.startswith('/api/'):
                return jsonify({'error': 'Authentication required. Please sign in.'}), 401
            return redirect(url_for('login_page'))
        return f(*args, **kwargs)
    return decorated_function

def role_required(allowed_roles):
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if 'user' not in session:
                if request.path.startswith('/api/'):
                    return jsonify({'error': 'Authentication required.'}), 401
                return redirect(url_for('login_page'))
            user_role = session['user']['role']
            user_email = session['user'].get('email', '').lower()
            is_teach_dual = (user_email == 'teach@gmail.com' and ('Teacher' in allowed_roles or 'Council' in allowed_roles))
            if user_role not in allowed_roles and user_role != 'Admin' and not is_teach_dual:
                if request.path.startswith('/api/'):
                    return jsonify({'error': f'Access Denied: Only {", ".join(allowed_roles)} can access this resource.'}), 403
                return render_template('unauthorized.html', role=user_role, allowed=allowed_roles), 403
            return f(*args, **kwargs)
        return decorated_function
    return decorator

@app.before_request
def trigger_deadline_check():
    auto_check_deadlines()

# -------------------- AUTHENTICATION --------------------

@app.route('/login')
def login_page():
    # RIPPLE is now the primary workflow for every authenticated role.
    # Keep legacy portal URLs available explicitly, but never send users there
    # as the default post-login destination.
    if 'user' in session:
        return redirect('/ripple')
    return render_template('login.html', google_client_id=GOOGLE_CLIENT_ID)

@app.route('/api/auth/login', methods=['POST'])
def api_login():
    data = request.get_json(silent=True) or {}
    raw_login = data.get('email', '').strip()
    password = data.get('password', '').strip()
    
    if not raw_login or not password:
        return jsonify({'error': 'Email and password are required.'}), 400
        
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('SELECT * FROM users WHERE LOWER(email) = ?', (raw_login.lower(),))
    user = cursor.fetchone()
    
    # Development-only instant-login presets for every RIPPLE workflow position.
    demo_role = DEMO_ROLE_BY_EMAIL.get(raw_login.lower())
    if demo_role and not demo_auth_allowed():
        return jsonify({"error": "Demo presets are disabled on this deployment."}), 403

    # Specific recognized legacy accounts
    target_role = None
    target_name = None
    if raw_login.lower() in ['erd_s1803155@csacademy.in', 'council@gmail.com']:
        target_role = 'Council'
        target_name = 'Student Council Lead'
    elif raw_login.lower() in ['erd_s1401728@csacademy.in', 'teach@gmail.com']:
        target_role = 'Teacher'
        target_name = 'Faculty Reviewer & Teacher'

    if demo_role:
        target_role = 'Admin' if demo_role == 'SYS_ADMIN' else 'Student'
        target_name = DEMO_ROLE_NAMES.get(demo_role, 'Demo System Administrator')

    if not user and (target_role or demo_role):
        from werkzeug.security import generate_password_hash
        default_pw = generate_password_hash('csacademy')
        avatar = f"https://ui-avatars.com/api/?name={target_name.replace(' ', '+')}&background=6366f1&color=fff"
        cursor.execute("""
            INSERT INTO users (email, password_hash, name, role, avatar)
            VALUES (?, ?, ?, ?, ?)
        """, (raw_login.lower(), default_pw, target_name, target_role, avatar))
        conn.commit()
        cursor.execute('SELECT * FROM users WHERE LOWER(email) = ?', (raw_login.lower(),))
        user = cursor.fetchone()
    elif user and target_role and user['role'] != target_role:
        cursor.execute('UPDATE users SET role = ? WHERE id = ?', (target_role, user['id']))
        conn.commit()
        cursor.execute('SELECT * FROM users WHERE id = ?', (user['id'],))
        user = cursor.fetchone()
    
    # If not found directly in users, resolve student details from students table
    if not user:
        student = db.get_student_by_identifier(raw_login)
        if student:
            cursor.execute('SELECT * FROM users WHERE LOWER(email) = ?', (student['email'].lower(),))
            user = cursor.fetchone()
            if not user:
                from werkzeug.security import generate_password_hash
                clean_name = student.get('name', 'Student').title()
                default_pw = generate_password_hash('csacademy')
                avatar = f"https://ui-avatars.com/api/?name={clean_name.replace(' ', '+')}&background=6366f1&color=fff"
                cursor.execute("""
                    INSERT INTO users (email, password_hash, name, role, avatar)
                    VALUES (?, ?, ?, 'Student', ?)
                """, (student['email'], default_pw, clean_name, avatar))
                conn.commit()
                cursor.execute('SELECT * FROM users WHERE LOWER(email) = ?', (student['email'].lower(),))
                user = cursor.fetchone()
    conn.close()

    if not user:
        return jsonify({'error': 'Invalid email address or password.'}), 401
        
    # Shared demo password is accepted only in local development or when the
    # explicit hosted-development flag is enabled.
    demo_auth_enabled = demo_auth_allowed()
    if password == 'csacademy' and not demo_auth_enabled and os.environ.get('PORT'):
        is_valid_pw = False
    else:
        is_valid_pw = (password == 'csacademy' and demo_auth_enabled) or check_password_hash(user['password_hash'], password)
    if not is_valid_pw:
        return jsonify({'error': 'Invalid email address or password.'}), 401
        
    session['user'] = {
        'id': user['id'],
        'email': user['email'],
        'name': user['name'],
        'role': user['role'],
        'avatar': user['avatar']
    }

    # Preserve the legacy portal role mapping while also giving the two
    # existing Faculty/Council presets their corresponding RIPPLE v2 role.
    workflow_role = demo_role or {
        "erd_s1803155@csacademy.in": "COUNCIL",
        "council@gmail.com": "COUNCIL",
        "erd_s1401728@csacademy.in": "TEACHER",
        "teach@gmail.com": "TEACHER",
    }.get(raw_login.lower())

    # Provision only fixed, named demo identities. Governance roles are scoped
    # to the seeded demo department; Principal and ED are institution-wide.
    if workflow_role and workflow_role != "SYS_ADMIN":
        dept_id = ensure_demo_department()
        scope_id = None if workflow_role in {"PRINCIPAL", "ED"} else dept_id
        role_conn = ripple_core.connect()
        role_conn.execute("""
            INSERT INTO role_assignments(user_id,role,department_id,assigned_by,valid_from)
            SELECT ?,?,?,?,?
            WHERE NOT EXISTS (
                SELECT 1 FROM role_assignments
                WHERE user_id=? AND role=? AND COALESCE(department_id,-1)=COALESCE(?,-1)
                  AND (valid_to IS NULL OR valid_to>?)
            )
        """, (str(user['id']), workflow_role, scope_id, "DEMO_FIXTURE",
              ripple_core.iso(ripple_core.utcnow()), str(user['id']), workflow_role,
              scope_id, ripple_core.iso(ripple_core.utcnow())))
        role_conn.commit()
        role_conn.close()

    redirect_map = {
        'Student': '/student',
        'Council': '/council',
        'Teacher': '/teacher',
        'Admin': '/'
    }
    redirect_url = '/ripple'
    
    return jsonify({
        'success': True,
        'user': session['user'],
        'redirect_url': redirect_url
    })

def verify_google_token(token):
    """Verify Google's signature and audience; never trust an unverified JWT."""
    from google.oauth2 import id_token
    from google.auth.transport import requests as google_requests
    return id_token.verify_oauth2_token(token, google_requests.Request(), GOOGLE_CLIENT_ID)

@app.route('/api/auth/google', methods=['POST'])
def api_google_login():
    data = request.get_json(silent=True) or {}
    token = data.get('credential') or data.get('token')
    
    if not token:
        return jsonify({'error': 'Missing Google credential token.'}), 400
        
    try:
        id_info = verify_google_token(token)
    except Exception as e:
        return jsonify({'error': f'Google authentication failed: {str(e)}'}), 401
        
    google_email = id_info.get('email', '').strip().lower()
    google_name = id_info.get('name') or id_info.get('given_name') or 'Google User'
    google_picture = id_info.get('picture') or f"https://ui-avatars.com/api/?name={google_name.replace(' ', '+')}&background=4f46e5&color=fff"
    
    if not google_email:
        return jsonify({'error': 'Google account did not return an email address.'}), 400

    # Production Google sign-in is limited to institution-approved domains.
    if os.environ.get('PORT'):
        allowed_domains = {
            item.strip().lower()
            for item in os.environ.get('ALLOWED_EMAIL_DOMAINS', '').split(',')
            if item.strip()
        }
        if not allowed_domains:
            return jsonify({'error': 'Institutional email domains must be configured before production Google sign-in is enabled.'}), 503
        email_domain = google_email.rsplit('@', 1)[-1]
        if email_domain not in allowed_domains:
            return jsonify({'error': 'This Google account is not in an approved institutional domain.'}), 403
        
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('SELECT * FROM users WHERE LOWER(email) = ?', (google_email,))
    user = cursor.fetchone()
    
    # Specific recognized accounts for role assignment
    target_role = None
    target_name = None
    if google_email in ['erd_s1803155@csacademy.in', 'council@gmail.com']:
        target_role = 'Council'
        target_name = google_name if google_name != 'Google User' else 'Student Council Lead'
    elif google_email in ['erd_s1401728@csacademy.in', 'teach@gmail.com']:
        target_role = 'Teacher'
        target_name = google_name if google_name != 'Google User' else 'Faculty Reviewer & Teacher'

    if not user:
        student = db.get_student_by_identifier(google_email)
        role = target_role or 'Student'
        name = target_name or (student.get('name', google_name).title() if student else google_name)
            
        from werkzeug.security import generate_password_hash
        default_pw = generate_password_hash('csacademy')
        cursor.execute("""
            INSERT INTO users (email, password_hash, name, role, avatar)
            VALUES (?, ?, ?, ?, ?)
        """, (google_email, default_pw, name, role, google_picture))
        conn.commit()
        
        cursor.execute('SELECT * FROM users WHERE LOWER(email) = ?', (google_email,))
        user = cursor.fetchone()
    else:
        # Enforce target role if designated
        if target_role and user['role'] != target_role:
            cursor.execute('UPDATE users SET role = ? WHERE id = ?', (target_role, user['id']))
            conn.commit()
            cursor.execute('SELECT * FROM users WHERE id = ?', (user['id'],))
            user = cursor.fetchone()

        if google_picture and user['avatar'] != google_picture:
            cursor.execute('UPDATE users SET avatar = ? WHERE id = ?', (google_picture, user['id']))
            conn.commit()
            cursor.execute('SELECT * FROM users WHERE id = ?', (user['id'],))
            user = cursor.fetchone()

    # If council role, ensure member record exists in council_members table
    if user['role'] == 'Council':
        cursor.execute("""
            INSERT OR IGNORE INTO council_members (email, name, role, avatar)
            VALUES (?, ?, 'Council Member', ?)
        """, (google_email, user['name'], user['avatar']))
        conn.commit()
            
    conn.close()
    
    session['user'] = {
        'id': user['id'],
        'email': user['email'],
        'name': user['name'],
        'role': user['role'],
        'avatar': user['avatar']
    }
    
    redirect_map = {
        'Student': '/student',
        'Council': '/council',
        'Teacher': '/teacher',
        'Admin': '/'
    }
    redirect_url = '/ripple'
    
    return jsonify({
        'success': True,
        'user': session['user'],
        'redirect_url': redirect_url
    })

@app.route('/api/auth/logout', methods=['POST'])
def api_logout():
    # Clear the entire session, not just the user field, so role/profile state
    # cannot leak into the next demo account.
    session.clear()
    response = jsonify({'success': True, 'message': 'Signed out successfully.'})
    response.headers['Cache-Control'] = 'no-store'
    return response

@app.route('/logout', methods=['GET', 'POST'])
def logout():
    # Also support a direct sign-out URL if a page's JavaScript is unavailable.
    session.clear()
    response = redirect(url_for('login_page'))
    response.headers['Cache-Control'] = 'no-store'
    return response

@app.route('/api/auth/me', methods=['GET'])
def api_me():
    if 'user' in session:
        return jsonify({'authenticated': True, 'user': session['user']})
    return jsonify({'authenticated': False, 'user': None})

# -------------------- DEDICATED PORTAL PAGES --------------------

# 1. Campus Status Board (Public Overview for Logged-In Users)
@app.route('/')
@login_required
def index():
    return render_template('index.html', user=session.get('user'), active_page='overview')

# 2. Dedicated Student Grievance & Tracking Portal (Problem Proposer)
@app.route('/student')
@login_required
@role_required(['Student', 'Admin'])
def student_portal():
    return render_template('student_portal.html', user=session.get('user'), active_page='student')

# 3. Dedicated Student Council Solution Workspace (Solution Proposer)
@app.route('/council')
@login_required
@role_required(['Council', 'Admin'])
def council_portal():
    return render_template('council_portal.html', user=session.get('user'), active_page='council')

# 4. Dedicated Faculty Review & Resolution Hub
@app.route('/teacher')
@login_required
@role_required(['Teacher', 'Admin'])
def teacher_portal():
    return render_template('teacher_portal.html', user=session.get('user'), active_page='teacher')

# 5. Council Stars Leaderboard Window
@app.route('/leaderboard')
def leaderboard_page():
    return render_template('leaderboard_window.html', user=session.get('user'))

# 6. Student Directory Page
@app.route('/students')
def students_page():
    students = get_students()
    return render_template('students.html', students=students, user=session.get('user'), active_page='students')

# -------------------- INSTITUTIONAL COUNCIL APIS --------------------

@app.route('/api/stats', methods=['GET'])
def get_stats():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM problems WHERE status = 'OPEN'")
    open_count = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM problems WHERE status = 'UNDER_REVIEW'")
    under_review_count = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM problems WHERE status = 'RESOLVED'")
    resolved_count = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM solutions")
    total_solutions = cursor.fetchone()[0]
    conn.close()
    
    cv_stats = get_issue_stats()
    
    return jsonify({
        'open_count': open_count,
        'under_review_count': under_review_count,
        'resolved_count': resolved_count,
        'total_solutions': total_solutions,
        'total': cv_stats['total'],
        'submitted': cv_stats['submitted'],
        'under_review': cv_stats['under_review'],
        'in_progress': cv_stats['in_progress'],
        'resolved': cv_stats['resolved'],
        'solution_formulated': cv_stats['solution_formulated'],
        'categories': cv_stats['categories'],
        'urgencies': cv_stats['urgencies']
    })

@app.route('/api/problems', methods=['GET'])
def get_problems():
    conn = get_db_connection()
    cursor = conn.cursor()
    
    status_filter = request.args.get('status')
    category_filter = request.args.get('category')
    search = request.args.get('search')
    student_email = request.args.get('student_email')
    
    query = 'SELECT * FROM problems WHERE 1=1'
    params = []
    
    if status_filter and status_filter != 'ALL':
        query += ' AND status = ?'
        params.append(status_filter)
    if category_filter and category_filter != 'ALL':
        query += ' AND category = ?'
        params.append(category_filter)
    if student_email:
        query += ' AND student_email = ?'
        params.append(student_email)
    if search:
        query += ' AND (title LIKE ? OR description LIKE ? OR student_name LIKE ?)'
        wildcard = f'%{search}%'
        params.extend([wildcard, wildcard, wildcard])
        
    query += ' ORDER BY created_at DESC'
    cursor.execute(query, params)
    problem_rows = cursor.fetchall()
    
    cursor.execute('SELECT * FROM solutions ORDER BY submitted_at ASC')
    solution_rows = cursor.fetchall()
    
    solutions_by_problem = {}
    for s in solution_rows:
        pid = s['problem_id']
        if pid not in solutions_by_problem:
            solutions_by_problem[pid] = []
        solutions_by_problem[pid].append({
            'id': s['id'],
            'problem_id': s['problem_id'],
            'member_name': s['member_name'],
            'member_email': s['member_email'],
            'member_role': s['member_role'],
            'solution_text': s['solution_text'],
            'submitted_at': s['submitted_at'],
            'teacher_remarks': s['teacher_remarks'],
            'rating': s['rating'] if 'rating' in s.keys() else 0,
            'is_approved': bool(s['is_approved'])
        })
        
    now = datetime.now()
    problems = []
    for p in problem_rows:
        deadline_dt = datetime.strptime(p['deadline'], '%Y-%m-%d %H:%M:%S')
        remaining_seconds = max(0, int((deadline_dt - now).total_seconds()))
        is_expired = now >= deadline_dt
        
        p_solutions = solutions_by_problem.get(p['id'], [])
        approved_sol = next((s for s in p_solutions if s['id'] == p['approved_solution_id'] or s['is_approved']), None)
        
        problems.append({
            'id': p['id'],
            'student_name': p['student_name'],
            'student_email': p['student_email'],
            'category': p['category'],
            'title': p['title'],
            'description': p['description'],
            'created_at': p['created_at'],
            'deadline': p['deadline'],
            'remaining_seconds': remaining_seconds,
            'is_expired': is_expired,
            'status': p['status'],
            'teacher_name': p['teacher_name'],
            'teacher_email': p['teacher_email'],
            'approved_solution_id': p['approved_solution_id'],
            'best_solution_id': p['approved_solution_id'],
            'teacher_summary': p['teacher_summary'],
            'resolved_at': p['resolved_at'],
            'solutions': p_solutions,
            'approved_solution': approved_sol,
            'best_solution': approved_sol
        })
        
    conn.close()
    return jsonify(problems)

@app.route('/api/problems', methods=['POST'])
def create_problem():
    data = request.get_json(silent=True) or request.form or {}
    user = session.get('user') or {}
    
    title = (data.get('title') or '').strip()
    description = (data.get('description') or '').strip()
    category = (data.get('category') or 'General Facilities').strip()
    student_name = (data.get('student_name') or user.get('name') or 'Anonymous Student').strip()
    student_email = (data.get('student_email') or user.get('email') or 'student@school.edu').strip()
    teacher_email = 'teach@gmail.com'
    teacher_name = 'Faculty Reviewer'
    
    if not title or not description:
        return jsonify({'error': 'Title and description are required'}), 400
        
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute('SELECT id FROM problems')
    existing_ids = [r['id'] for r in cursor.fetchall()]
    nums = [int(i.split('-')[1]) for i in existing_ids if '-' in i and i.split('-')[1].isdigit()]
    next_num = max(nums, default=1000) + 1
    problem_id = f'PRB-{next_num}'
    
    now = datetime.now()
    deadline = now + timedelta(days=7)
    
    cursor.execute("""
        INSERT INTO problems (id, student_name, student_email, category, title, description, created_at, deadline, status, teacher_name, teacher_email)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        problem_id, student_name, student_email, category, title, description,
        now.strftime('%Y-%m-%d %H:%M:%S'),
        deadline.strftime('%Y-%m-%d %H:%M:%S'),
        'OPEN', teacher_name, teacher_email
    ))
    
    conn.commit()
    conn.close()
    
    return jsonify({
        'success': True, 
        'problem_id': problem_id, 
        'deadline': deadline.strftime('%Y-%m-%d %H:%M:%S'),
        'message': 'Problem reported successfully. Assigned 7-day student council deliberation window.'
    }), 201

@app.route('/api/problems/<problem_id>/solutions', methods=['POST'])
def submit_solution(problem_id):
    data = request.get_json(silent=True) or {}
    user = session.get('user')
    
    if user:
        user_email = user.get('email', '').lower()
        if user['role'] not in ['Council', 'Admin'] and user_email != 'teach@gmail.com':
            return jsonify({'error': 'Access Denied: Only Council members can propose action plans.'}), 403
        member_name = user['name']
        member_email = user['email']
        member_role = data.get('member_role', 'Council Member' if user_email != 'teach@gmail.com' else 'Faculty / Council Lead').strip()
    elif data.get('member_email'):
        member_name = data.get('member_name', 'Council Member').strip()
        member_email = data.get('member_email', '').strip()
        member_role = data.get('member_role', 'Council Member').strip()
    else:
        return jsonify({'error': 'Authentication required. Please sign in.'}), 401

    solution_text = data.get('solution_text', '').strip()
    if not solution_text:
        return jsonify({'error': 'Solution action plan is required.'}), 400
        
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute('SELECT * FROM problems WHERE id = ?', (problem_id,))
    problem = cursor.fetchone()
    if not problem:
        conn.close()
        return jsonify({'error': 'Problem not found.'}), 404
        
    now = datetime.now()
    deadline = datetime.strptime(problem['deadline'], '%Y-%m-%d %H:%M:%S')
    
    if problem['status'] != 'OPEN' or now > deadline:
        conn.close()
        return jsonify({
            'error': 'The 7-day solution submission window has ended for this issue.'
        }), 403
        
    cursor.execute('SELECT COUNT(*) FROM solutions')
    count = cursor.fetchone()[0]
    solution_id = f'SOL-{5001 + count}'
    
    cursor.execute("""
        INSERT INTO solutions (id, problem_id, member_name, member_email, member_role, solution_text, submitted_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (
        solution_id, problem_id, member_name, member_email, member_role, solution_text,
        now.strftime('%Y-%m-%d %H:%M:%S')
    ))
    
    cursor.execute("""
        INSERT OR IGNORE INTO council_members (email, name, role)
        VALUES (?, ?, ?)
    """, (member_email, member_name, member_role))
    
    conn.commit()
    conn.close()
    
    return jsonify({
        'success': True,
        'solution_id': solution_id,
        'message': 'Council solution proposal registered successfully.'
    }), 201

@app.route('/api/problems/<problem_id>/review', methods=['POST'])
@login_required
@role_required(['Teacher', 'Admin'])
def submit_teacher_review(problem_id):
    data = request.get_json(silent=True) or {}
    user = session['user']
    
    # Explicit guard: Student Council cannot publish teacher administrative directives
    if user.get('role') == 'Council':
        return jsonify({'error': 'Access Denied: Student Council cannot publish teacher administrative directives.'}), 403
    
    reviews = data.get('reviews', {})
    approved_solution_id = data.get('approved_solution_id') or data.get('best_solution_id')
    teacher_summary = data.get('teacher_summary') or data.get('general_remarks', '')
    
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute('SELECT * FROM problems WHERE id = ?', (problem_id,))
    problem = cursor.fetchone()
    if not problem:
        conn.close()
        return jsonify({'error': 'Problem not found.'}), 404

    if not approved_solution_id:
        cursor.execute('SELECT id FROM solutions WHERE problem_id = ?', (problem_id,))
        existing_sols = cursor.fetchall()
        if existing_sols:
            conn.close()
            return jsonify({'error': 'Please designate one proposed solution as the Approved Solution.'}), 400
        else:
            # When deliberation ends with 0 proposals, faculty can directly issue an administrative resolution
            cursor.execute('SELECT COUNT(*) FROM solutions')
            count = cursor.fetchone()[0]
            approved_solution_id = f'SOL-{5001 + count}'
            now = datetime.now()
            cursor.execute("""
                INSERT INTO solutions (id, problem_id, member_name, member_email, member_role, solution_text, submitted_at, rating, is_approved, teacher_remarks)
                VALUES (?, ?, ?, ?, 'Faculty Reviewer', ?, ?, 5, 1, 'Faculty Direct Directive')
            """, (
                approved_solution_id, problem_id, user['name'], user['email'],
                teacher_summary or 'Official administrative directive approved for immediate execution.',
                now.strftime('%Y-%m-%d %H:%M:%S')
            ))
        
    for sol_id, eval_data in reviews.items():
        remarks = eval_data.get('remarks', '').strip()
        rating_raw = eval_data.get('rating')
        if rating_raw is not None and str(rating_raw).isdigit():
            rating = int(rating_raw)
        else:
            rating = 5 if sol_id == approved_solution_id else 0
        is_approved = 1 if sol_id == approved_solution_id else 0
        
        cursor.execute("""
            UPDATE solutions 
            SET teacher_remarks = ?, rating = ?, is_approved = ?
            WHERE id = ? AND problem_id = ?
        """, (remarks, rating, is_approved, sol_id, problem_id))
        
    # Guarantee approved solution is marked approved and has non-zero rating
    cursor.execute("""
        UPDATE solutions 
        SET is_approved = (CASE WHEN id = ? THEN 1 ELSE 0 END),
            rating = (CASE WHEN id = ? AND rating = 0 THEN 5 ELSE rating END)
        WHERE problem_id = ?
    """, (approved_solution_id, approved_solution_id, problem_id))
        
    now_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    
    cursor.execute("""
        UPDATE problems 
        SET status = 'RESOLVED', approved_solution_id = ?, teacher_summary = ?, resolved_at = ?, teacher_name = ?, teacher_email = ?
        WHERE id = ?
    """, (approved_solution_id, teacher_summary, now_str, user['name'], user['email'], problem_id))
    
    conn.commit()
    conn.close()
    
    return jsonify({
        'success': True,
        'message': 'Resolution published successfully! The approved solution is now live.'
    })

@app.route('/api/leaderboard', methods=['GET'])
def api_leaderboard():
    leaderboard = get_leaderboard_data()
    return jsonify(leaderboard)

@app.route('/api/simulate/fast-forward', methods=['POST'])
@app.route('/api/test/fast-forward', methods=['POST'])
@login_required
def fast_forward():
    data = request.get_json(silent=True) or {}
    problem_id = data.get('problem_id')
    
    conn = get_db_connection()
    cursor = conn.cursor()
    
    now = datetime.now()
    new_created = now - timedelta(days=8)
    new_deadline = new_created + timedelta(days=7)
    
    if problem_id:
        cursor.execute("""
            UPDATE problems 
            SET created_at = ?, deadline = ?, status = 'UNDER_REVIEW'
            WHERE id = ?
        """, (new_created.strftime('%Y-%m-%d %H:%M:%S'), new_deadline.strftime('%Y-%m-%d %H:%M:%S'), problem_id))
    else:
        cursor.execute("""
            UPDATE problems 
            SET created_at = ?, deadline = ?, status = 'UNDER_REVIEW'
            WHERE status = 'OPEN'
        """, (new_created.strftime('%Y-%m-%d %H:%M:%S'), new_deadline.strftime('%Y-%m-%d %H:%M:%S')))
            
    conn.commit()
    conn.close()
    
    auto_check_deadlines()
    return jsonify({'success': True, 'message': 'Simulated fast-forward! Problem deadline expired and moved to Under Faculty Review.'})

# -------------------- STUDENT DIRECTORY APIS --------------------

@app.route('/api/students', methods=['GET'])
def api_get_students():
    search = request.args.get('search')
    class_name = request.args.get('class_name')
    grade = request.args.get('grade')
    students = get_students(search=search, class_name=class_name, grade=grade)
    return jsonify(students)

@app.route('/api/students/<exam_no>', methods=['GET'])
def api_get_student_by_exam_no(exam_no):
    student = get_student_by_exam_no(exam_no)
    if not student:
        return jsonify({'error': 'Student not found.'}), 404
    return jsonify(student)

# -------------------- CAMPUSVOICE ROUTES & APIS --------------------

@app.route('/api/webhook/google-form', methods=['POST'])
def webhook_google_form():
    data = request.get_json(silent=True) or request.form or {}
    if not data:
        return jsonify({'error': 'No payload received'}), 400
        
    ticket_id = create_issue(data)
    return jsonify({
        'success': True,
        'ticket_id': ticket_id,
        'message': f'Issue successfully recorded. Tracking ticket: {ticket_id}'
    }), 201

@app.route('/track', methods=['GET'], endpoint='track_issue')
def track_issue():
    ticket_id = request.args.get('ticket_id', '').strip()
    if ticket_id:
        issue = get_issue_by_ticket_id(ticket_id)
        return render_template('tracker.html', ticket_id=ticket_id, issue=issue, searched=True, user=session.get('user'))
    return render_template('tracker.html', ticket_id='', issue=None, searched=False, user=session.get('user'))

@app.route('/api/export-csv', methods=['GET'], endpoint='export_csv')
def export_csv():
    issues = get_all_issues()
    
    output = io.StringIO()
    writer = csv.writer(output)
    
    writer.writerow([
        'Ticket ID', 'Title', 'Category', 'Urgency', 'Status',
        'Student Name', 'Student Email', 'Student ID', 'Department', 'Year',
        'Location', 'Description', 'Student Suggestion',
        'Assigned Committee', 'Assigned To', 'Target Resolution Date',
        'Resolved At', 'Created At', 'Source'
    ])
    
    for i in issues:
        writer.writerow([
            i.get('ticket_id'), i.get('title'), i.get('category'), i.get('urgency'), i.get('status'),
            i.get('student_name'), i.get('student_email'), i.get('student_id'), i.get('department'), i.get('year'),
            i.get('location'), i.get('description'), i.get('student_suggestion'),
            i.get('assigned_committee'), i.get('assigned_to'), i.get('target_resolution_date'),
            i.get('resolved_at'), i.get('created_at'), i.get('source')
        ])
        
    csv_data = output.getvalue()
    return Response(
        csv_data,
        mimetype='text/csv',
        headers={'Content-Disposition': 'attachment; filename=campus_issues.csv'}
    )

@app.route('/dashboard', methods=['GET'], endpoint='dashboard')
def dashboard():
    stats = get_issue_stats()
    issues = get_all_issues()
    return render_template('dashboard.html', stats=stats, issues=issues, user=session.get('user'))

@app.route('/kanban', methods=['GET'], endpoint='kanban')
def kanban():
    issues = get_all_issues()
    columns = {
        'Submitted': [],
        'Under Review': [],
        'Solution Formulated': [],
        'In Progress': [],
        'Resolved': []
    }
    for i in issues:
        status = i.get('status', 'Submitted')
        if status in columns:
            columns[status].append(i)
        else:
            columns['Submitted'].append(i)
            
    return render_template('kanban.html', columns=columns, user=session.get('user'))

@app.route('/submit', methods=['GET', 'POST'], endpoint='submit_issue')
def submit_issue():
    if request.method == 'POST':
        data = request.form.to_dict()
        ticket_id = create_issue(data)
        flash(f'Your problem report has been submitted! Ticket ID: {ticket_id}', 'success')
        return redirect(url_for('track_issue', ticket_id=ticket_id))
    return render_template('submit.html', user=session.get('user'))

@app.route('/integrations', methods=['GET'], endpoint='integrations')
def integrations():
    return render_template('integration_guide.html', user=session.get('user'))

@app.route('/issue/<int:issue_id>', methods=['GET'], endpoint='issue_detail')
def issue_detail(issue_id):
    issue = get_issue_by_id(issue_id)
    if not issue:
        flash('Issue not found', 'error')
        return redirect(url_for('dashboard'))
    return render_template('issue_detail.html', issue=issue, user=session.get('user'))

@app.route('/api/solutions/<int:solution_id>/vote', methods=['POST'])
def api_vote_solution(solution_id):
    new_votes = vote_solution(solution_id)
    return jsonify({'success': True, 'votes': new_votes})

@app.route('/api/solutions/<int:solution_id>/adopt', methods=['POST'])
def api_adopt_solution(solution_id):
    data = request.get_json(silent=True) or {}
    issue_id = data.get('issue_id')
    actor_name = data.get('actor_name', 'Student Council')
    
    if not issue_id:
        return jsonify({'error': 'issue_id is required'}), 400
        
    success = adopt_solution(solution_id, issue_id, actor_name)
    return jsonify({'success': success})

@app.route('/api/issues/<int:issue_id>/solutions', methods=['POST'], endpoint='api_add_solution')
def api_add_solution_route(issue_id):
    data = request.form.to_dict() if request.form else (request.get_json(silent=True) or {})
    sol_id = add_solution(issue_id, data)
    
    if request.is_json:
        return jsonify({'success': True, 'solution_id': sol_id}), 201
    flash('Solution action plan proposed successfully.', 'success')
    return redirect(url_for('issue_detail', issue_id=issue_id))

@app.route('/api/issues/<int:issue_id>/status', methods=['POST'], endpoint='api_update_status')
def api_update_status_route(issue_id):
    data = request.get_json(silent=True) or request.form or {}
    new_status = data.get('status')
    actor_name = data.get('actor_name', 'Student Council')
    
    if not new_status:
        return jsonify({'error': 'Status is required'}), 400
        
    success = update_issue_status(issue_id, new_status, actor_name)
    if request.is_json:
        return jsonify({'success': success})
    flash(f'Status updated to {new_status}', 'success')
    return redirect(url_for('issue_detail', issue_id=issue_id))

@app.route('/api/issues/<int:issue_id>/comments', methods=['POST'], endpoint='api_add_comment')
def api_add_comment(issue_id):
    data = request.form if request.form else (request.get_json(silent=True) or {})
    author_name = data.get('author_name', 'Council Member')
    author_role = data.get('author_role', 'Student Council')
    comment_text = data.get('comment_text', '').strip()
    is_internal = 1 if data.get('is_internal') else 0
    
    if comment_text:
        conn = get_campus_voice_db()
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO comments (issue_id, author_name, author_role, comment_text, is_internal)
            VALUES (?, ?, ?, ?, ?)
        """, (issue_id, author_name, author_role, comment_text, is_internal))
        conn.commit()
        conn.close()
        flash('Comment posted successfully.', 'success')
        
    return redirect(url_for('issue_detail', issue_id=issue_id))

@app.route('/api/issues/<int:issue_id>/assignment', methods=['POST'], endpoint='api_update_assignment')
def api_update_assignment(issue_id):
    data = request.form if request.form else (request.get_json(silent=True) or {})
    assigned_committee = data.get('assigned_committee', '')
    assigned_to = data.get('assigned_to', '')
    target_date = data.get('target_resolution_date', '')
    
    conn = get_campus_voice_db()
    cursor = conn.cursor()
    cursor.execute("""
        UPDATE issues 
        SET assigned_committee = ?, assigned_to = ?, target_resolution_date = ? 
        WHERE id = ?
    """, (assigned_committee, assigned_to, target_date, issue_id))
    
    now_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    cursor.execute("""
        INSERT INTO activity_log (issue_id, action_type, description, actor_name, timestamp)
        VALUES (?, 'Assignment Updated', ?, 'Council Admin', ?)
    """, (issue_id, f"Assigned to {assigned_to} ({assigned_committee})", now_str))
    
    conn.commit()
    conn.close()
    flash('Assignment and target date updated.', 'success')
    return redirect(url_for('issue_detail', issue_id=issue_id))

@app.route('/api/simulate/webhook', methods=['POST'])
def simulate_webhook():
    sample_data = {
        'source': 'Google Form Simulation',
        'student_name': 'Kavya Subramanian',
        'student_email': 'kavya.s@student.edu',
        'student_id': 'CS-2025-044',
        'department': 'Computer Science',
        'year': '2nd Year',
        'is_anonymous': False,
        'category': 'Hostel & Living',
        'urgency': 'High',
        'title': 'Hot Water Geysers malfunctioning in Girls Hostel 1',
        'location': 'Girls Hostel 1, 3rd Floor Bathrooms',
        'description': 'Geysers tripping circuit breakers in morning hours (6:30 - 8:00 AM).',
        'student_suggestion': 'Upgrade heating element and circuit breaker relay.'
    }
    ticket_id = create_issue(sample_data)
    return jsonify({
        'success': True,
        'ticket_id': ticket_id,
        'message': f'Simulated Google Form submission received! Ticket ID: {ticket_id}'
    })

@app.get('/health')
def health_check():
    return jsonify({'status': 'ok', 'service': 'ripple-campus-portal'}), 200

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    is_prod = bool(os.environ.get('PORT'))
    print(f"Starting Campus Issue & Resolution Portal on http://0.0.0.0:{port}")
    app.run(host='0.0.0.0', port=port, debug=not is_prod)


