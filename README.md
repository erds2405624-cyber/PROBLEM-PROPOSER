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

This branch is an engineering baseline, not a production security certification. Evidence endpoints currently record storage URI and digest metadata; connect an approved object-storage uploader, MIME allowlist, antivirus scanning, EXIF stripping, TLS/secrets management, institutional SSO, scheduled worker, and automated security/UAT suites before production use. An APScheduler job runs the idempotent deadline closer and 48h/24h reminder worker every minute in the deployed web process. At larger scale, move this to a dedicated durable worker backed by PostgreSQL.


## Deploy RIPPLE through GitHub

The repository includes a Render Blueprint in `render.yaml`. GitHub stores the source and CI runs the automated checks; Render runs the Flask server because GitHub Pages cannot host a Python/Flask backend.

1. Push/merge the branch to the GitHub branch you want to deploy.
2. In Render, choose **New → Blueprint**, connect this GitHub repository, and select the branch containing `render.yaml`.
3. Review the Blueprint and create the service. The configuration uses Gunicorn, a health check at `/health`, and a persistent disk mounted at `/var/data` for the SQLite databases.
4. Keep the generated `SECRET_KEY` private. Configure `GOOGLE_CLIENT_ID` and the matching Google OAuth authorized origin/redirect settings in Render if Google sign-in is enabled.
5. After the first deploy, open the Render service URL and sign in through the existing portal, then visit `/ripple`.

**Important hosting note:** the included persistent disk uses Render's Starter service plan. A free ephemeral instance is not suitable for this SQLite-backed app because its local files can be discarded on restart/redeploy. For institutional production, move the canonical RIPPLE schema to PostgreSQL, configure encrypted object storage for evidence, add malware/MIME scanning, institutional SSO, SMTP delivery, a scheduled deadline worker, backups, and complete security/UAT sign-off. Do not use the metadata-only evidence form as a real file-upload service.

GitHub Actions runs Python compilation and the pytest suite on pushes to `main` / `feat/ripple-prd-v2` and on pull requests targeting `main`.
