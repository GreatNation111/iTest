"""Smoke & contract tests for all 72 OMR screens, practice check-question API, and /_design gating."""
import unittest

from app import create_app
from app.extensions import db
from app.models import AssessmentAttempt, ExamCategory, Question, Subject, Topic, User
from app.services.seed_defaults import seed_reference_data
from app.student_ui.routes import QA_SCREEN_CATALOG


class TestOMR72Screens(unittest.TestCase):
    def setUp(self):
        self.app = create_app('testing')
        self.app.config['WTF_CSRF_ENABLED'] = False
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()
        seed_reference_data()
        self.client = self.app.test_client()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()

    def test_all_72_qa_screens_return_200(self):
        self.assertEqual(len(QA_SCREEN_CATALOG), 72)
        for screen_id, _title, url, _vp in QA_SCREEN_CATALOG:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200, f'{screen_id} ({url}) returned {resp.status_code}')
            body = resp.get_data(as_text=True)
            self.assertIn('tokens.css', body, f'{screen_id} missing tokens.css')
            self.assertNotIn('fonts.googleapis.com', body, f'{screen_id} must not link Google Fonts')

    def test_design_index_and_prod_gating(self):
        resp = self.client.get('/_design')
        self.assertEqual(resp.status_code, 200)
        self.assertIn('L-d-landing', resp.get_data(as_text=True))

        # Disable debug & testing -> /_design must return 404
        self.app.debug = False
        self.app.testing = False
        try:
            resp_prod = self.client.get('/_design')
            self.assertEqual(resp_prod.status_code, 404)
        finally:
            self.app.testing = True

    def test_practice_check_question_api_guard(self):
        user = User(id='stu-check-1', email='stu-check@example.com', full_name='Test Student', role='student', onboarded=True)
        db.session.add(user)
        db.session.commit()

        snap = [{
            'id': 'q-1',
            'question_type': 'mcq',
            'question_text': 'What is 2+2?',
            'options': [{'id': 'A', 'key': 'A', 'text': '3'}, {'id': 'B', 'key': 'B', 'text': '4'}],
            'correct_answer': 'B',
            'explanation': '2+2=4',
        }]
        att_prac = AssessmentAttempt(
            id='att-prac-1', user_id=user.id, mode='practice', title='Practice',
            status='in_progress', total_questions=1, question_snapshot=snap, question_order=['q-1'],
        )
        att_mock = AssessmentAttempt(
            id='att-mock-1', user_id=user.id, mode='mock', title='Mock',
            status='in_progress', total_questions=1, question_snapshot=snap, question_order=['q-1'],
        )
        db.session.add_all([att_prac, att_mock])
        db.session.commit()

        with self.client.session_transaction() as sess:
            sess['access_token'] = 'test-token'
            sess['test_user_id'] = user.id

        r_ok = self.client.post('/api/sessions/att-prac-1/check-question', json={'question_id': 'q-1', 'answer': 'B'})
        self.assertEqual(r_ok.status_code, 200)
        data = r_ok.get_json()
        self.assertTrue(data['is_correct'])
        self.assertEqual(data['correct_key'], 'B')

        r_forbid = self.client.post('/api/sessions/att-mock-1/check-question', json={'question_id': 'q-1', 'answer': 'B'})
        self.assertEqual(r_forbid.status_code, 403)


if __name__ == '__main__':
    unittest.main()
