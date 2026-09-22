import unittest
import json
from app import app
from database import init_db

class MultiPortalTestCase(unittest.TestCase):
    def setUp(self):
        app.config['TESTING'] = True
        self.client = app.test_client()
        init_db()

    def auth_user(self, email, password):
        return self.client.post('/api/auth/login', json={'email': email, 'password': password})

    def test_student_flow(self):
        # 1. Student login
        login_res = self.auth_user('student@school.edu', 'student123')
        self.assertEqual(login_res.status_code, 200)

        # 2. Student CAN access Problem Proposer (/student) and Status Board (/)
        self.assertEqual(self.client.get('/student').status_code, 200)
        self.assertEqual(self.client.get('/').status_code, 200)

        # 3. Student CANNOT access Council Solution Proposer or Teacher Review Hub
        self.assertEqual(self.client.get('/council').status_code, 403)
        self.assertEqual(self.client.get('/teacher').status_code, 403)

        # 4. Student reports problem
        prob_res = self.client.post('/api/problems', json={
            'title': 'Library WiFi Deadzone on 3rd Floor',
            'category': 'Library & Academics',
            'description': 'Laptops lose signal near study carrels 12 to 24.'
        })
        self.assertEqual(prob_res.status_code, 201)

    def test_council_flow(self):
        # 1. Council member login
        login_res = self.auth_user('elena.rostova@school.edu', 'council123')
        self.assertEqual(login_res.status_code, 200)

        # 2. Council CAN access Solution Proposer (/council) and Status Board (/)
        self.assertEqual(self.client.get('/council').status_code, 200)
        self.assertEqual(self.client.get('/').status_code, 200)

        # 3. Council CANNOT access Problem Proposer (/student) or Faculty Review Hub (/teacher)
        self.assertEqual(self.client.get('/student').status_code, 403)
        self.assertEqual(self.client.get('/teacher').status_code, 403)

        # 4. Council submits action plan on active problem
        sol_res = self.client.post('/api/problems/PRB-1003/solutions', json={
            'solution_text': 'Requested facilities coordinator to adjust timer relay.'
        })
        self.assertEqual(sol_res.status_code, 201)

    def test_teacher_and_admin_flow(self):
        # 1. Teacher login
        login_res = self.auth_user('teacher.jenkins@school.edu', 'teacher123')
        self.assertEqual(login_res.status_code, 200)

        # 2. Teacher CAN access Faculty Review Hub (/teacher) and Status Board (/)
        self.assertEqual(self.client.get('/teacher').status_code, 200)
        self.assertEqual(self.client.get('/').status_code, 200)

        # 3. Teacher CANNOT access Student Portal or Council Portal directly
        self.assertEqual(self.client.get('/student').status_code, 403)
        self.assertEqual(self.client.get('/council').status_code, 403)

        # 4. Teacher evaluates PRB-1002
        rev_res = self.client.post('/api/problems/PRB-1002/review', json={
            'approved_solution_id': 'SOL-5003',
            'teacher_summary': 'Approved digital kiosk setup and physical book order.',
            'reviews': {
                'SOL-5003': {'remarks': 'Actionable and immediately beneficial.'},
                'SOL-5004': {'remarks': 'Good supplemental peer initiative.'}
            }
        })
        self.assertEqual(rev_res.status_code, 200)

        # 5. Admin login: Can see all windows
        self.auth_user('admin@school.edu', 'admin123')
        for path in ['/', '/student', '/council', '/teacher']:
            self.assertEqual(self.client.get(path).status_code, 200)

if __name__ == '__main__':
    unittest.main()
