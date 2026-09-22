import unittest
import json
from app import app
from database import init_db

class CouncilPortalTestCase(unittest.TestCase):
    def setUp(self):
        app.config['TESTING'] = True
        self.client = app.test_client()
        init_db()

    def test_get_problems(self):
        res = self.client.get('/api/problems')
        self.assertEqual(res.status_code, 200)
        data = json.loads(res.data)
        self.assertIsInstance(data, list)
        self.assertGreater(len(data), 0)

    def test_create_problem_and_deadline(self):
        payload = {
            "title": "Broken Chemistry Lab Sink",
            "description": "Sink tap is loose and leaking onto the electrical bench.",
            "category": "Infrastructure",
            "student_name": "Dev K. (Grade 11)",
            "student_email": "dev.k@student.edu"
        }
        res = self.client.post('/api/problems', json=payload)
        self.assertEqual(res.status_code, 201)
        data = json.loads(res.data)
        self.assertTrue(data['success'])
        self.assertIn('PRB-', data['problem_id'])

    def test_submit_solution_within_window(self):
        res = self.client.post('/api/problems', json={
            "title": "Test Issue", "description": "Need repair", "category": "General"
        })
        p_id = json.loads(res.data)['problem_id']

        sol_res = self.client.post(f'/api/problems/{p_id}/solutions', json={
            "member_name": "Marcus Vance",
            "member_email": "marcus.vance@school.edu",
            "member_role": "Academics Rep",
            "solution_text": "Dispatching facilities ticket and purchasing replacement seal."
        })
        self.assertEqual(sol_res.status_code, 201)
        sol_data = json.loads(sol_res.data)
        self.assertTrue(sol_data['success'])

    def test_teacher_review_and_leaderboard(self):
        res = self.client.get('/api/leaderboard')
        self.assertEqual(res.status_code, 200)
        lb = json.loads(res.data)
        self.assertIsInstance(lb, list)
        self.assertGreater(len(lb), 0)
        for i in range(len(lb) - 1):
            self.assertGreaterEqual(lb[i]['total_stars'], lb[i+1]['total_stars'])

if __name__ == '__main__':
    unittest.main()
