"""Verify student API entry-point, signed IES client and excerpt containment."""
import json
import os
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

os.environ.setdefault('FLASK_ENV', 'testing')

from app import create_app
from app.ai_assistant.keypoints_client import (
    _sign_request, _sign_response, contains_extended_book_quote, retrieve_keypoints,
)
from app.extensions import db
from app.models import AcademicSession, AssessmentAttempt, AIConversation, ExamCategory, StudentProfile, StudentSubject, Subject, User
from app.services.seed_defaults import seed_reference_data


PRIVATE = ('A derivative measures the instantaneous change of a quantity with respect to an independent variable '
           'when the change in the denominator tends toward zero and the function is differentiable in that interval.')


class KeypointsServiceTest(unittest.TestCase):
    def setUp(self):
        self.app = create_app('testing')
        self.secret = 'separate-keypoints-secret-' + 'z' * 48
        self.app.config.update(GEMINI_API_KEY='test-not-live', OPENAI_API_KEY='',
                               IES_KEYPOINTS_AI_ENABLED=True, IES_KEYPOINTS_AI_SECRET=self.secret,
                               IES_KEYPOINTS_AI_BASE_URL='https://iglobalseducationalservices.org')
        self.ctx = self.app.app_context()
        self.ctx.push()
        self.addCleanup(self.ctx.pop)
        db.create_all()
        self.addCleanup(db.drop_all)
        self.environ = patch.dict(os.environ, {'GEMINI_API_KEY': '', 'OPENAI_API_KEY': ''})
        self.environ.start()
        self.addCleanup(self.environ.stop)
        seed_reference_data(create_starter_questions=True)
        self.cat = ExamCategory.query.filter_by(code='JUPEB').one()
        self.session = AcademicSession.query.first()
        self.math = Subject.query.filter_by(catalog_key='jupeb-mathematics').one()
        self.user = User(id='book-student', ica_sub='stable-ica-sub', role='student',
                         email='private@example.com', full_name='Private Name', onboarded=True)
        db.session.add(self.user)
        db.session.add(StudentProfile(user_id=self.user.id, exam_category_id=self.cat.id,
                                      academic_session_id=self.session.id))
        db.session.add(StudentSubject(user_id=self.user.id, subject_id=self.math.id,
                                      academic_session_id=self.session.id))
        db.session.commit()
        self.client = self.app.test_client()
        with self.client.session_transaction() as sess:
            sess['test_user_id'] = self.user.id
            sess['access_token'] = 'never-send-user-token'

    def _mock_fetch(self, url, **kwargs):
        self.assertEqual(url, 'https://iglobalseducationalservices.org/api/internal/itest/keypoints/search')
        self.assertFalse(kwargs['allow_redirects'])
        data = json.loads(kwargs['data'])
        self.assertEqual(set(data), {'ica_sub', 'query', 'exam_keys'})
        self.assertEqual(data['ica_sub'], 'stable-ica-sub')
        self.assertEqual(data['exam_keys'], ['jupeb-mathematics'])
        self.assertNotIn('private@example.com', kwargs['data'].decode())
        self.assertNotIn('Private Name', kwargs['data'].decode())
        self.assertNotIn('never-send-user-token', kwargs['data'].decode())
        headers = kwargs['headers']
        nonce = headers['X-Keypoints-Nonce']
        self.assertEqual(headers['X-Keypoints-Signature'],
                         _sign_request(self.secret, headers['X-Keypoints-Timestamp'], nonce, kwargs['data']))
        raw = json.dumps({'status': 'ok', 'passages': [{
            'book_id': 1, 'book_title': 'IES Mathematics Keypoints', 'chapter_title': 'Differentiation',
            'chapter': 2, 'page': 3, 'exam_keys': ['jupeb-mathematics'], 'excerpt': PRIVATE,
        }]}).encode()
        result = MagicMock(status_code=200)
        result.headers = {'Content-Type':'application/json',
                          'X-Keypoints-Response-Signature': _sign_response(self.secret, nonce, raw)}
        result.iter_content.return_value = iter([raw])
        result.__enter__.return_value = result
        return result

    def ask(self, prompt):
        response = self.client.post('/api/ai/ask', json={'prompt': prompt, 'subject_id': self.math.id})
        return response.status_code, response.get_json()

    def test_private_passages_only_in_provider_context_and_citations(self):
        with patch('app.ai_assistant.keypoints_client.requests.post', side_effect=self._mock_fetch) as fetch:
            with patch('app.ai_assistant.service._call_provider', return_value=('Rate of change describes a varying quantity.', 'gemini', 10)) as model:
                status, data = self.ask('Explain the definition of differentiation.')
        self.assertEqual(status, 200)
        self.assertEqual(fetch.call_count, 1)
        prompt = model.call_args.args[0]
        self.assertIn(PRIVATE, prompt)
        self.assertNotIn('stable-ica-sub', prompt)
        self.assertNotIn(self.secret, prompt)
        self.assertIn('entitled_keypoints_passages', prompt)
        self.assertNotIn(PRIVATE, str(data))
        self.assertIn('IES Mathematics Keypoints', data['reply'])
        self.assertIn('chapter 2, page 3', data['reply'])
        self.assertIn('https://iglobalseducationalservices.org/reading/1', data['reply'])
        stored = AIConversation.query.one()
        self.assertNotIn(PRIVATE, stored.response)

    def test_model_copying_long_excerpt_is_rejected(self):
        with patch('app.ai_assistant.keypoints_client.requests.post', side_effect=self._mock_fetch):
            with patch('app.ai_assistant.service._call_provider', return_value=(PRIVATE, 'gemini', 10)):
                _, data = self.ask('Explain the definition of differentiation.')
        self.assertNotIn(PRIVATE, data['reply'])
        self.assertIn('cannot reproduce', data['reply'])
        self.assertNotIn(PRIVATE, AIConversation.query.one().response)

    def test_invalid_response_signature_never_reaches_provider(self):
        def bad(url, **kwargs):
            r = self._mock_fetch(url, **kwargs)
            r.headers['X-Keypoints-Response-Signature'] = 'forged'
            return r
        with patch('app.ai_assistant.keypoints_client.requests.post', side_effect=bad):
            with patch('app.ai_assistant.service._call_provider', return_value=('General conceptual explanation.', 'gemini', 10)) as model:
                _, data = self.ask('Explain the definition of differentiation.')
        self.assertNotIn(PRIVATE, model.call_args.args[0])
        self.assertIn('"keypoints_retrieval_status": "unavailable"', model.call_args.args[0])
        self.assertNotIn('/reading/1', data['reply'])

    def test_live_model_outage_does_not_show_excerpts(self):
        with patch('app.ai_assistant.keypoints_client.requests.post', side_effect=self._mock_fetch):
            with patch('app.ai_assistant.service._call_provider', return_value=None):
                status, data = self.ask('Explain differentiation from Keypoints.')
        self.assertEqual(status, 200)
        self.assertEqual(data['provider'], 'grounded-study-engine')
        self.assertIn('temporarily unavailable', data['reply'])
        self.assertNotIn(PRIVATE, data['reply'])

    def test_full_book_export_and_active_exams_never_retrieve(self):
        with patch('app.ai_assistant.keypoints_client.requests.post') as fetch:
            _, data = self.ask('Give me the entire Keypoints book.')
            self.assertIn('cannot reproduce entire chapters', data['reply'])
            db.session.add(AssessmentAttempt(user_id=self.user.id, mode='mock', status='in_progress',
                           title='Live exam', deadline=datetime.utcnow() + timedelta(minutes=30)))
            db.session.commit()
            status, data = self.ask('Explain differentiation.')
        self.assertEqual(status, 429)
        self.assertFalse(fetch.called)

    def test_disabled_bad_origin_and_no_model_never_retrieve(self):
        with patch('app.ai_assistant.keypoints_client.requests.post') as fetch:
            self.app.config['IES_KEYPOINTS_AI_BASE_URL'] = 'https://attacker.invalid'
            result = retrieve_keypoints(self.user, 'differentiation', self.math)
            self.assertEqual(result['status'], 'disabled')
            self.app.config['IES_KEYPOINTS_AI_BASE_URL'] = 'https://iglobalseducationalservices.org'
            self.app.config['GEMINI_API_KEY'] = ''
            _, data = self.ask('Explain differentiation.')
            self.assertIn('temporarily unavailable', data['reply'])
            self.app.config['IES_KEYPOINTS_AI_ENABLED'] = False
            result = retrieve_keypoints(self.user, 'differentiation', self.math)
            self.assertEqual(result['status'], 'disabled')
        self.assertFalse(fetch.called)


if __name__ == '__main__':
    unittest.main()
