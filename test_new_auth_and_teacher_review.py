import unittest
import json
from app import app
from database import init_db, get_db_connection

class NewAuthAndTeacherReviewTestCase(unittest.TestCase):
    def setUp(self):
        app.config['TESTING'] = True
        self.client = app.test_client()
        init_db()

    def test_teach_gmail_login_and_access(self):
        # 1. Login with teach@gmail.com and password csacademy
        res = self.client.post('/api/auth/login', json={
            'email': 'teach@gmail.com',
            'password': 'csacademy'
        })
        self.assertEqual(res.status_code, 200)
        data = json.loads(res.data)
        self.assertTrue(data['success'])
        self.assertEqual(data['user']['email'], 'teach@gmail.com')
        self.assertEqual(data['user']['role'], 'Teacher')
        self.assertEqual(data['redirect_url'], '/teacher')

        # 2. Can access Teacher Review Hub (/teacher)
        self.assertEqual(self.client.get('/teacher').status_code, 200)

        # 3. Can access Council Solution Proposer (/council) via dual access
        self.assertEqual(self.client.get('/council').status_code, 200)

    def test_council_gmail_login(self):
        # Login with council@gmail.com and password csacademy
        res = self.client.post('/api/auth/login', json={
            'email': 'council@gmail.com',
            'password': 'csacademy'
        })
        self.assertEqual(res.status_code, 200)
        data = json.loads(res.data)
        self.assertTrue(data['success'])
        self.assertEqual(data['user']['email'], 'council@gmail.com')
        self.assertEqual(data['user']['role'], 'Council')
        self.assertEqual(data['redirect_url'], '/council')

    def test_student_login_via_email(self):
        # Login with student email: 11101@csacademy.in with password csacademy
        res = self.client.post('/api/auth/login', json={
            'email': '11101@csacademy.in',
            'password': 'csacademy'
        })
        self.assertEqual(res.status_code, 200)
        data = json.loads(res.data)
        self.assertTrue(data['success'])
        self.assertEqual(data['user']['role'], 'Student')
        self.assertEqual(data['redirect_url'], '/student')

        # Full email format: aadhitya.a.11101@csacademy.in
        res2 = self.client.post('/api/auth/login', json={
            'email': 'aadhitya.a.11101@csacademy.in',
            'password': 'csacademy'
        })
        self.assertEqual(res2.status_code, 200)
        data2 = json.loads(res2.data)
        self.assertTrue(data2['success'])
        self.assertEqual(data2['user']['role'], 'Student')

    def test_student_login_via_exam_no(self):
        # Login directly with Exam No 11102
        res = self.client.post('/api/auth/login', json={
            'email': '11102',
            'password': 'csacademy'
        })
        self.assertEqual(res.status_code, 200)
        data = json.loads(res.data)
        self.assertTrue(data['success'])
        self.assertEqual(data['user']['role'], 'Student')
        self.assertIn('ADHITHYAA', data['user']['name'].upper())

    def test_teacher_review_with_star_ratings(self):
        # Login as teach@gmail.com
        login_res = self.client.post('/api/auth/login', json={
            'email': 'teach@gmail.com',
            'password': 'csacademy'
        })
        self.assertEqual(login_res.status_code, 200)

        # Review PRB-1002 with ratings and remarks
        review_payload = {
            'approved_solution_id': 'SOL-5003',
            'teacher_summary': 'Approved immediate procurement and digital kiosk.',
            'reviews': {
                'SOL-5003': {'rating': 5, 'remarks': 'Outstanding proposal, rapid execution.'},
                'SOL-5004': {'rating': 4, 'remarks': 'Great donation drive support.'}
            }
        }
        rev_res = self.client.post('/api/problems/PRB-1002/review', json=review_payload)
        self.assertEqual(rev_res.status_code, 200)
        data = json.loads(rev_res.data)
        self.assertTrue(data['success'])

        # Verify in problems API
        prob_res = self.client.get('/api/problems')
        probs = json.loads(prob_res.data)
        p1002 = next(p for p in probs if p['id'] == 'PRB-1002')
        self.assertEqual(p1002['status'], 'RESOLVED')
        self.assertEqual(p1002['approved_solution_id'], 'SOL-5003')
        self.assertEqual(p1002['best_solution']['rating'], 5)

    def test_council_cannot_access_teacher_portal_or_publish_directive(self):
        # 1. Login as council@gmail.com
        login_res = self.client.post('/api/auth/login', json={
            'email': 'council@gmail.com',
            'password': 'csacademy'
        })
        self.assertEqual(login_res.status_code, 200)

        # 2. Accessing /teacher must return 403 Forbidden
        teacher_page_res = self.client.get('/teacher')
        self.assertEqual(teacher_page_res.status_code, 403)

        # 3. Attempting to publish a teacher review directive must return 403 Forbidden
        review_payload = {
            'approved_solution_id': 'SOL-5001',
            'teacher_summary': 'Council attempting to publish directive - must be blocked!'
        }
        api_rev_res = self.client.post('/api/problems/PRB-1001/review', json=review_payload)
        self.assertEqual(api_rev_res.status_code, 403)

    def test_student_issue_reporting_records_student_info(self):
        # 1. Login as student
        login_res = self.client.post('/api/auth/login', json={
            'email': '11101@csacademy.in',
            'password': 'csacademy'
        })
        self.assertEqual(login_res.status_code, 200)

        # 2. Report a new issue
        create_res = self.client.post('/api/problems', json={
            'title': 'Broken Air Conditioner in Physics Lab',
            'category': 'Infrastructure & Maintenance',
            'description': 'The main AC unit is leaking water and not cooling during afternoon practicals.',
            'student_name': 'Aadhitya A',
            'student_email': '11101@csacademy.in'
        })
        self.assertEqual(create_res.status_code, 201)
        data = json.loads(create_res.data)
        self.assertTrue(data['success'])
        new_id = data['problem_id']
        self.assertTrue(new_id.startswith('PRB-'))

        # 3. Verify in problems API
        prob_res = self.client.get(f'/api/problems?search=Physics+Lab')
        probs = json.loads(prob_res.data)
        self.assertTrue(len(probs) >= 1)
        created_prob = next(p for p in probs if p['id'] == new_id)
        self.assertEqual(created_prob['student_name'], 'Aadhitya A')
        self.assertEqual(created_prob['student_email'], '11101@csacademy.in')
        self.assertEqual(created_prob['status'], 'OPEN')

    def test_csacademy_custom_accounts_login(self):
        # 1. Login with erd_s1803155@csacademy.in -> Council
        c_res = self.client.post('/api/auth/login', json={
            'email': 'erd_s1803155@csacademy.in',
            'password': 'csacademy'
        })
        self.assertEqual(c_res.status_code, 200)
        c_data = json.loads(c_res.data)
        self.assertTrue(c_data['success'])
        self.assertEqual(c_data['user']['role'], 'Council')
        self.assertEqual(c_data['redirect_url'], '/council')
        self.assertEqual(self.client.get('/council').status_code, 200)
        self.assertEqual(self.client.get('/teacher').status_code, 403)

        # 2. Login with erd_s1401728@csacademy.in -> Teacher
        t_res = self.client.post('/api/auth/login', json={
            'email': 'erd_s1401728@csacademy.in',
            'password': 'csacademy'
        })
        self.assertEqual(t_res.status_code, 200)
        t_data = json.loads(t_res.data)
        self.assertTrue(t_data['success'])
        self.assertEqual(t_data['user']['role'], 'Teacher')
        self.assertEqual(t_data['redirect_url'], '/teacher')
        self.assertEqual(self.client.get('/teacher').status_code, 200)

if __name__ == '__main__':
    unittest.main()
