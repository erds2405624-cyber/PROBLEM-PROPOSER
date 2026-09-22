import unittest
import json
from app import app
from database import init_db

class AuthAndReviewTestCase(unittest.TestCase):
    def setUp(self):
        app.config['TESTING'] = True
        self.client = app.test_client()
        init_db()

    def login_user(self, email, password):
        return self.client.post('/api/auth/login', json={'email': email, 'password': password})

    def test_unauthenticated_access_denied(self):
        res = self.client.post('/api/problems/PRB-1003/solutions', json={'solution_text': 'Test'})
        self.assertEqual(res.status_code, 401)

    def test_student_cannot_review(self):
        self.login_user('student@school.edu', 'student123')
        res = self.client.post('/api/problems/PRB-1002/review', json={
            'reviews': {'SOL-5003': {'rating': 5, 'remarks': 'Great'}},
            'best_solution_id': 'SOL-5003'
        })
        self.assertEqual(res.status_code, 403)

    def test_teacher_can_review_and_resolve(self):
        login_res = self.login_user('teacher.jenkins@school.edu', 'teacher123')
        self.assertEqual(login_res.status_code, 200)

        res = self.client.post('/api/problems/PRB-1002/review', json={
            'reviews': {
                'SOL-5003': {'rating': 5, 'remarks': 'Digital kiosk + extra physical copies is ideal!'},
                'SOL-5004': {'rating': 4, 'remarks': 'Great peer drive.'}
            },
            'best_solution_id': 'SOL-5003',
            'general_remarks': 'Approved budget allocation for digital kiosk.'
        })
        self.assertEqual(res.status_code, 200)
        data = json.loads(res.data)
        self.assertTrue(data['success'])

        prob_res = self.client.get('/api/problems')
        probs = json.loads(prob_res.data)
        p = next(x for x in probs if x['id'] == 'PRB-1002')
        self.assertEqual(p['status'], 'RESOLVED')
        self.assertEqual(p['best_solution_id'], 'SOL-5003')
        self.assertEqual(p['best_solution']['rating'], 5)

if __name__ == '__main__':
    unittest.main()
