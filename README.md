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
