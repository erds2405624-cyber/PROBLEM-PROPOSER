import os
import unittest
import json
import database as db
from app import app

class TestCampusVoice(unittest.TestCase):
    def setUp(self):
        self.app = app
        self.client = self.app.test_client()
        self.app.config['TESTING'] = True
        
    def test_01_database_initialization(self):
        """Test database and sample seed data"""
        issues = db.get_all_issues()
        self.assertGreater(len(issues), 0)
        self.assertTrue(any(i['ticket_id'] == 'CV-2026-0001' for i in issues))
        print("[PASS] Database initialized with sample data successfully")

    def test_02_google_form_webhook(self):
        """Test receiving a Google Form submission via webhook"""
        payload = {
            "source": "Google Form",
            "student_name": "Test Student",
            "student_email": "test.student@campus.edu",
            "student_id": "CS-9999",
            "department": "Computer Science",
            "year": "2nd Year",
            "is_anonymous": False,
            "category": "Facilities & Infrastructure",
            "urgency": "High",
            "title": "Broken elevator in Science Block A",
            "location": "Science Block A, Main Lift",
            "description": "Lift is stuck between 2nd and 3rd floors.",
            "student_suggestion": "Call Otis technician on priority emergency line."
        }
        
        response = self.client.post(
            '/api/webhook/google-form',
            data=json.dumps(payload),
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 201)
        data = response.get_json()
        self.assertTrue(data['success'])
        self.assertTrue(data['ticket_id'].startswith('CV-'))
        print(f"[PASS] Webhook received Google Form payload and created ticket: {data['ticket_id']}")
        
        # Verify in DB
        issue = db.get_issue_by_ticket_id(data['ticket_id'])
        self.assertIsNotNone(issue)
        self.assertEqual(issue['title'], "Broken elevator in Science Block A")

    def test_03_solutions_engine(self):
        """Test proposing a solution, upvoting, and adopting as official plan"""
        issues = db.get_all_issues()
        target_issue = issues[0]
        issue_id = target_issue['id']
        
        # Propose solution
        sol_data = {
            'author_name': 'Aanya Sharma',
            'author_role': 'Welfare Representative',
            'title': 'Emergency Contractor Dispatch & Shuttle Reroute',
            'action_plan': '1. Call contractor.\n2. Put warning signage.\n3. Inform department head.',
            'estimated_cost': '$250',
            'target_completion_date': '2026-09-20'
        }
        sol_id = db.add_solution(issue_id, sol_data)
        self.assertIsNotNone(sol_id)
        print(f"[PASS] Preferable solution #{sol_id} proposed")
        
        # Vote solution
        new_votes = db.vote_solution(sol_id)
        self.assertEqual(new_votes, 2)
        print(f"[PASS] Solution upvoted to {new_votes} votes")
        
        # Adopt as Official Solution
        adopted = db.adopt_solution(sol_id, issue_id, 'Council President')
        self.assertTrue(adopted)
        
        updated_issue = db.get_issue_by_id(issue_id)
        self.assertEqual(updated_issue['status'], 'In Progress')
        self.assertEqual(updated_issue['solutions'][0]['id'], sol_id)
        self.assertEqual(updated_issue['solutions'][0]['is_official_adoption'], 1)
        print("[PASS] Solution adopted as Council Official Action Plan and status updated to In Progress")

    def test_04_student_tracking(self):
        """Test public student tracking portal lookup"""
        response = self.client.get('/track?ticket_id=CV-2026-0001')
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'CV-2026-0001', response.data)
        self.assertIn(b'Library 3rd Floor AC Malfunctioning', response.data)
        print("[PASS] Student tracking lookup verified")

    def test_05_csv_export(self):
        """Test CSV export functionality"""
        response = self.client.get('/api/export-csv')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers['Content-Type'].startswith('text/csv'))
        self.assertIn(b'Ticket ID', response.data)
        print("[PASS] CSV export verified")

if __name__ == '__main__':
    unittest.main()
