import hashlib
import hmac
import json
import os
import time
import unittest
from datetime import datetime, timedelta

os.environ.setdefault('FLASK_ENV', 'testing')

from app import create_app
from app.extensions import db
from app.models import (
    AcademicSession,
    Assessment,
    AssessmentAttempt,
    Entitlement,
    ExamCategory,
    PackageDefinition,
    Question,
    StudentProfile,
    StudentResponse,
    StudentSubject,
    Subject,
    Topic,
    User,
)
from app.services.analytics_service import classify_topic_accuracy, get_student_analytics
from app.services.config_service import set_setting
from app.services.entitlement_service import claim_pending_entitlements_for_user, get_student_entitlement_summary
from app.services.scoring_service import compute_attempt_metrics, grade_response
from app.services.seed_defaults import seed_reference_data
from app.utils.sanitize import sanitize_rich_html


class ITestPRD2Suite(unittest.TestCase):
    def setUp(self):
        self.app = create_app('testing')
        self.app.config['IGS_WEBHOOK_SECRET'] = 'test_igs_secret_key'
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()
        seed_reference_data(create_starter_questions=True)

        self.jupeb = ExamCategory.query.filter_by(code='JUPEB').first()
        self.session_26 = AcademicSession.query.filter_by(name='2026/2027').first()
        self.math = Subject.query.filter_by(catalog_key='jupeb-mathematics').first()
        self.chem = Subject.query.filter_by(catalog_key='jupeb-chemistry').first()

        self.student = User(
            id='stu_test_001',
            ica_sub='ica_stu_001',
            email='student@example.com',
            full_name='Ada Student',
            role='student',
            onboarded=True,
        )
        self.content_admin = User(
            id='cnt_test_001',
            ica_sub='ica_cnt_001',
            email='content@example.com',
            full_name='Content Reviewer',
            role='content_admin',
            onboarded=True,
        )
        self.platform_admin = User(
            id='adm_test_001',
            ica_sub='ica_adm_001',
            email='admin@example.com',
            full_name='Platform Ops',
            role='platform_admin',
            onboarded=True,
        )
        db.session.add_all([self.student, self.content_admin, self.platform_admin])
        db.session.add(StudentProfile(
            user_id=self.student.id,
            exam_category_id=self.jupeb.id,
            academic_session_id=self.session_26.id,
        ))
        db.session.add(StudentSubject(
            user_id=self.student.id,
            subject_id=self.math.id,
            academic_session_id=self.session_26.id,
        ))
        db.session.commit()
        self.client = self.app.test_client()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()

    def _login_as(self, user: User):
        with self.client.session_transaction() as sess:
            sess['access_token'] = 'test-token'
            sess['test_user_id'] = user.id

    def test_01_all_four_question_types_scoring(self):
        self.assertEqual(grade_response({'question_type': 'mcq', 'options': [{'id': 'o1', 'key': 'A'}], 'correct_answer': 'o1'}, 'o1'), (True, True))
        self.assertEqual(grade_response({'question_type': 'mcq', 'options': [{'id': 'o1', 'key': 'A'}], 'correct_answer': 'o1'}, 'o2'), (True, False))
        self.assertEqual(grade_response({'question_type': 'true_false', 'correct_answer': 'true'}, 'True'), (True, True))
        self.assertEqual(grade_response({'question_type': 'true_false', 'correct_answer': 'false'}, 'true'), (True, False))
        self.assertEqual(grade_response({'question_type': 'fill_gap', 'correct_answer': 'ethene|ethylene'}, '  Ethylene '), (True, True))
        self.assertEqual(grade_response({'question_type': 'numerical', 'correct_answer': '9.81', 'numeric_tolerance': 0.02}, '9.80'), (True, True))
        self.assertEqual(grade_response({'question_type': 'numerical', 'correct_answer': '9.81', 'numeric_tolerance': 0.01}, '9.50'), (True, False))
        self.assertEqual(grade_response({'question_type': 'mcq', 'correct_answer': 'o1'}, ''), (False, False))

    def test_02_prd_dual_scoring_example(self):
        # PRD 4.8 exact example: 50 total, 35 correct, 10 incorrect, 5 unanswered
        # => Accuracy = 77.78%, Score against total = 70.0%
        questions = [{'id': f'q{i}', 'question_type': 'mcq', 'correct_answer': 'A', 'marks': 1} for i in range(50)]
        order = [q['id'] for q in questions]
        answers = {}
        for i in range(35):
            answers[f'q{i}'] = 'A'
        for i in range(35, 45):
            answers[f'q{i}'] = 'B'

        metrics = compute_attempt_metrics(questions, order, answers)
        self.assertEqual(metrics['total_questions'], 50)
        self.assertEqual(metrics['correct_count'], 35)
        self.assertEqual(metrics['incorrect_count'], 10)
        self.assertEqual(metrics['unanswered_count'], 5)
        self.assertEqual(metrics['score_pct'], 70.0)
        self.assertEqual(metrics['accuracy_pct'], 77.78)

    def test_03_weak_area_sample_guard_and_dynamic_thresholds(self):
        thresholds = {'strong_min': 80, 'good_min': 65, 'needs_improvement_min': 50, 'min_questions': 5}
        self.assertEqual(classify_topic_accuracy(25.0, 4, thresholds), 'insufficient_data')
        self.assertEqual(classify_topic_accuracy(40.0, 20, thresholds), 'weak')
        self.assertEqual(classify_topic_accuracy(55.0, 5, thresholds), 'needs_improvement')
        self.assertEqual(classify_topic_accuracy(72.0, 5, thresholds), 'good')
        self.assertEqual(classify_topic_accuracy(88.0, 5, thresholds), 'strong')

        set_setting('weak_area_min_questions', 2, actor_id=self.platform_admin.id)
        db.session.commit()
        topic = Topic.query.filter_by(subject_id=self.math.id).first()
        attempt = AssessmentAttempt(
            id='att_weak_1',
            user_id=self.student.id,
            mode='practice',
            subject_id=self.math.id,
            category_id=self.jupeb.id,
            title='Math Drill',
            status='submitted',
            total_questions=3,
            attempted_count=3,
            correct_count=1,
            incorrect_count=2,
            score_pct=33.33,
            accuracy_pct=33.33,
            submitted_at=datetime.utcnow(),
        )
        db.session.add(attempt)
        for idx in range(3):
            db.session.add(StudentResponse(
                attempt_id=attempt.id,
                user_id=self.student.id,
                subject_id=self.math.id,
                topic_id=topic.id,
                mode='practice',
                is_attempted=True,
                is_correct=(idx == 0),
            ))
        db.session.commit()
        analytics = get_student_analytics(self.student)
        self.assertEqual(len(analytics['weak_areas']), 1)
        self.assertEqual(analytics['weak_areas'][0]['status'], 'weak')

    def test_04_sanitizer_and_no_answer_leak_in_active_cbt(self):
        dirty = '<p>Solve <span class="ql-formula" data-value="x^2"></span></p><script>alert(1)</script><img src="javascript:alert(2)" onerror="evil()">'
        clean = sanitize_rich_html(dirty)
        self.assertIn('ql-formula', clean)
        self.assertNotIn('<script>', clean)
        self.assertNotIn('javascript:', clean)
        self.assertNotIn('onerror', clean)

        # Add a draft question that must NOT be exposed
        draft_q = Question(
            id='q_draft_hidden',
            category_id=self.jupeb.id,
            subject_id=self.math.id,
            question_text='<p>Secret Draft Question</p>',
            question_type='mcq',
            options=[{'id': 'o1', 'key': 'A', 'text': 'Ans'}],
            correct_answer='o1',
            review_status='draft',
        )
        db.session.add(draft_q)
        db.session.commit()

        self._login_as(self.student)
        res = self.client.post('/api/practice/start', json={
            'subject_id': self.math.id,
            'mode_variant': 'subject',
            'question_count': 10,
        })
        self.assertEqual(res.status_code, 201)
        payload = res.get_json()
        for q in payload['questions']:
            self.assertNotIn('correct_answer', q)
            self.assertNotIn('explanation', q)
            self.assertNotEqual(q['id'], 'q_draft_hidden')

    def test_05_practice_flow_flag_sync_submit_and_results(self):
        self._login_as(self.student)
        start_res = self.client.post('/api/practice/start', json={
            'subject_id': self.math.id,
            'mode_variant': 'subject',
            'question_count': 3,
        })
        self.assertEqual(start_res.status_code, 201)
        attempt_id = start_res.get_json()['attempt_id']
        questions = start_res.get_json()['questions']

        # Flag first question & sync answer
        flag_res = self.client.post(f'/api/sessions/{attempt_id}/flag-question', json={'question_id': questions[0]['id']})
        self.assertTrue(flag_res.get_json()['is_flagged'])

        sync_res = self.client.put(f'/api/sessions/{attempt_id}/sync', json={
            'answers': {questions[0]['id']: {'value': questions[0]['options'][0]['id']}},
            'flagged_questions': [questions[0]['id']],
        })
        self.assertEqual(sync_res.status_code, 200)

        sub_res = self.client.post(f'/api/sessions/{attempt_id}/submit', json={})
        self.assertEqual(sub_res.status_code, 200)
        self.assertIn('accuracy_pct', sub_res.get_json())

        page = self.client.get(f'/dashboard/sessions/{attempt_id}/result')
        self.assertEqual(page.status_code, 200)

        # Idempotent re-submit
        dup = self.client.post(f'/api/sessions/{attempt_id}/submit', json={})
        self.assertTrue(dup.get_json()['duplicate'])

    def test_06_ies_webhook_hmac_single_vs_combined_and_expiry(self):
        body = json.dumps({
            'event_id': 'evt_ies_100',
            'action': 'grant',
            'email': 'NewBuyer@Example.com',
            'exam_keys': ['jupeb-chemistry'],
            'package_code': 'ies-jupeb-single',
            'academic_session': '2026/2027',
            'reference': 'pay_ies_100',
        }).encode()
        ts = str(int(time.time()))
        sig = hmac.new(b'test_igs_secret_key', ts.encode() + b'.' + body, hashlib.sha256).hexdigest()

        # Invalid signature rejected
        bad = self.client.post('/api/webhooks/igs/exam-access', data=body, headers={
            'X-IGS-Timestamp': ts,
            'X-IGS-Signature': 'deadbeef',
            'Content-Type': 'application/json',
        })
        self.assertEqual(bad.status_code, 401)

        # Valid webhook accepted
        ok = self.client.post('/api/webhooks/igs/exam-access', data=body, headers={
            'X-IGS-Timestamp': ts,
            'X-IGS-Signature': sig,
            'Content-Type': 'application/json',
        })
        self.assertEqual(ok.status_code, 200)
        self.assertIn('jupeb-chemistry', ok.get_json()['granted'])

        # Duplicate replay returns duplicate=True
        dup = self.client.post('/api/webhooks/igs/exam-access', data=body, headers={
            'X-IGS-Timestamp': ts,
            'X-IGS-Signature': sig,
            'Content-Type': 'application/json',
        })
        self.assertTrue(dup.get_json()['duplicate'])

        # Buyer registers later -> pending entitlement links automatically
        buyer = User(id='buyer_1', ica_sub='ica_buyer_1', email='newbuyer@example.com', full_name='New Buyer', role='student', onboarded=True)
        db.session.add(buyer)
        db.session.flush()
        claimed = claim_pending_entitlements_for_user(buyer)
        db.session.commit()
        self.assertEqual(claimed, 1)

        summary = get_student_entitlement_summary(buyer)
        self.assertIn(self.chem.id, summary['unlocked_subject_ids'])
        self.assertNotIn(self.math.id, summary['unlocked_subject_ids'])

        # Expired entitlement automatically reverts to Free Tier
        ent = Entitlement.query.filter_by(email='newbuyer@example.com').first()
        ent.expires_at = datetime.utcnow() - timedelta(days=1)
        db.session.commit()
        expired_summary = get_student_entitlement_summary(buyer)
        self.assertFalse(expired_summary['has_any_active'])

    def test_07_admin_rbac_and_dynamic_configuration(self):
        # Student blocked from admin
        self._login_as(self.student)
        self.assertEqual(self.client.get('/dashboard/admin/').status_code, 403)
        self.assertEqual(self.client.get('/dashboard/admin/questions').status_code, 403)

        # Content Admin allowed on questions/taxonomy, blocked from commerce/students
        self._login_as(self.content_admin)
        self.assertEqual(self.client.get('/dashboard/admin/').status_code, 200)
        self.assertEqual(self.client.get('/dashboard/admin/questions').status_code, 200)
        self.assertEqual(self.client.get('/dashboard/admin/taxonomy').status_code, 200)
        self.assertEqual(self.client.get('/dashboard/admin/commerce').status_code, 403)
        self.assertEqual(self.client.get('/dashboard/admin/students').status_code, 403)

        # Platform Admin full access + verify IJMB exists with 0 fabricated subjects
        self._login_as(self.platform_admin)
        self.assertEqual(self.client.get('/dashboard/admin/commerce').status_code, 200)
        self.assertEqual(self.client.get('/dashboard/admin/students').status_code, 200)

        ijmb = ExamCategory.query.filter_by(code='IJMB').first()
        self.assertIsNotNone(ijmb)
        self.assertEqual(Subject.query.filter_by(category_id=ijmb.id).count(), 0)

        # Signed-in PWA/auto-home redirects / to /dashboard; ?landing=1 & signed-out / render 200
        self.assertEqual(self.client.get('/').status_code, 302)
        self.assertEqual(self.client.get('/?landing=1').status_code, 200)
        self.assertEqual(self.client.get('/pricing').status_code, 200)
        self.assertEqual(self.client.get('/manifest.webmanifest').status_code, 200)
        self.assertEqual(self.client.get('/sw.js').status_code, 200)
        with self.client.session_transaction() as sess:
            sess.clear()
        from flask import g as flask_g
        flask_g.pop('current_user', None)
        self.assertEqual(self.client.get('/').status_code, 200)

        # Verify truthful /link-ies, non-onboarding subject edit, export-data & push APIs
        self._login_as(self.student)
        self.student.onboarded = True
        db.session.commit()
        r_ies = self.client.get('/link-ies')
        self.assertEqual(r_ies.status_code, 200)
        self.assertNotIn(b'Ifeoluwa Adeyemi', r_ies.data)
        self.assertIn(b'No Keypoints package', r_ies.data)

        r_exp = self.client.get('/account/export-data')
        self.assertEqual(r_exp.status_code, 200)
        self.assertIn('attachment;', r_exp.headers.get('Content-Disposition', ''))

        r_sub = self.client.post('/onboarding/subjects?mode=edit', data={'mode': 'edit', 'subject_ids': [str(self.chem.id)]})
        self.assertEqual(r_sub.status_code, 302)
        self.assertIn('/account', r_sub.headers.get('Location', ''))

        self.assertEqual(self.client.get('/api/push/config').status_code, 200)
        self.assertEqual(self.client.post('/api/push/unsubscribe', json={'disable_all': True}).status_code, 200)


if __name__ == '__main__':
    unittest.main()
