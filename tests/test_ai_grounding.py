import os
import unittest
from datetime import datetime, timedelta
from unittest.mock import Mock, patch

os.environ.setdefault('FLASK_ENV', 'testing')

from app import create_app
from app.extensions import db
from app.models import AcademicSession, AssessmentAttempt, ExamCategory, KeypointsResource, Question, StudentProfile, Subject, Topic, User
from app.services.seed_defaults import seed_reference_data
from app.ai_assistant.grounding import plain_text, is_exact_question


class GroundedAssistantTest(unittest.TestCase):
    def setUp(self):
        self.app = create_app('testing')
        self.app.config.update(GEMINI_API_KEY='', OPENAI_API_KEY='', AI_MODEL='')
        self.ctx = self.app.app_context()
        self.ctx.push()
        self.addCleanup(self.ctx.pop)
        db.create_all()
        self.addCleanup(db.drop_all)
        self.keys = patch.dict(os.environ, {'GEMINI_API_KEY':'', 'OPENAI_API_KEY':'', 'AI_MODEL':''})
        self.keys.start()
        self.addCleanup(self.keys.stop)
        seed_reference_data(create_starter_questions=True)
        self.cat = ExamCategory.query.filter_by(code='JUPEB').one()
        self.other_cat = ExamCategory.query.filter_by(code='IJMB').one()
        self.math = Subject.query.filter_by(catalog_key='jupeb-mathematics').one()
        self.physics = Subject.query.filter_by(catalog_key='jupeb-physics').one()
        self.topic = Topic.query.filter_by(subject_id=self.math.id).first()
        self.user = User(id='ground-study', ica_sub='ground-student', email='ground@example.com',
                         full_name='Private Student Name', role='student', onboarded=True)
        db.session.add(self.user)
        db.session.add(StudentProfile(user_id=self.user.id, exam_category_id=self.cat.id,
                         academic_session_id=AcademicSession.query.first().id))
        self.q = self.make_question('fresh-bank', 'Find the derivative of x^3 with respect to x.',
                                   '<p>By the power rule, 3x<sup>2</sup>.</p>')
        self.make_question('hidden-draft', 'Find the derivative of x^3 with respect to x.', 'NEVER_SHOW_DRAFT', status='draft')
        self.make_question('hidden-archived', 'Find the derivative of x^3 with respect to x.', 'NEVER_SHOW_ARCHIVE', status='archived')
        self.make_question('hidden-placeholder', 'Find the derivative of x^3 with respect to x.', 'NEVER_SHOW_PLACEHOLDER', placeholder=True)
        other = Subject(category_id=self.other_cat.id, name='Mathematics', code='MATH', catalog_key='ijmb-math', is_active=True)
        db.session.add(other)
        db.session.flush()
        self.make_question('hidden-ijmb', 'Find the derivative of x^3 with respect to x.', 'NEVER_SHOW_OTHER_EXAM', subj=other)
        db.session.add(KeypointsResource(category_id=self.cat.id, subject_id=self.math.id,
                      topic_id=self.topic.id, title='Derivative revision notes',
                      description='Worked power-rule examples', external_url='https://iglobalseducationalservices.org', is_active=True))
        db.session.add(KeypointsResource(category_id=self.cat.id, subject_id=self.physics.id,
                      title='unrelated secret resource', description='Unrelated', is_active=True))
        db.session.commit()
        self.client = self.app.test_client()
        with self.client.session_transaction() as sess:
            sess['access_token'] = 'test-token'
            sess['test_user_id'] = self.user.id

    def make_question(self, id, text, explanation, status='published', placeholder=False, subj=None):
        subj = subj or self.math
        row = Question(id=id, category_id=subj.category_id, subject_id=subj.id,
                       topic_id=self.topic.id if subj.id == self.math.id else None,
                       question_text=text, question_type='mcq',
                       options=[{'id': 'x', 'key': 'A', 'text': '3x<sup>2</sup>'},
                                {'id': 'y', 'key': 'B', 'text': '9x'}],
                       correct_answer='x', explanation=explanation, review_status=status,
                       source_reference='Teacher verified practice sheet', is_placeholder=placeholder)
        db.session.add(row)
        db.session.flush()
        return row

    def ask(self, prompt, **kwargs):
        res = self.client.post('/api/ai/ask', json={'prompt': prompt, **kwargs})
        return res.status_code, res.get_json()

    def test_fresh_upload_exact_prompt_uses_verified_answer(self):
        status, data = self.ask('Find the derivative of x^3 with respect to x.')
        self.assertEqual(status, 200)
        self.assertEqual(data['provider'], 'question-bank')
        self.assertIn('3x^2', data['reply'])
        self.assertIn('power rule', data['reply'])
        self.assertNotIn('<p>', data['reply'])
        self.assertNotIn('NEVER_SHOW', data['reply'])

    def test_model_receives_published_answer_explanation_and_no_private_name(self):
        self.app.config['GEMINI_API_KEY'] = 'test-key'
        response = Mock(ok=True)
        response.json.return_value = {'candidates': [{'content': {'parts': [{'text': 'Grounded conceptual explanation'}]}}]}
        with patch('app.ai_assistant.service.requests.post', return_value=response) as post:
            status, data = self.ask('Explain the derivative power rule', subject_id=self.math.id)
        self.assertEqual(status, 200)
        self.assertEqual(data['provider'], 'gemini')
        prompt = post.call_args.kwargs['json']['systemInstruction']['parts'][0]['text']
        self.assertIn('fresh-bank', prompt)
        self.assertIn('3x^2', prompt)
        self.assertIn('power rule', prompt)
        self.assertNotIn('NEVER_SHOW', prompt)
        self.assertNotIn('Private Student Name', prompt)
        self.assertNotIn('ground@example.com', prompt)
        self.assertNotIn('unrelated secret resource', prompt)
        self.assertIn('NOT chapter text', prompt)

    def test_live_data_changes_visible_without_reindex(self):
        self.q.explanation = 'The teacher corrected the explanation.'
        db.session.commit()
        _, data = self.ask('Find the derivative of x^3 with respect to x.')
        self.assertIn('teacher corrected', data['reply'])
        self.q.review_status = 'archived'
        db.session.commit()
        _, data = self.ask('Find the derivative of x^3 with respect to x.')
        self.assertNotIn('teacher corrected', data['reply'])
        self.assertIn('temporarily unavailable', data['reply'])

    def test_direct_draft_and_cross_exam_blocked_even_without_provider(self):
        for qid in ('hidden-draft', 'hidden-archived', 'hidden-placeholder', 'hidden-ijmb'):
            status, data = self.ask('Explain this', question_id=qid)
            self.assertEqual(status, 429)
            self.assertNotIn('NEVER_SHOW', str(data))

    def test_greeting_and_ies_info_not_study_plan(self):
        _, greeting = self.ask('Hello')
        self.assertEqual(greeting['provider'], 'platform-knowledge')
        self.assertIn('Hello', greeting['reply'])
        _, ies = self.ask('What is IES?')
        self.assertIn('JUPEB Mastery Series', ies['reply'])
        self.assertIn('https://iglobalseducationalservices.org/about', ies['reply'])
        _, unknown = self.ask('Who is the founder of iGlobalS?')
        self.assertIn('don’t have verified information', unknown['reply'])

    def test_no_match_is_honest_and_not_generic_personalized_plan(self):
        _, data = self.ask('Explain photosynthesis')
        self.assertEqual(data['provider'], 'grounded-study-engine')
        self.assertIn('temporarily unavailable', data['reply'])
        self.assertNotIn('Personalized', data['reply'])
        self.assertNotIn('Priority Revision Topics', data['reply'])

    def test_active_mock_blocks_freeform_and_direct(self):
        db.session.add(AssessmentAttempt(user_id=self.user.id, mode='mock', status='in_progress',
                       title='Mock', deadline=datetime.utcnow() + timedelta(minutes=10),
                       question_order=[self.q.id]))
        db.session.commit()
        for params in ({}, {'question_id': self.q.id}):
            status, data = self.ask('Find the derivative of x^3 with respect to x.', **params)
            self.assertEqual(status, 429)
            self.assertIn('paused', data['error'])

    def test_expired_mock_does_not_permanently_block_study(self):
        db.session.add(AssessmentAttempt(user_id=self.user.id, mode='mock', status='in_progress',
                       title='Expired Mock', deadline=datetime.utcnow() - timedelta(minutes=1)))
        db.session.commit()
        status, data = self.ask('Hello')
        self.assertEqual(status, 200)
        self.assertEqual(data['provider'], 'platform-knowledge')

    def test_provider_failure_disclosed_without_generic_answer(self):
        self.app.config['GEMINI_API_KEY'] = 'test-key'
        response = Mock(ok=False, status_code=429)
        with patch('app.ai_assistant.service.requests.post', return_value=response) as post:
            status, data = self.ask('Explain the process of photosynthesis')
        self.assertEqual(status, 200)
        self.assertIn('temporarily unavailable', data['reply'])
        self.assertEqual(post.call_count, 1)

    def test_ambiguous_duplicate_stems_do_not_guess(self):
        row = self.make_question('ambiguous', 'Find the derivative of x^3 with respect to x.', 'Alternate content')
        row.correct_answer = 'y'
        db.session.commit()
        status, data = self.ask('Find the derivative of x^3 with respect to x.')
        self.assertEqual(status, 200)
        self.assertIn('complete options', data['reply'])
        self.assertNotIn('Verified answer', data['reply'])

    def test_exact_match_preserves_mathematical_operators(self):
        row = self.make_question('operator-test', 'Solve x + 2 = 5.', 'Subtract 2')
        self.assertTrue(is_exact_question('Solve x+2=5?', row))
        self.assertFalse(is_exact_question('Solve x-2=5?', row))

    def test_numeric_and_formula_markup_not_lost(self):
        self.assertEqual(plain_text('<p>A <span class="ql-formula" data-value="x^2"></span> + 2</p>'), 'A x^2 + 2')
        self.assertEqual(plain_text('<p>x<sup>2</sup> H<sub>2</sub>O</p>'), 'x^2 H_2O')


if __name__ == '__main__':
    unittest.main()
