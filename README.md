# Campus Issue Resolution Portal

An institutional governance web platform connecting students, the student council, and faculty oversight to submit, deliberate, and resolve campus grievances.

---

## 🌟 Key Features

1. **Role-Based Workspaces**:
   - **Students (`/student`)**: Report campus grievances, track status in real-time, and view approved solutions.
   - **Student Council (`/council`)**: Deliberate during active 7-day windows and submit structured action plans.
   - **Faculty Teacher Review (`/teacher`)**: Evaluate council proposals with 1–5 star ratings, add guidance remarks, and publish the Official Administrative Directive to resolve tickets.
   - **Campus Status Board (`/`)**: Public live dashboard showing active grievances, deliberation countdowns, and resolved issues.

2. **Authentication**:
   - **Google OAuth 2.0 (Sign in with Google)**: Integrated with Google Identity Services.
   - **School Email & Exam Number**: Accepts student credentials (e.g., `11101@csacademy.in`, `11102`).
   - **Institutional Role Mapping**:
     - `erd_s1803155@csacademy.in` &rarr; **Student Council** (routes to `/council`)
     - `erd_s1401728@csacademy.in` &rarr; **Teacher / Faculty Reviewer** (routes to `/teacher`)
     - Default password for all accounts: `csacademy`

3. **Faculty Oversight & Directive System**:
   - 3 top navigation tabs: **Action Required (Review Queue)**, **Active Student Grievances**, and **Resolution Archive**.
   - 1-click star ratings (1–5 ★), quick praise tags, and 1-click administrative decree templates.
   - Strict security separation preventing council accounts from issuing teacher directives (HTTP 403).

---

## 🚀 Quick Start

### 1. Install Dependencies
```bash
pip install -r requirements.txt
```

### 2. Start the Server
```bash
python app.py
```
- **Local Access**: Open `http://127.0.0.1:5000`
- **Any Device on Same Wi-Fi**: Open `http://<YOUR-IP>:5000` (e.g. `http://192.168.1.152:5000`)
- **Any Device Anywhere (Public Link)**: Run `start_tunnel.bat` to get an instant public HTTPS URL.

### 3. Run Automated Tests
```bash
python -m pytest -v
```


---

## 👥 Demo Accounts

| Role | Email / ID | Password | Access Portal |
| :--- | :--- | :--- | :--- |
| **Faculty Teacher** | `erd_s1401728@csacademy.in` | `csacademy` | `/teacher` |
| **Student Council** | `erd_s1803155@csacademy.in` | `csacademy` | `/council` |
| **Student (Email)** | `11101@csacademy.in` | `csacademy` | `/student` |
| **Student (Exam No)** | `11102` | `csacademy` | `/student` |


---

## RIPPLE PRD v2.0 workflow (new)

The `feat/ripple-prd-v2` branch adds a separate RIPPLE v2 workflow at `/ripple` and a canonical SQLite schema in `ripple_v2.py`. The existing Campus Voice tables and legacy portals are left intact.

### Core lifecycle implemented

- Authenticated Student intake with required structured fields, PUBLIC/PRIVATE visibility, server-generated UTC timestamps, immutable `RPL-YYYY-NNNNNN` identifiers, and an exact 168-hour proposal deadline.
- Council and Teacher proposals with department-scoped role assignments, required title/approach/cost/timeline/resources, and server-side rejection at or after the deadline.
- Idempotent deadline closure on application requests, HOD shortlisting with `min(N, max(2, ceil(0.20 × N)))`, exact quota enforcement, and mandatory per-selection rationale.
- Zero-proposal HOD recommendation path. An extension request is blocked until institutional policy OD-05 is approved.
- Higher Authority → Principal → conditional Executive Director review, with mandatory rationale and role/state guards.
- Implementation task state transitions, evidence metadata with SHA-256 digest, independent Verifier PASS/FAIL, and resolution only after PASS.
- Append-only approval/admin audit tables, role/scope checks, notifications, and private reporter identity redaction.

### Access and setup

1. Install the existing dependencies and start the Flask app as described above.
2. Sign in using the existing institutional login.
3. Open `/ripple`.
4. The legacy Student and Admin roles are mapped to RIPPLE STUDENT and SYS_ADMIN. Council/Teacher and the additional governance roles must receive explicit department-scoped assignments through `POST /api/ripple/admin/role-assignments` by an authorized SYS_ADMIN.
5. Create departments through `POST /api/ripple/admin/departments`. Every administrative configuration request requires an institutional authorization reference and an audit reason.

### Institutional decisions still intentionally gated

The PRD marks OD-01 through OD-08 as requiring institutional sign-off. RIPPLE therefore defaults to hiding private reporter identity, does not implement break-glass unmasking, does not grant zero-proposal extensions, and does not invent a Verifier policy. Campus Voice migration remains discovery-only. These policy choices must be approved before enabling the corresponding production behaviour.

### Important deployment note

This branch is an engineering baseline, not a production security certification. Evidence endpoints currently record storage URI and digest metadata; connect an approved object-storage uploader, MIME allowlist, antivirus scanning, EXIF stripping, TLS/secrets management, institutional SSO, scheduled worker, and automated security/UAT suites before production use. The request-triggered deadline closer is idempotent, but production should also run it as a scheduled background job.
