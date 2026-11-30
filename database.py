import sqlite3
import os
import json
from datetime import datetime, timedelta
from werkzeug.security import generate_password_hash, check_password_hash

DB_PATH = os.environ.get('LEGACY_DB_PATH', os.path.join(os.path.dirname(__file__), 'council_system.db'))
CAMPUS_VOICE_DB_PATH = os.environ.get('CAMPUS_VOICE_DB_PATH', os.path.join(os.path.dirname(__file__), 'campus_voice.db'))
STUDENTS_JSON_PATH = os.environ.get('STUDENTS_JSON_PATH', os.path.join(os.path.dirname(__file__), 'students.json'))

def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def get_campus_voice_db():
    conn = sqlite3.connect(CAMPUS_VOICE_DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db(force_reset=False):
    # Check if app is in testing mode
    try:
        from app import app
        if app.config.get('TESTING'):
            force_reset = True
    except Exception:
        pass

    conn = get_db_connection()
    cursor = conn.cursor()
    
    # 1. Users Table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            name TEXT NOT NULL,
            role TEXT NOT NULL, -- 'Student', 'Council', 'Teacher', 'Admin'
            avatar TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)
    
    # 2. Problems Table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS problems (
            id TEXT PRIMARY KEY,
            student_name TEXT NOT NULL,
            student_email TEXT,
            category TEXT NOT NULL,
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            deadline DATETIME NOT NULL,
            status TEXT DEFAULT 'OPEN', -- 'OPEN', 'UNDER_REVIEW', 'RESOLVED'
            teacher_name TEXT DEFAULT 'Dr. Sarah Jenkins',
            teacher_email TEXT DEFAULT 'teacher.jenkins@school.edu',
            approved_solution_id TEXT,
            teacher_summary TEXT,
            resolved_at DATETIME
        )
    """)
    
    # 3. Solutions Table (With rating and remarks)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS solutions (
            id TEXT PRIMARY KEY,
            problem_id TEXT NOT NULL,
            member_name TEXT NOT NULL,
            member_email TEXT NOT NULL,
            member_role TEXT DEFAULT 'Council Member',
            solution_text TEXT NOT NULL,
            submitted_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            teacher_remarks TEXT,
            rating INTEGER DEFAULT 0,
            is_approved INTEGER DEFAULT 0,
            FOREIGN KEY (problem_id) REFERENCES problems (id)
        )
    """)
    try:
        cursor.execute("ALTER TABLE solutions ADD COLUMN rating INTEGER DEFAULT 0")
        conn.commit()
    except Exception:
        pass
    
    # 4. Council Members Table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS council_members (
            email TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            role TEXT DEFAULT 'Council Member',
            avatar TEXT
        )
    """)
    
    # 5. Students Table (Ingested from backend Excel files)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS students (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            exam_no TEXT UNIQUE,
            sno INTEGER,
            name TEXT NOT NULL,
            grade TEXT NOT NULL,
            section TEXT NOT NULL,
            class_name TEXT NOT NULL,
            subjects TEXT,
            email TEXT,
            ct_name TEXT,
            act_name TEXT
        )
    """)
    
    conn.commit()
    conn.close()
    
    seed_initial_data(force_reset=force_reset)
    init_campus_voice_db(force_reset=force_reset)
    populate_students_from_json()

def seed_initial_data(force_reset=False):
    conn = get_db_connection()
    cursor = conn.cursor()
    
    if force_reset:
        cursor.execute("DELETE FROM solutions")
        cursor.execute("DELETE FROM problems")
        cursor.execute("DELETE FROM council_members")
        cursor.execute("DELETE FROM users")
        conn.commit()
    
    cursor.execute("SELECT COUNT(*) FROM users")
    if cursor.fetchone()[0] == 0:
        default_users = [
            ('student@school.edu', generate_password_hash('student123'), 'Rohan Sharma', 'Student', 'https://images.unsplash.com/photo-1539571696357-5a69c17a67c6?w=150&auto=format&fit=crop&q=80'),
            ('alex.chen@school.edu', generate_password_hash('council123'), 'Alex Chen', 'Council', 'https://images.unsplash.com/photo-1534528741775-53994a69daeb?w=150&auto=format&fit=crop&q=80'),
            ('elena.rostova@school.edu', generate_password_hash('council123'), 'Elena Rostova', 'Council', 'https://images.unsplash.com/photo-1494790108377-be9c29b29330?w=150&auto=format&fit=crop&q=80'),
            ('teacher.jenkins@school.edu', generate_password_hash('teacher123'), 'Dr. Sarah Jenkins', 'Teacher', 'https://images.unsplash.com/photo-1573496359142-b8d87734a5a2?w=150&auto=format&fit=crop&q=80'),
            ('admin@school.edu', generate_password_hash('admin123'), 'Principal Evans', 'Admin', 'https://images.unsplash.com/photo-1472099645785-5658abf4ff4e?w=150&auto=format&fit=crop&q=80'),
            ('teach@gmail.com', generate_password_hash('csacademy'), 'Faculty Reviewer & Teacher', 'Teacher', 'https://images.unsplash.com/photo-1573496359142-b8d87734a5a2?w=150&auto=format&fit=crop&q=80'),
            ('council@gmail.com', generate_password_hash('csacademy'), 'Student Council Lead', 'Council', 'https://images.unsplash.com/photo-1494790108377-be9c29b29330?w=150&auto=format&fit=crop&q=80'),
            ('erd_s1803155@csacademy.in', generate_password_hash('csacademy'), 'Student Council Representative', 'Council', 'https://images.unsplash.com/photo-1534528741775-53994a69daeb?w=150&auto=format&fit=crop&q=80'),
            ('erd_s1401728@csacademy.in', generate_password_hash('csacademy'), 'Faculty Teacher & Reviewer', 'Teacher', 'https://images.unsplash.com/photo-1573496359142-b8d87734a5a2?w=150&auto=format&fit=crop&q=80')
        ]
        cursor.executemany("INSERT INTO users (email, password_hash, name, role, avatar) VALUES (?, ?, ?, ?, ?)", default_users)
    else:
        cursor.execute("""
            INSERT OR REPLACE INTO users (email, password_hash, name, role, avatar)
            VALUES (?, ?, ?, ?, ?)
        """, ('teach@gmail.com', generate_password_hash('csacademy'), 'Faculty Reviewer & Teacher', 'Teacher', 'https://images.unsplash.com/photo-1573496359142-b8d87734a5a2?w=150&auto=format&fit=crop&q=80'))
        cursor.execute("""
            INSERT OR REPLACE INTO users (email, password_hash, name, role, avatar)
            VALUES (?, ?, ?, ?, ?)
        """, ('council@gmail.com', generate_password_hash('csacademy'), 'Student Council Lead', 'Council', 'https://images.unsplash.com/photo-1494790108377-be9c29b29330?w=150&auto=format&fit=crop&q=80'))
        cursor.execute("""
            INSERT OR REPLACE INTO users (email, password_hash, name, role, avatar)
            VALUES (?, ?, ?, ?, ?)
        """, ('erd_s1803155@csacademy.in', generate_password_hash('csacademy'), 'Student Council Representative', 'Council', 'https://images.unsplash.com/photo-1534528741775-53994a69daeb?w=150&auto=format&fit=crop&q=80'))
        cursor.execute("""
            INSERT OR REPLACE INTO users (email, password_hash, name, role, avatar)
            VALUES (?, ?, ?, ?, ?)
        """, ('erd_s1401728@csacademy.in', generate_password_hash('csacademy'), 'Faculty Teacher & Reviewer', 'Teacher', 'https://images.unsplash.com/photo-1573496359142-b8d87734a5a2?w=150&auto=format&fit=crop&q=80'))

    members = [
        ('alex.chen@school.edu', 'Alex Chen', 'Student Welfare Representative', 'https://images.unsplash.com/photo-1534528741775-53994a69daeb?w=150&auto=format&fit=crop&q=80'),
        ('elena.rostova@school.edu', 'Elena Rostova', 'Campus Infrastructure Lead', 'https://images.unsplash.com/photo-1494790108377-be9c29b29330?w=150&auto=format&fit=crop&q=80'),
        ('teach@gmail.com', 'Faculty & Council Coordinator', 'Council Lead', 'https://images.unsplash.com/photo-1573496359142-b8d87734a5a2?w=150&auto=format&fit=crop&q=80'),
        ('council@gmail.com', 'Student Council Lead', 'Council President', 'https://images.unsplash.com/photo-1494790108377-be9c29b29330?w=150&auto=format&fit=crop&q=80'),
        ('erd_s1803155@csacademy.in', 'Student Council Representative', 'Council Member', 'https://images.unsplash.com/photo-1534528741775-53994a69daeb?w=150&auto=format&fit=crop&q=80')
    ]
    cursor.executemany("INSERT OR IGNORE INTO council_members VALUES (?, ?, ?, ?)", members)

    cursor.execute("SELECT COUNT(*) FROM problems")
    if cursor.fetchone()[0] == 0:
        now = datetime.now()
        
        # Problem 1: RESOLVED (Has Approved Solution with 5 stars)
        p1_created = now - timedelta(days=9)
        p1_deadline = p1_created + timedelta(days=7)
        p1_resolved = now - timedelta(days=1)
        
        cursor.execute("""
            INSERT INTO problems (id, student_name, student_email, category, title, description, created_at, deadline, status, teacher_name, teacher_email, approved_solution_id, teacher_summary, resolved_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            'PRB-1001', 'Rohan Sharma', 'student@school.edu', 'Infrastructure',
            'Water Coolers Leaking on Block B 2nd Floor',
            'The two central water dispensers on Floor 2 have faulty drain valves causing puddles near the chemistry laboratory staircase.',
            p1_created.strftime('%Y-%m-%d %H:%M:%S'),
            p1_deadline.strftime('%Y-%m-%d %H:%M:%S'),
            'RESOLVED', 'Dr. Sarah Jenkins', 'teacher.jenkins@school.edu',
            'SOL-5002',
            'Approved for implementation. Facilities team completed valve replacement and drainage sealing.',
            p1_resolved.strftime('%Y-%m-%d %H:%M:%S')
        ))
        
        cursor.execute("""
            INSERT INTO solutions (id, problem_id, member_name, member_email, member_role, solution_text, submitted_at, teacher_remarks, rating, is_approved)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            'SOL-5001', 'PRB-1001', 'Alex Chen', 'alex.chen@school.edu', 'Student Welfare Representative',
            'Place temporary caution cones and request students to use Floor 1 dispensers until maintenance.',
            (p1_created + timedelta(days=2)).strftime('%Y-%m-%d %H:%M:%S'),
            'Good interim safety measure, but does not provide root cause resolution.', 3, 0
        ))
        
        cursor.execute("""
            INSERT INTO solutions (id, problem_id, member_name, member_email, member_role, solution_text, submitted_at, teacher_remarks, rating, is_approved)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            'SOL-5002', 'PRB-1001', 'Elena Rostova', 'elena.rostova@school.edu', 'Campus Infrastructure Lead',
            '1. Logged emergency maintenance request #402. 2. Arranged temporary 20L carboy dispenser by 9 AM. 3. Replaced valve gaskets by Thursday afternoon.',
            (p1_created + timedelta(days=1)).strftime('%Y-%m-%d %H:%M:%S'),
            'Comprehensive and actionable plan. Directly coordinated with school facilities.', 5, 1
        ))

        # Problem 2: UNDER_REVIEW (Awaiting Teacher Review)
        p2_created = now - timedelta(days=8)
        p2_deadline = p2_created + timedelta(days=7)
        
        cursor.execute("""
            INSERT INTO problems (id, student_name, student_email, category, title, description, created_at, deadline, status, teacher_name, teacher_email)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            'PRB-1002', 'Ananya Verma', 'ananya.v@school.edu', 'Library & Academics',
            'Shortage of Reference Books for Board Examination Prep',
            'The reference section only has 2 copies of the Mathematics Exemplar and physics question sets, leading to long reservation queues.',
            p2_created.strftime('%Y-%m-%d %H:%M:%S'),
            p2_deadline.strftime('%Y-%m-%d %H:%M:%S'),
            'UNDER_REVIEW', 'Dr. Sarah Jenkins', 'teacher.jenkins@school.edu'
        ))
        
        cursor.execute("""
            INSERT INTO solutions (id, problem_id, member_name, member_email, member_role, solution_text, submitted_at, teacher_remarks, rating, is_approved)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            'SOL-5003', 'PRB-1002', 'Elena Rostova', 'elena.rostova@school.edu', 'Campus Infrastructure Lead',
            'Allocate council library emergency budget to purchase 6 additional physical copies and set up a 2-hour daily tablet access kiosk for digital chapters.',
            (p2_created + timedelta(days=2)).strftime('%Y-%m-%d %H:%M:%S'),
            None, 0, 0
        ))
        
        cursor.execute("""
            INSERT INTO solutions (id, problem_id, member_name, member_email, member_role, solution_text, submitted_at, teacher_remarks, rating, is_approved)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            'SOL-5004', 'PRB-1002', 'Alex Chen', 'alex.chen@school.edu', 'Student Welfare Representative',
            'Initiate a Grade 12 senior book donation drive where graduating students lend their reference guides to the library reading room.',
            (p2_created + timedelta(days=3)).strftime('%Y-%m-%d %H:%M:%S'),
            None, 0, 0
        ))

        # Problem 3: OPEN (Active 7-Day Window: created 2 days ago, deadline 5 days in future)
        p3_created = now - timedelta(days=2)
        p3_deadline = now + timedelta(days=5)
        
        cursor.execute("""
            INSERT INTO problems (id, student_name, student_email, category, title, description, created_at, deadline, status, teacher_name, teacher_email)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            'PRB-1003', 'Liam O Connor', 'liam.oc@school.edu', 'Sports & Facilities',
            'Outdoor Basketball Court Floodlights Turn Off Too Early',
            'During tournament training season, practices run until 7:15 PM, but the timer turns floodlights off at 6:00 PM.',
            p3_created.strftime('%Y-%m-%d %H:%M:%S'),
            p3_deadline.strftime('%Y-%m-%d %H:%M:%S'),
            'OPEN', 'Dr. Sarah Jenkins', 'teacher.jenkins@school.edu'
        ))
        
        cursor.execute("""
            INSERT INTO solutions (id, problem_id, member_name, member_email, member_role, solution_text, submitted_at, teacher_remarks, rating, is_approved)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            'SOL-5005', 'PRB-1003', 'Alex Chen', 'alex.chen@school.edu', 'Student Welfare Representative',
            'Coordinate with PE faculty and facilities manager to reprogram the automated relay on Court A to 7:30 PM on weekdays.',
            (p3_created + timedelta(hours=14)).strftime('%Y-%m-%d %H:%M:%S'),
            None, 0, 0
        ))

    conn.commit()
    conn.close()

def populate_students_from_json():
    if not os.path.exists(STUDENTS_JSON_PATH):
        return
    try:
        with open(STUDENTS_JSON_PATH, 'r', encoding='utf-8') as f:
            data = json.load(f)
            students = data.get('students', [])
        
        conn = get_db_connection()
        cursor = conn.cursor()
        
        default_student_pw = generate_password_hash('csacademy')
        for s in students:
            email = s.get('email', '')
            exam_no = s.get('exam_no')
            name = s.get('name', 'Student').title()
            avatar = f"https://ui-avatars.com/api/?name={name.replace(' ', '+')}&background=6366f1&color=fff"
            
            # Upsert into students table
            cursor.execute("""
                INSERT INTO students (exam_no, sno, name, grade, section, class_name, subjects, email, ct_name, act_name)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(exam_no) DO UPDATE SET
                    email=excluded.email,
                    name=excluded.name,
                    class_name=excluded.class_name,
                    subjects=excluded.subjects,
                    ct_name=excluded.ct_name,
                    act_name=excluded.act_name
            """, (
                exam_no, s.get('sno'), s.get('name'), s.get('grade'),
                s.get('section'), s.get('class_name'), json.dumps(s.get('subjects', [])),
                email, s.get('ct_name'), s.get('act_name')
            ))
            
            # Upsert into users table for student auth
            cursor.execute("""
                INSERT OR IGNORE INTO users (email, password_hash, name, role, avatar)
                VALUES (?, ?, ?, 'Student', ?)
            """, (email, default_student_pw, name, avatar))
            
        conn.commit()
        conn.close()
    except Exception as e:
        print('Error populating students:', e)

def get_students(search=None, class_name=None, grade=None):
    conn = get_db_connection()
    cursor = conn.cursor()
    query = "SELECT * FROM students WHERE 1=1"
    params = []
    
    if search:
        query += " AND (name LIKE ? OR exam_no LIKE ? OR email LIKE ?)"
        w = f"%{search}%"
        params.extend([w, w, w])
    if class_name:
        query += " AND class_name = ?"
        params.append(class_name)
    if grade:
        query += " AND grade = ?"
        params.append(grade)
        
    query += " ORDER BY grade ASC, section ASC, sno ASC"
    cursor.execute(query, params)
    rows = cursor.fetchall()
    result = []
    for r in rows:
        d = dict(r)
        try:
            d['subjects'] = json.loads(d['subjects'])
        except Exception:
            d['subjects'] = []
        result.append(d)
    conn.close()
    return result

def get_student_by_exam_no(exam_no):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM students WHERE exam_no = ?", (str(exam_no),))
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None
    d = dict(row)
    try:
        d['subjects'] = json.loads(d['subjects'])
    except Exception:
        d['subjects'] = []
    return d

def get_student_by_identifier(ident):
    if not ident:
        return None
    ident = str(ident).strip()
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # 1. Exact exam_no
    cursor.execute("SELECT * FROM students WHERE exam_no = ?", (ident,))
    row = cursor.fetchone()
    
    # 2. Exact email
    if not row:
        cursor.execute("SELECT * FROM students WHERE LOWER(email) = ?", (ident.lower(),))
        row = cursor.fetchone()
        
    # 3. Check exam_no prefix/suffix if email provided
    if not row and '@' in ident:
        local_part = ident.split('@')[0].lower()
        # Might be 11101@csacademy.in
        cursor.execute("SELECT * FROM students WHERE exam_no = ?", (local_part,))
        row = cursor.fetchone()
        if not row:
            # Might be firstname.lastname.11101@csacademy.in
            parts = local_part.split('.')
            if len(parts) > 1 and parts[-1].isdigit():
                cursor.execute("SELECT * FROM students WHERE exam_no = ?", (parts[-1],))
                row = cursor.fetchone()
                
    # 4. Partial email / legacy school domain match
    if not row:
        clean = ident.split('@')[0].lower()
        cursor.execute("SELECT * FROM students WHERE LOWER(email) LIKE ?", (f"%{clean}%",))
        row = cursor.fetchone()
        
    conn.close()
    if not row:
        return None
    d = dict(row)
    try:
        d['subjects'] = json.loads(d['subjects'])
    except Exception:
        d['subjects'] = []
    return d

def auto_check_deadlines():
    conn = get_db_connection()
    cursor = conn.cursor()
    now_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    
    cursor.execute("SELECT id, title, teacher_email, teacher_name FROM problems WHERE status = 'OPEN' AND deadline <= ?", (now_str,))
    expired = cursor.fetchall()
    
    for row in expired:
        p_id = row['id']
        cursor.execute("UPDATE problems SET status = 'UNDER_REVIEW' WHERE id = ?", (p_id,))
        
    conn.commit()
    conn.close()
    return len(expired)

def get_leaderboard_data():
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute("SELECT * FROM council_members")
    members = [dict(m) for m in cursor.fetchall()]
    
    leaderboard = []
    for m in members:
        email = m['email']
        cursor.execute("SELECT COUNT(*) FROM solutions WHERE member_email = ?", (email,))
        total_solutions = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM solutions WHERE member_email = ? AND is_approved = 1", (email,))
        best_count = cursor.fetchone()[0]
        
        cursor.execute("SELECT COALESCE(SUM(rating), 0) FROM solutions WHERE member_email = ?", (email,))
        sum_rating = cursor.fetchone()[0]
        
        total_stars = sum_rating if sum_rating > 0 else (best_count * 5)
        
        badges = []
        if best_count >= 1:
            badges.append({'name': 'Champion', 'icon': 'fa-trophy'})
        if total_stars >= 5:
            badges.append({'name': '5-Star Planner', 'icon': 'fa-star'})
        if total_solutions >= 2:
            badges.append({'name': 'Active Contributor', 'icon': 'fa-medal'})
            
        leaderboard.append({
            'name': m['name'],
            'email': m['email'],
            'role': m['role'],
            'avatar': m.get('avatar') or 'https://images.unsplash.com/photo-1534528741775-53994a69daeb?w=150&auto=format&fit=crop&q=80',
            'total_solutions': total_solutions,
            'best_count': best_count,
            'total_stars': total_stars,
            'badges': badges
        })
        
    conn.close()
    leaderboard.sort(key=lambda x: (x['total_stars'], x['best_count'], x['total_solutions']), reverse=True)
    return leaderboard

# ==========================================
# CAMPUS VOICE DATABASE & SOLUTION ENGINE
# ==========================================

def init_campus_voice_db(force_reset=False):
    conn = get_campus_voice_db()
    cursor = conn.cursor()
    
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS issues (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticket_id TEXT UNIQUE NOT NULL,
            student_name TEXT,
            student_email TEXT,
            student_id TEXT,
            department TEXT,
            year TEXT,
            is_anonymous INTEGER DEFAULT 0,
            category TEXT NOT NULL,
            urgency TEXT NOT NULL,
            title TEXT NOT NULL,
            location TEXT,
            description TEXT NOT NULL,
            student_suggestion TEXT,
            status TEXT DEFAULT 'Submitted',
            assigned_committee TEXT,
            assigned_to TEXT,
            target_resolution_date TEXT,
            resolved_at TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            source TEXT DEFAULT 'Web Form'
        )
    """)
    
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS solutions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            issue_id INTEGER NOT NULL,
            author_name TEXT NOT NULL,
            author_role TEXT,
            title TEXT NOT NULL,
            action_plan TEXT NOT NULL,
            estimated_cost TEXT,
            target_completion_date TEXT,
            status TEXT DEFAULT 'Proposed',
            is_official_adoption INTEGER DEFAULT 0,
            votes_count INTEGER DEFAULT 1,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (issue_id) REFERENCES issues (id)
        )
    """)
    
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS comments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            issue_id INTEGER NOT NULL,
            author_name TEXT NOT NULL,
            author_role TEXT,
            comment_text TEXT NOT NULL,
            is_internal INTEGER DEFAULT 0,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (issue_id) REFERENCES issues (id)
        )
    """)
    
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS activity_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            issue_id INTEGER NOT NULL,
            action_type TEXT NOT NULL,
            description TEXT NOT NULL,
            actor_name TEXT NOT NULL,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (issue_id) REFERENCES issues (id)
        )
    """)
    
    conn.commit()
    
    cursor.execute("SELECT COUNT(*) FROM issues")
    count = cursor.fetchone()[0]
    
    if count == 0:
        seed_campus_voice_data(conn)
        
    conn.close()

def seed_campus_voice_data(conn):
    cursor = conn.cursor()
    sample_issues = [
        (1, 'CV-2026-0001', 'Aarav Sharma', 'aarav.s@campus.edu', 'CS-2024-089', 'Computer Science', '3rd Year', 0,
         'Facilities & Infrastructure', 'High', 'Central Library 3rd Floor AC Malfunctioning & Overheating',
         'Central Library, 3rd Floor Quiet Study Wing',
         'The central air conditioning units on the 3rd floor study section have been blowing warm air for the past 5 days. With mid-term exams approaching, over 80 students study there daily and the room temperature gets stifling in the afternoon.',
         'Deploy portable floor fans immediately as a temporary measure while facilities maintenance repairs the condenser unit.',
         'In Progress', 'Infrastructure & Campus Welfare', 'Rohan Mehta (Council President)', '2026-09-15', None,
         '2026-09-08 14:30:00', '2026-09-10 11:20:00', 'Google Form'),
        
        (2, 'CV-2026-0002', 'Anonymous', '', '', 'Electrical Engineering', '2nd Year', 1,
         'Hostel & Living', 'Critical', 'Wi-Fi Access Points dropping connection repeatedly in Block B Boys Hostel',
         'Hostel Block B, 2nd & 3rd Wings',
         'Internet disconnects every 10-15 minutes, particularly between 7 PM and midnight when students need it for online assignment submissions and lab reports. Cellular reception is also weak inside the rooms.',
         'Upgrade the dual-band access points or increase bandwidth allocation for Hostel B router switch.',
         'In Progress', 'IT & Technical Support', 'Priya Nair (Tech Secretary)', '2026-09-18', None,
         '2026-09-09 19:15:00', '2026-09-12 10:25:51', 'Google Form'),
        
        (3, 'CV-2026-0003', 'Divya Patel', 'divya.p@campus.edu', 'ME-2023-042', 'Mechanical Engineering', '4th Year', 0,
         'Cafeteria & Dining', 'Medium', 'Need healthier dietary and vegetarian meal options in North Campus Canteen',
         'North Campus Food Court',
         'The current menu predominantly has deep-fried fast food snacks. Many hostellers with dietary restrictions or health goals struggle to find affordable fresh salads, fresh fruits, or nutritious steamed meal choices.',
         'Introduce a dedicated healthy salad bar / combo meal subscription partner in the canteen.',
         'Under Review', 'Food & Health Services', 'Ananya Sen (Welfare Secretary)', '2026-09-25', None,
         '2026-09-10 12:00:00', '2026-09-10 15:30:00', 'Web Form'),
        
        (4, 'CV-2026-0004', 'Karan Verma', 'karan.v@campus.edu', 'BT-2025-110', 'Biotechnology', '1st Year', 0,
         'Transportation & Parking', 'Medium', 'Evening Campus Shuttle Bus Schedule Frequency to Metro Station',
         'Main Campus Gate 2 Bus Stop',
         'Day scholars finishing late lab sessions at 6:30 PM often find that the campus shuttle bus only runs once an hour after 6:00 PM, resulting in overcrowding and missed connections at the metro station.',
         'Add two additional shuttle runs between 6:30 PM and 7:30 PM during weekday lab days.',
         'Submitted', 'General Council', None, None, None,
         '2026-09-11 18:40:00', '2026-09-11 18:40:00', 'Google Form'),
        
        (5, 'CV-2026-0005', 'Siddharth Rao', 'siddharth.r@campus.edu', 'EC-2024-015', 'Electronics & Communication', '3rd Year', 0,
         'Academics & Labs', 'Low', 'Digital Multimeters in VLSI Lab Bench 4-6 need calibration',
         'Academic Block 3, Room 304 (VLSI Design Lab)',
         'Three bench multimeters show erratic voltage readouts varying by ~0.4V, causing test benches to fail circuit validations during lab practicums.',
         'Schedule recalibration or replace with backup units from equipment storage.',
         'Resolved', 'Academic Affairs', 'Vikram Joshi (Academic Sec)', '2026-09-11', '2026-09-11 14:00:00',
         '2026-09-07 09:30:00', '2026-09-11 14:00:00', 'Web Form')
    ]
    
    cursor.executemany("""
        INSERT OR REPLACE INTO issues (id, ticket_id, student_name, student_email, student_id, department, year, is_anonymous, category, urgency, title, location, description, student_suggestion, status, assigned_committee, assigned_to, target_resolution_date, resolved_at, created_at, updated_at, source)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, sample_issues)
    
    sample_solutions = [
        (1, 1, 'Rohan Mehta', 'President, Student Council', 'Two-Phase HVAC Repair & Temporary Cooling Provision',
         '1. Met with Campus Estate & Maintenance Office. Maintenance contractor scheduled for condenser refrigerant recharge on Sept 14.\n2. In the interim, Council has requisitioned 4 heavy-duty pedestal fans from the auditorium store, placed in 3rd-floor study wing.\n3. Daily temperature checks will be logged by library rep.',
         '$150 (Covered by Campus Estate Dept)', '2026-09-15', 'In Progress', 1, 8,
         '2026-09-09 10:00:00', '2026-09-10 11:20:00'),
        
        (2, 2, 'Priya Nair', 'Tech Secretary', 'Network Channel Optimization & Additional Access Point Deployment',
         '1. IT Dept packet inspection discovered channel interference between Block B & C routers on 2.4GHz band.\n2. IT will re-configure channels to 5GHz priority and replace 2 damaged patch cables in the wiring closet.\n3. Proposal submitted to Warden for 2 new Wi-Fi 6 repeaters in the central hallway.',
         '$200 (IT Budget Request)', '2026-09-18', 'Approved', 0, 12,
         '2026-09-11 15:00:00', '2026-09-11 16:45:00'),
        
        (3, 5, 'Vikram Joshi', 'Academic Secretary', 'Bench Calibration & Lab Assistant Standard Operating Check',
         'All multimeters calibrated by lab technician Mr. Deshmukh. Standard test calibration procedure documented for weekly TA checks.',
         '$0 (Internal Lab Maintenance)', '2026-09-11', 'Implemented', 1, 5,
         '2026-09-08 14:00:00', '2026-09-11 14:00:00')
    ]
    
    cursor.executemany("""
        INSERT OR REPLACE INTO solutions (id, issue_id, author_name, author_role, title, action_plan, estimated_cost, target_completion_date, status, is_official_adoption, votes_count, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, sample_solutions)
    
    conn.commit()

def get_all_issues():
    conn = get_campus_voice_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM issues ORDER BY id ASC")
    rows = cursor.fetchall()
    issues = [dict(r) for r in rows]
    conn.close()
    return issues

def get_issue_by_ticket_id(ticket_id):
    conn = get_campus_voice_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM issues WHERE ticket_id = ?", (ticket_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        return None
    issue = dict(row)
    cursor.execute("SELECT * FROM solutions WHERE issue_id = ? ORDER BY is_official_adoption DESC, id DESC", (issue['id'],))
    issue['solutions'] = [dict(s) for s in cursor.fetchall()]
    cursor.execute("SELECT * FROM comments WHERE issue_id = ? ORDER BY created_at ASC", (issue['id'],))
    issue['comments'] = [dict(c) for c in cursor.fetchall()]
    cursor.execute("SELECT * FROM activity_log WHERE issue_id = ? ORDER BY timestamp DESC", (issue['id'],))
    issue['activity_log'] = [dict(a) for a in cursor.fetchall()]
    conn.close()
    return issue

def get_issue_by_id(issue_id):
    conn = get_campus_voice_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM issues WHERE id = ?", (issue_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        return None
    issue = dict(row)
    cursor.execute("SELECT * FROM solutions WHERE issue_id = ? ORDER BY is_official_adoption DESC, id DESC", (issue['id'],))
    issue['solutions'] = [dict(s) for s in cursor.fetchall()]
    cursor.execute("SELECT * FROM comments WHERE issue_id = ? ORDER BY created_at ASC", (issue['id'],))
    issue['comments'] = [dict(c) for c in cursor.fetchall()]
    cursor.execute("SELECT * FROM activity_log WHERE issue_id = ? ORDER BY timestamp DESC", (issue['id'],))
    issue['activity_log'] = [dict(a) for a in cursor.fetchall()]
    conn.close()
    return issue

def create_issue(data):
    conn = get_campus_voice_db()
    cursor = conn.cursor()
    
    cursor.execute("SELECT id FROM issues ORDER BY id DESC LIMIT 1")
    last_row = cursor.fetchone()
    next_id = (last_row[0] + 1) if last_row else 1
    ticket_id = f"CV-2026-{next_id:04d}"
    
    now_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    
    student_name = data.get('student_name', 'Anonymous')
    student_email = data.get('student_email', '')
    student_id = data.get('student_id', '')
    department = data.get('department', 'General')
    year = data.get('year', 'Unspecified')
    is_anonymous = 1 if data.get('is_anonymous') else 0
    category = data.get('category', 'General Facilities')
    urgency = data.get('urgency', 'Medium')
    title = data.get('title', 'Untitled Issue').strip()
    location = data.get('location', '')
    description = data.get('description', '').strip()
    student_suggestion = data.get('student_suggestion', '')
    source = data.get('source', 'Web Form')
    
    cursor.execute("""
        INSERT INTO issues (ticket_id, student_name, student_email, student_id, department, year, is_anonymous, category, urgency, title, location, description, student_suggestion, status, created_at, updated_at, source)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Submitted', ?, ?, ?)
    """, (ticket_id, student_name, student_email, student_id, department, year, is_anonymous, category, urgency, title, location, description, student_suggestion, now_str, now_str, source))
    
    issue_id = cursor.lastrowid
    
    cursor.execute("""
        INSERT INTO activity_log (issue_id, action_type, description, actor_name, timestamp)
        VALUES (?, 'Issue Created', ?, ?, ?)
    """, (issue_id, f"Issue reported via {source}", student_name if not is_anonymous else 'Anonymous Student', now_str))
    
    conn.commit()
    conn.close()
    return ticket_id

def add_solution(issue_id, sol_data):
    conn = get_campus_voice_db()
    cursor = conn.cursor()
    now_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    author_name = sol_data.get('author_name', 'Council Member')
    author_role = sol_data.get('author_role', 'Representative')
    title = sol_data.get('title', '')
    action_plan = sol_data.get('action_plan', '')
    estimated_cost = sol_data.get('estimated_cost', '')
    target_date = sol_data.get('target_completion_date', '')
    
    cursor.execute("""
        INSERT INTO solutions (issue_id, author_name, author_role, title, action_plan, estimated_cost, target_completion_date, status, is_official_adoption, votes_count, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, 'Proposed', 0, 1, ?, ?)
    """, (issue_id, author_name, author_role, title, action_plan, estimated_cost, target_date, now_str, now_str))
    sol_id = cursor.lastrowid
    
    cursor.execute("""
        INSERT INTO activity_log (issue_id, action_type, description, actor_name, timestamp)
        VALUES (?, 'Solution Proposed', ?, ?, ?)
    """, (issue_id, f"Proposed action plan: {title}", author_name, now_str))
    
    conn.commit()
    conn.close()
    return sol_id

def vote_solution(sol_id):
    conn = get_campus_voice_db()
    cursor = conn.cursor()
    now_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    cursor.execute("UPDATE solutions SET votes_count = votes_count + 1, updated_at = ? WHERE id = ?", (now_str, sol_id))
    cursor.execute("SELECT votes_count, issue_id, title FROM solutions WHERE id = ?", (sol_id,))
    row = cursor.fetchone()
    votes = row['votes_count'] if row else 0
    if row:
        cursor.execute("""
            INSERT INTO activity_log (issue_id, action_type, description, actor_name, timestamp)
            VALUES (?, 'Solution Upvoted', ?, 'Council Member', ?)
        """, (row['issue_id'], f"Upvoted solution #{sol_id} ({row['title']}) to {votes} votes", now_str))
    conn.commit()
    conn.close()
    return votes

def adopt_solution(sol_id, issue_id, actor_name='Council President'):
    conn = get_campus_voice_db()
    cursor = conn.cursor()
    now_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    cursor.execute("UPDATE solutions SET is_official_adoption = 0 WHERE issue_id = ?", (issue_id,))
    cursor.execute("UPDATE solutions SET is_official_adoption = 1, status = 'Approved', updated_at = ? WHERE id = ?", (now_str, sol_id))
    cursor.execute("UPDATE issues SET status = 'In Progress', updated_at = ? WHERE id = ?", (now_str, issue_id))
    cursor.execute("""
        INSERT INTO activity_log (issue_id, action_type, description, actor_name, timestamp)
        VALUES (?, 'Solution Adopted', 'Adopted solution as Council Official Action Plan', ?, ?)
    """, (issue_id, actor_name, now_str))
    conn.commit()
    conn.close()
    return True

def update_issue_status(issue_id, status, actor_name='Student Council'):
    conn = get_campus_voice_db()
    cursor = conn.cursor()
    now_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    resolved_at = now_str if status == 'Resolved' else None
    cursor.execute("UPDATE issues SET status = ?, resolved_at = COALESCE(?, resolved_at), updated_at = ? WHERE id = ?", (status, resolved_at, now_str, issue_id))
    cursor.execute("""
        INSERT INTO activity_log (issue_id, action_type, description, actor_name, timestamp)
        VALUES (?, 'Status Updated', ?, ?, ?)
    """, (issue_id, f"Issue status updated to {status}", actor_name, now_str))
    conn.commit()
    conn.close()
    return True

def get_issue_stats():
    conn = get_campus_voice_db()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM issues")
    total = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM issues WHERE status = 'Submitted'")
    submitted = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM issues WHERE status = 'Under Review'")
    under_review = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM issues WHERE status = 'In Progress'")
    in_progress = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM issues WHERE status = 'Resolved'")
    resolved = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM issues WHERE status = 'Solution Formulated'")
    solution_formulated = cursor.fetchone()[0]
    
    cursor.execute("SELECT category, COUNT(*) as count FROM issues GROUP BY category ORDER BY count DESC")
    categories = [{'category': r['category'], 'count': r['count']} for r in cursor.fetchall()]
    
    cursor.execute("SELECT urgency, COUNT(*) as count FROM issues GROUP BY urgency")
    urgencies = [{'urgency': r['urgency'], 'count': r['count']} for r in cursor.fetchall()]
    
    conn.close()
    return {
        'total': total,
        'submitted': submitted,
        'under_review': under_review,
        'in_progress': in_progress,
        'resolved': resolved,
        'solution_formulated': solution_formulated,
        'categories': categories,
        'urgencies': urgencies
    }
