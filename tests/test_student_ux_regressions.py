"""Student UI entry-point checks, using only synthetic data and local AI fallback."""
import re
import unittest
from datetime import datetime, timedelta

from app import create_app
from app.extensions import db
from app.models import AssessmentAttempt, User
from app.services.seed_defaults import seed_reference_data


class TestStudentUXRegressions(unittest.TestCase):
    def test_exam_save_submit_share_and_assistant_contract(self):
        app = create_app('testing')
        app.config.update(WTF_CSRF_ENABLED=True, GEMINI_API_KEY='', OPENAI_API_KEY='')

        with app.app_context():
            db.create_all()
            try:
                self.check_student_flows(app)
            finally:
                db.session.remove()
                db.drop_all()

    def check_student_flows(self, app):
        seed_reference_data()
        student = User(id='local-ux-student', email='local-ux@example.com',
                       full_name='Local Test Student', role='student', onboarded=True)
        attempt = AssessmentAttempt(
            id='local-ux-attempt', user_id=student.id, mode='mock', title='Fixture Mock',
            status='in_progress', total_questions=1, question_order=['q-one'],
            deadline=datetime.utcnow() + timedelta(minutes=10),
            question_snapshot=[{
                'id': 'q-one', 'question_type': 'mcq',
                'question_text': '<p>What is 5<sup>2</sup>?</p>',
                'options': [{'id': 'A', 'key': 'A', 'text': '25'}], 'correct_answer': 'A',
            }],
        )
        db.session.add_all([student, attempt])
        db.session.commit()

        client = app.test_client()
        with client.session_transaction() as session:
            session['access_token'] = 'test-token'
            session['test_user_id'] = student.id

        exam = client.get('/exam/local-ux-attempt')
        self.assertEqual(exam.status_code, 200)
        exam_html = exam.get_data(as_text=True)
        self.assertIn('/sync', exam_html)
        self.assertIn('omrQuestionHtml', exam_html)
        token = re.search(r'<meta name="csrf-token" content="([^"]+)"', exam_html)
        self.assertIsNotNone(token)
        headers = {'X-CSRFToken': token.group(1)}
        draft = {'answers': {'q-one': 'A'}, 'flagged_questions': ['q-one']}

        sync = client.put('/api/sessions/local-ux-attempt/sync', json=draft, headers=headers)
        self.assertEqual(sync.status_code, 200)
        self.assertTrue(sync.get_json()['success'])

        # Omit answers on submit so the server must read the previously saved draft.
        submit = client.post('/api/sessions/local-ux-attempt/submit', json={}, headers=headers)
        self.assertEqual(submit.status_code, 200)
        self.assertEqual(submit.get_json()['score_pct'], 100)

        result = client.get('/results/local-ux-attempt')
        self.assertEqual(result.status_code, 200)
        self.assertIn('omrShareResult', result.get_data(as_text=True))

        assistant = client.get('/assistant')
        self.assertEqual(assistant.status_code, 200)
        self.assertIn('data.reply', assistant.get_data(as_text=True))
        ai = client.post('/api/ai/ask', json={'prompt': 'Hello'}, headers=headers)
        self.assertEqual(ai.status_code, 200)
        self.assertTrue(ai.get_json()['reply'])
        self.assertEqual(ai.get_json()['provider'], 'platform-knowledge')
        self.assertIn('Hello', ai.get_json()['reply'])
