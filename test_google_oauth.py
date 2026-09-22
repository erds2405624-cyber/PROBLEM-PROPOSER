import unittest
import json
import jwt
from unittest.mock import patch
from app import app, GOOGLE_CLIENT_ID
from database import init_db

class GoogleOAuthTestCase(unittest.TestCase):
    def setUp(self):
        app.config['TESTING'] = True
        self.client = app.test_client()
        init_db()

    def test_missing_google_credential(self):
        res = self.client.post('/api/auth/google', json={})
        self.assertEqual(res.status_code, 400)
        data = json.loads(res.data)
        self.assertIn('Missing Google credential', data['error'])

    @patch('app.verify_google_token')
    def test_google_login_teacher(self, mock_verify):
        # Mock Google verifying teach@gmail.com
        mock_verify.return_value = {
            'email': 'teach@gmail.com',
            'name': 'Faculty Advisor',
            'picture': 'https://example.com/avatar.jpg',
            'aud': GOOGLE_CLIENT_ID
        }

        res = self.client.post('/api/auth/google', json={'credential': 'fake-jwt-token'})
        self.assertEqual(res.status_code, 200)
        data = json.loads(res.data)
        self.assertTrue(data['success'])
        self.assertEqual(data['user']['email'], 'teach@gmail.com')
        self.assertEqual(data['user']['role'], 'Teacher')
        self.assertEqual(data['redirect_url'], '/teacher')

    @patch('app.verify_google_token')
    def test_google_login_student(self, mock_verify):
        # Mock Google verifying a student email
        mock_verify.return_value = {
            'email': '11101@csacademy.in',
            'name': 'Aadhitya A',
            'picture': 'https://example.com/aadhitya.jpg',
            'aud': GOOGLE_CLIENT_ID
        }

        res = self.client.post('/api/auth/google', json={'credential': 'fake-jwt-token'})
        self.assertEqual(res.status_code, 200)
        data = json.loads(res.data)
        self.assertTrue(data['success'])
        self.assertEqual(data['user']['role'], 'Student')
        self.assertEqual(data['redirect_url'], '/student')

    @patch('app.verify_google_token')
    def test_google_login_new_user_provisioning(self, mock_verify):
        # Mock Google verifying a new user not previously in users table
        mock_verify.return_value = {
            'email': 'new.student@gmail.com',
            'name': 'New Student User',
            'picture': 'https://example.com/new.jpg',
            'aud': GOOGLE_CLIENT_ID
        }

        res = self.client.post('/api/auth/google', json={'credential': 'fake-jwt-token'})
        self.assertEqual(res.status_code, 200)
        data = json.loads(res.data)
        self.assertTrue(data['success'])
        self.assertEqual(data['user']['email'], 'new.student@gmail.com')
        self.assertEqual(data['user']['role'], 'Student')
        self.assertEqual(data['redirect_url'], '/student')

    @patch('app.verify_google_token')
    def test_google_login_council_erd_s1803155(self, mock_verify):
        # Mock Google verifying erd_s1803155@csacademy.in
        mock_verify.return_value = {
            'email': 'erd_s1803155@csacademy.in',
            'name': 'Council Representative',
            'picture': 'https://example.com/council_pic.jpg',
            'aud': GOOGLE_CLIENT_ID
        }

        res = self.client.post('/api/auth/google', json={'credential': 'fake-jwt-token'})
        self.assertEqual(res.status_code, 200)
        data = json.loads(res.data)
        self.assertTrue(data['success'])
        self.assertEqual(data['user']['email'], 'erd_s1803155@csacademy.in')
        self.assertEqual(data['user']['role'], 'Council')
        self.assertEqual(data['redirect_url'], '/council')

        # Verify access: can access /council, blocked from /teacher
        self.assertEqual(self.client.get('/council').status_code, 200)
        self.assertEqual(self.client.get('/teacher').status_code, 403)

    @patch('app.verify_google_token')
    def test_google_login_teacher_erd_s1401728(self, mock_verify):
        # Mock Google verifying erd_s1401728@csacademy.in
        mock_verify.return_value = {
            'email': 'erd_s1401728@csacademy.in',
            'name': 'Faculty Teacher',
            'picture': 'https://example.com/teacher_pic.jpg',
            'aud': GOOGLE_CLIENT_ID
        }

        res = self.client.post('/api/auth/google', json={'credential': 'fake-jwt-token'})
        self.assertEqual(res.status_code, 200)
        data = json.loads(res.data)
        self.assertTrue(data['success'])
        self.assertEqual(data['user']['email'], 'erd_s1401728@csacademy.in')
        self.assertEqual(data['user']['role'], 'Teacher')
        self.assertEqual(data['redirect_url'], '/teacher')

        # Verify access: can access /teacher
        self.assertEqual(self.client.get('/teacher').status_code, 200)

if __name__ == '__main__':
    unittest.main()
