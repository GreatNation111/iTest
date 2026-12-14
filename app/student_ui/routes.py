"""Student UI Blueprint implementing all 39 SCREENS.md routes + dev-only /_design."""
from functools import wraps
from flask import Blueprint, abort, g, jsonify, redirect, render_template, request, session, url_for

from app.auth.decorators import require_auth
from app.extensions import db
from app.models import Assessment, AssessmentAttempt, ExamCategory, Notification, Subject
from app.sessions.routes import _server_remaining_seconds, ensure_attempt_not_expired
from app.services.omr_viewmodels import (
    QA_FIXTURE,
    build_account_vm,
    build_assistant_vm,
    build_dashboard_vm,
    build_exam_instructions_vm,
    build_exam_take_vm,
    build_history_vm,
    build_keypoints_vm,
    build_mocks_vm,
    build_notifications_vm,
    build_onboarding_vm,
    build_performance_vm,
    build_practice_session_vm,
    build_practice_summary_vm,
    build_practice_topics_vm,
    build_proctoring_vm,
    build_result_vm,
    build_review_vm,
    build_subscription_vm,
    build_weak_areas_vm,
    get_qa_screen,
    is_qa_allowed,
)
from app.users.service import update_student_academic_setup

student_ui_bp = Blueprint('student_ui', __name__)


def require_auth_or_qa():
    """Require authentication in normal mode, or allow deterministic ?qa=<screen> in debug/testing."""
    def decorator(f):
        @wraps(f)
        def wrapped(*args, **kwargs):
            if get_qa_screen():
                return f(*args, **kwargs)
            return require_auth()(f)(*args, **kwargs)
        return wrapped
    return decorator


def _current_user_or_none():
    return getattr(g, 'current_user', None)


def _find_assessment(mock_id: str) -> Assessment | None:
    if str(mock_id).isdigit():
        return db.session.get(Assessment, int(mock_id))
    return Assessment.query.filter_by(status='published').first()


def _find_attempt(attempt_id: str, user) -> AssessmentAttempt | None:
    if not user:
        return None
    att = db.session.get(AssessmentAttempt, attempt_id)
    if att and (att.user_id == user.id or user.role in ('platform_admin', 'content_admin')):
        return att
    return None


# ==================== AUTH ROUTES ====================

@student_ui_bp.route('/register', methods=['GET', 'POST'])
def register():
    qa = get_qa_screen()
    if request.method == 'POST' and not qa:
        return redirect(url_for('auth.login'))
    vals = {
        'full_name': QA_FIXTURE['student']['full_name'] if qa else '',
        'email': QA_FIXTURE['student']['email'] if qa else '',
        'password': '••••••••••' if qa else '',
    }
    return render_template('omr/auth.html', view='register', page_title='Create account', form_vals=vals, error_msg='', qa_mode=bool(qa), ies_card={})


@student_ui_bp.route('/login', methods=['GET', 'POST'])
def login():
    qa = get_qa_screen()
    is_err = (qa == 'M-02b-login-error') or (request.args.get('state') == 'error')
    error_msg = "That email and password don't match. You have 3 tries left before a 15-minute pause." if is_err else ''
    if request.method == 'POST' and not qa:
        ident = (request.form.get('identifier') or '').strip()
        pw = (request.form.get('password') or '').strip()
        if not ident or not pw:
            error_msg = "That email and password don't match. You have 3 tries left before a 15-minute pause."
        else:
            return redirect(url_for('auth.login'))
    vals = {
        'full_name': '',
        'email': QA_FIXTURE['student']['email'] if (qa or is_err) else '',
        'password': ('•••••••' if is_err else '••••••••••') if qa else '',
    }
    return render_template('omr/auth.html', view='login', page_title='Log in', form_vals=vals, error_msg=error_msg, qa_mode=bool(qa), ies_card={})


@student_ui_bp.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    qa = get_qa_screen()
    sent = (qa == 'M-03b-reset-sent') or (request.args.get('state') == 'sent') or (request.method == 'POST')
    vals = {'full_name': '', 'email': QA_FIXTURE['student']['email'] if qa else '', 'password': ''}
    return render_template(
        'omr/auth.html',
        view='reset-sent' if sent else 'forgot',
        page_title='Reset link sent' if sent else 'Forgot password',
        form_vals=vals,
        error_msg='',
        qa_mode=bool(qa),
        ies_card={},
    )


@student_ui_bp.route('/verify-email', methods=['GET', 'POST'])
def verify_email():
    qa = get_qa_screen()
    if request.method == 'POST' and not qa:
        return redirect(url_for('student_ui.onb_category'))
    vals = {'full_name': '', 'email': QA_FIXTURE['student']['email'] if qa else '', 'password': ''}
    return render_template('omr/auth.html', view='verify', page_title='Verify email', form_vals=vals, error_msg='', qa_mode=bool(qa), ies_card={})


@student_ui_bp.route('/link-ies', methods=['GET', 'POST'])
def link_ies():
    qa = get_qa_screen()
    if request.method == 'POST' and not qa:
        return redirect(url_for('auth.login', next='/onboarding/access'))
    user = _current_user_or_none()
    if qa or not user:
        ies_card = {
            'initials': 'IA',
            'name': 'Ifeoluwa Adeyemi',
            'masked_email': 'if•••••@gmail.com',
            'ies_id': 'IES-JP-26-048213',
            'paid_line': '₦1,999 · 14 Oct 2026',
        }
    else:
        email = user.email or ''
        masked = (email[:2] + '•••••' + email[email.find('@'):]) if '@' in email else email
        ies_card = {
            'initials': (user.full_name or 'ST')[:2].upper(),
            'name': user.full_name or user.email,
            'masked_email': masked,
            'ies_id': f'IES-JP-{str(user.id)[:6].upper()}',
            'paid_line': '₦1,999 · Keypoints + iTEST',
        }
    return render_template('omr/auth.html', view='link-ies', page_title='Link IES account', form_vals={'full_name': '', 'email': '', 'password': ''}, error_msg='', qa_mode=bool(qa), ies_card=ies_card)


# ==================== ONBOARDING ROUTES ====================

@student_ui_bp.route('/onboarding/category', methods=['GET', 'POST'])
@require_auth_or_qa()
def onb_category():
    qa = get_qa_screen()
    if request.method == 'POST' and not qa:
        code = (request.form.get('category_code') or 'JUPEB').upper()
        cat = ExamCategory.query.filter_by(code=code, is_active=True).first()
        draft = dict(session.get('onb_draft') or {})
        if cat:
            draft['exam_category_id'] = cat.id
        session['onb_draft'] = draft
        return redirect(url_for('student_ui.onb_session'))
    vm = build_onboarding_vm(_current_user_or_none(), step='category', draft=session.get('onb_draft'), qa_screen=qa)
    return render_template('omr/onboarding.html', vm=vm)


@student_ui_bp.route('/onboarding/session', methods=['GET', 'POST'])
@require_auth_or_qa()
def onb_session():
    qa = get_qa_screen()
    if request.method == 'POST' and not qa:
        sid = request.form.get('session_id')
        draft = dict(session.get('onb_draft') or {})
        if sid and sid.isdigit():
            draft['academic_session_id'] = int(sid)
        session['onb_draft'] = draft
        return redirect(url_for('student_ui.onb_subjects'))
    vm = build_onboarding_vm(_current_user_or_none(), step='session', draft=session.get('onb_draft'), qa_screen=qa)
    return render_template('omr/onboarding.html', vm=vm)


@student_ui_bp.route('/onboarding/subjects', methods=['GET', 'POST'])
@require_auth_or_qa()
def onb_subjects():
    qa = get_qa_screen()
    user = _current_user_or_none()
    if request.method == 'POST' and not qa and user:
        subject_ids = [int(s) for s in request.form.getlist('subject_ids') if str(s).isdigit()]
        draft = dict(session.get('onb_draft') or {})
        draft['subject_ids'] = subject_ids
        session['onb_draft'] = draft
        try:
            cat_id = draft.get('exam_category_id') or (ExamCategory.query.filter_by(is_active=True).first().id)
            sess_id = draft.get('academic_session_id')
            if not sess_id:
                from app.services.config_service import get_current_academic_session
                cur_s = get_current_academic_session()
                sess_id = cur_s.id if cur_s else 1
            if subject_ids:
                update_student_academic_setup(user, category_id=cat_id, academic_session_id=sess_id, subject_ids=subject_ids)
        except Exception:
            pass
        return redirect(url_for('student_ui.onb_access'))
    vm = build_onboarding_vm(user, step='subjects', draft=session.get('onb_draft'), qa_screen=qa)
    return render_template('omr/onboarding.html', vm=vm)


@student_ui_bp.route('/onboarding/access')
@require_auth_or_qa()
def onb_access():
    qa = get_qa_screen()
    vm = build_onboarding_vm(_current_user_or_none(), step='access', draft=session.get('onb_draft'), qa_screen=qa)
    return render_template('omr/onboarding.html', vm=vm)


@student_ui_bp.route('/onboarding/ready')
@require_auth_or_qa()
def onb_ready():
    qa = get_qa_screen()
    vm = build_onboarding_vm(_current_user_or_none(), step='ready', draft=session.get('onb_draft'), qa_screen=qa)
    return render_template('omr/onboarding.html', vm=vm)


# ==================== HOME / DASHBOARD ====================

@student_ui_bp.route('/dashboard')
@require_auth_or_qa()
def dashboard_home():
    qa = get_qa_screen()
    user = _current_user_or_none()
    if not qa and user and user.role in ('platform_admin', 'content_admin'):
        return redirect(url_for('admin_bp.home'))
    vm = build_dashboard_vm(user, qa_screen=qa)
    return render_template('omr/dashboard.html', vm=vm)


# ==================== PRACTICE & HISTORY ====================

@student_ui_bp.route('/practice')
@require_auth_or_qa()
def practice_home():
    qa = get_qa_screen()
    vm = build_practice_topics_vm(_current_user_or_none(), qa_screen=qa)
    return render_template('omr/practice_home.html', vm=vm)


@student_ui_bp.route('/practice/topics')
@require_auth_or_qa()
def practice_topics():
    qa = get_qa_screen()
    sid = request.args.get('subject_id', type=int)
    tid = request.args.get('topic_id', type=int)
    vm = build_practice_topics_vm(_current_user_or_none(), subject_id=sid, preselect_topic_id=tid, qa_screen=qa)
    return render_template('omr/practice_topics.html', vm=vm)


@student_ui_bp.route('/practice/session')
@student_ui_bp.route('/practice/session/<attempt_id>')
@require_auth_or_qa()
def practice_session(attempt_id=None):
    qa = get_qa_screen()
    user = _current_user_or_none()
    att = _find_attempt(attempt_id, user) if attempt_id else None
    vm = build_practice_session_vm(user, attempt=att, qa_screen=qa)
    return render_template('omr/practice_session.html', vm=vm)


@student_ui_bp.route('/practice/summary')
@student_ui_bp.route('/practice/summary/<attempt_id>')
@require_auth_or_qa()
def practice_summary(attempt_id=None):
    qa = get_qa_screen()
    user = _current_user_or_none()
    att = _find_attempt(attempt_id, user) if attempt_id else None
    vm = build_practice_summary_vm(user, attempt=att, qa_screen=qa)
    return render_template('omr/practice_summary.html', vm=vm)


@student_ui_bp.route('/history')
@require_auth_or_qa()
def history():
    qa = get_qa_screen()
    vm = build_history_vm(_current_user_or_none(), qa_screen=qa)
    return render_template('omr/history.html', vm=vm)


# ==================== MOCKS, PROCTORING & EXAM ====================

@student_ui_bp.route('/mocks')
@require_auth_or_qa()
def mocks():
    qa = get_qa_screen()
    vm = build_mocks_vm(_current_user_or_none(), qa_screen=qa)
    return render_template('omr/mocks.html', vm=vm)


@student_ui_bp.route('/mocks/<mock_id>/instructions')
@require_auth_or_qa()
def mock_instructions(mock_id):
    qa = get_qa_screen()
    ex = None if qa else _find_assessment(mock_id)
    vm = build_exam_instructions_vm(_current_user_or_none(), assessment=ex, qa_screen=qa)
    return render_template('omr/exam_instructions.html', vm=vm)


@student_ui_bp.route('/mocks/<mock_id>/preparing')
@require_auth_or_qa()
def mock_preparing(mock_id):
    qa = get_qa_screen()
    ex = None if qa else _find_assessment(mock_id)
    vm = build_exam_instructions_vm(_current_user_or_none(), assessment=ex, qa_screen=qa)
    return render_template('omr/exam_loading.html', vm=vm)


@student_ui_bp.route('/mocks/<mock_id>/proctoring')
@require_auth_or_qa()
def mock_proctoring(mock_id):
    qa = get_qa_screen()
    ex = None if qa else _find_assessment(mock_id)
    vm = build_proctoring_vm(_current_user_or_none(), assessment=ex, mode='consent', qa_screen=qa)
    return render_template('omr/proctoring.html', vm=vm)


@student_ui_bp.route('/mocks/<mock_id>/proctoring/checks')
@require_auth_or_qa()
def mock_proctoring_checks(mock_id):
    qa = get_qa_screen()
    ex = None if qa else _find_assessment(mock_id)
    vm = build_proctoring_vm(_current_user_or_none(), assessment=ex, mode='checks', qa_screen=qa)
    return render_template('omr/proctoring.html', vm=vm)


@student_ui_bp.route('/exam/<attempt_id>')
@require_auth_or_qa()
def exam_take(attempt_id):
    qa = get_qa_screen()
    user = _current_user_or_none()
    if qa:
        vm = build_exam_take_vm(user, attempt=None, qa_screen=qa)
        return render_template('omr/exam_take.html', vm=vm)

    att = _find_attempt(attempt_id, user)
    if not att:
        abort(404)
    if att.mode == 'practice':
        vm = build_practice_session_vm(user, attempt=att)
        return render_template('omr/practice_session.html', vm=vm)
    if att.status in ('submitted', 'timed_out') and request.args.get('state') != 'timeup':
        return redirect(url_for('student_ui.result_detail', attempt_id=att.id))
    ensure_attempt_not_expired(att)
    rem = _server_remaining_seconds(att)
    vm = build_exam_take_vm(user, attempt=att, time_remaining=rem)
    return render_template('omr/exam_take.html', vm=vm)


# ==================== RESULTS, ANALYTICS & WEAK AREAS ====================

@student_ui_bp.route('/results/<attempt_id>')
@require_auth_or_qa()
def result_detail(attempt_id):
    qa = get_qa_screen()
    user = _current_user_or_none()
    att = None if qa else _find_attempt(attempt_id, user)
    vm = build_result_vm(user, attempt=att, qa_screen=qa)
    return render_template('omr/result.html', vm=vm)


@student_ui_bp.route('/results/<attempt_id>/review')
@require_auth_or_qa()
def result_review(attempt_id):
    qa = get_qa_screen()
    user = _current_user_or_none()
    att = None if qa else _find_attempt(attempt_id, user)
    vm = build_review_vm(user, attempt=att, qa_screen=qa)
    return render_template('omr/review.html', vm=vm)


@student_ui_bp.route('/results/<attempt_id>/proctoring')
@require_auth_or_qa()
def result_proctoring(attempt_id):
    qa = get_qa_screen()
    user = _current_user_or_none()
    att = None if qa else _find_attempt(attempt_id, user)
    vm = build_proctoring_vm(user, attempt=att, mode='report', qa_screen=qa)
    return render_template('omr/proctoring.html', vm=vm)


@student_ui_bp.route('/performance')
@require_auth_or_qa()
def performance():
    qa = get_qa_screen()
    vm = build_performance_vm(_current_user_or_none(), qa_screen=qa)
    return render_template('omr/performance.html', vm=vm)


@student_ui_bp.route('/weak-areas')
@require_auth_or_qa()
def weak_areas():
    qa = get_qa_screen()
    vm = build_weak_areas_vm(_current_user_or_none(), qa_screen=qa)
    return render_template('omr/weak_areas.html', vm=vm)


@student_ui_bp.route('/weak-areas/<int:topic_id>')
@require_auth_or_qa()
def weak_area_detail(topic_id):
    qa = get_qa_screen()
    vm = build_weak_areas_vm(_current_user_or_none(), topic_id=topic_id, qa_screen=qa)
    return render_template('omr/weak_detail.html', vm=vm)


# ==================== AI, SUBSCRIPTION, KEYPOINTS, NOTIFICATIONS, ACCOUNT ====================

@student_ui_bp.route('/assistant')
@require_auth_or_qa()
def assistant():
    qa = get_qa_screen()
    vm = build_assistant_vm(_current_user_or_none(), qa_screen=qa)
    return render_template('omr/assistant.html', vm=vm)


@student_ui_bp.route('/subscription')
@require_auth_or_qa()
def subscription():
    qa = get_qa_screen()
    vm = build_subscription_vm(_current_user_or_none(), qa_screen=qa)
    return render_template('omr/subscription.html', vm=vm, sub_view='overview')


@student_ui_bp.route('/subscription/checkout')
@require_auth_or_qa()
def subscription_checkout():
    qa = get_qa_screen()
    vm = build_subscription_vm(_current_user_or_none(), qa_screen=qa)
    return render_template('omr/subscription.html', vm=vm, sub_view='checkout')


@student_ui_bp.route('/subscription/verifying')
@require_auth_or_qa()
def subscription_verifying():
    qa = get_qa_screen()
    vm = build_subscription_vm(_current_user_or_none(), qa_screen=qa)
    return render_template('omr/subscription.html', vm=vm, sub_view='verifying')


@student_ui_bp.route('/subscription/success')
@require_auth_or_qa()
def subscription_success():
    qa = get_qa_screen()
    vm = build_subscription_vm(_current_user_or_none(), qa_screen=qa)
    return render_template('omr/subscription.html', vm=vm, sub_view='success')


@student_ui_bp.route('/subscription/failed')
@require_auth_or_qa()
def subscription_failed():
    qa = get_qa_screen()
    vm = build_subscription_vm(_current_user_or_none(), qa_screen=qa)
    return render_template('omr/subscription.html', vm=vm, sub_view='failed')


@student_ui_bp.route('/subscription/expired')
@require_auth_or_qa()
def subscription_expired():
    qa = get_qa_screen()
    vm = build_subscription_vm(_current_user_or_none(), qa_screen=qa)
    return render_template('omr/subscription.html', vm=vm, sub_view='expired')


@student_ui_bp.route('/keypoints')
@require_auth_or_qa()
def keypoints():
    qa = get_qa_screen()
    vm = build_keypoints_vm(_current_user_or_none(), qa_screen=qa)
    return render_template('omr/keypoints.html', vm=vm)


@student_ui_bp.route('/notifications')
@require_auth_or_qa()
def notifications():
    qa = get_qa_screen()
    vm = build_notifications_vm(_current_user_or_none(), qa_screen=qa)
    return render_template('omr/notifications.html', vm=vm)


@student_ui_bp.route('/notifications/mark-all-read', methods=['POST'])
@require_auth()
def notifications_mark_all():
    Notification.query.filter_by(user_id=g.current_user.id, is_read=False).update({'is_read': True})
    db.session.commit()
    return jsonify({'ok': True})


@student_ui_bp.route('/account')
@require_auth_or_qa()
def account():
    qa = get_qa_screen()
    vm = build_account_vm(_current_user_or_none(), qa_screen=qa)
    return render_template('omr/account.html', vm=vm)


# ==================== DEV-ONLY 72-SCREEN QA INDEX ====================

QA_SCREEN_CATALOG = [
    ('L-d-landing', 'Landing page, desktop 1440', '/?qa=L-d-landing', '1440x900'),
    ('L-m-landing', 'Landing page, mobile 393', '/?qa=L-m-landing', '393x852'),
    ('L-m-landing-fold', 'Landing mobile, first screen with sticky CTA', '/?qa=L-m-landing-fold&state=fold', '393x852'),
    ('M-01-register', 'Register (Mobile)', '/register?qa=M-01-register', '393x852'),
    ('D-01-register', 'Register (Desktop)', '/register?qa=D-01-register', '1440x900'),
    ('M-02-login', 'Log in (Mobile)', '/login?qa=M-02-login', '393x852'),
    ('M-02b-login-error', 'Log in, error state', '/login?qa=M-02b-login-error&state=error', '393x852'),
    ('D-02-login', 'Log in (Desktop)', '/login?qa=D-02-login', '1440x900'),
    ('M-03-forgot', 'Forgot password', '/forgot-password?qa=M-03-forgot', '393x852'),
    ('M-03b-reset-sent', 'Reset link sent', '/forgot-password?qa=M-03b-reset-sent&state=sent', '393x852'),
    ('M-04-verify', 'Verify email (Mobile)', '/verify-email?qa=M-04-verify', '393x852'),
    ('D-04-verify', 'Verify email (Desktop)', '/verify-email?qa=D-04-verify', '1440x900'),
    ('M-05-link-ies', 'Link IES account', '/link-ies?qa=M-05-link-ies', '393x852'),
    ('M-06-onb-category', 'Choose exam category', '/onboarding/category?qa=M-06-onb-category', '393x852'),
    ('M-07-onb-session', 'Academic session', '/onboarding/session?qa=M-07-onb-session', '393x852'),
    ('M-08-onb-subjects', 'Subject selection (Mobile)', '/onboarding/subjects?qa=M-08-onb-subjects', '393x852'),
    ('D-08-onb-subjects', 'Subject selection (Desktop)', '/onboarding/subjects?qa=D-08-onb-subjects', '1440x900'),
    ('M-09-onb-access', 'Access check (entitlement found)', '/onboarding/access?qa=M-09-onb-access', '393x852'),
    ('M-09b-onb-ready', 'First run: ready', '/onboarding/ready?qa=M-09b-onb-ready', '393x852'),
    ('M-10-dashboard', 'Dashboard (Mobile)', '/dashboard?qa=M-10-dashboard', '393x852'),
    ('D-10-dashboard', 'Dashboard (Desktop)', '/dashboard?qa=D-10-dashboard', '1440x900'),
    ('M-20-practice-home', 'Practice home', '/practice?qa=M-20-practice-home', '393x852'),
    ('M-21-topics', 'Topic selection (Mobile)', '/practice/topics?qa=M-21-topics', '393x852'),
    ('M-22-practice-setup', 'Practice setup (sheet)', '/practice/topics?qa=M-22-practice-setup&state=setup', '393x852'),
    ('D-21-topics', 'Subject & topic selection + setup', '/practice/topics?qa=D-21-topics', '1440x900'),
    ('M-23-practice-q', 'Practice question, feedback shown (Mobile)', '/practice/session?qa=M-23-practice-q', '393x852'),
    ('D-23-practice-q', 'Practice question, feedback shown (Desktop)', '/practice/session?qa=D-23-practice-q', '1440x900'),
    ('M-24-practice-numerical', 'Numerical question type', '/practice/session?qa=M-24-practice-numerical&state=numerical', '393x852'),
    ('M-24b-practice-fillgap', 'Fill-in-the-gap + True/False', '/practice/session?qa=M-24b-practice-fillgap&state=fillgap', '393x852'),
    ('M-25-practice-summary', 'Practice summary', '/practice/summary?qa=M-25-practice-summary', '393x852'),
    ('M-26-history', 'Exam & practice history', '/history?qa=M-26-history', '393x852'),
    ('M-30-mocks', 'Mock exams list (Mobile)', '/mocks?qa=M-30-mocks', '393x852'),
    ('D-30-mocks', 'Mock exams list (Desktop)', '/mocks?qa=D-30-mocks', '1440x900'),
    ('M-31-exam-instructions', 'Exam instructions', '/mocks/mock-phy-2/instructions?qa=M-31-exam-instructions', '393x852'),
    ('M-32-exam-loading', 'Preparing paper (loader)', '/mocks/mock-phy-2/preparing?qa=M-32-exam-loading', '393x852'),
    ('M-33-exam', 'Timed exam interface (Mobile)', '/exam/demo-exam?qa=M-33-exam', '393x852'),
    ('M-34-exam-sheet', 'Answer sheet (navigator)', '/exam/demo-exam?qa=M-34-exam-sheet&state=sheet', '393x852'),
    ('D-33-exam', 'Timed exam interface (Desktop)', '/exam/demo-exam?qa=D-33-exam', '1440x900'),
    ('D-36-exam-offline', 'Exam, network interruption (Desktop)', '/exam/demo-exam?qa=D-36-exam-offline&state=offline', '1440x900'),
    ('M-35-exam-submit', 'Submit confirmation', '/exam/demo-exam?qa=M-35-exam-submit&state=submit', '393x852'),
    ('M-36-exam-offline', 'Network interruption (Mobile)', '/exam/demo-exam?qa=M-36-exam-offline&state=offline', '393x852'),
    ('M-37-exam-timeup', 'Time up, auto-submitted', '/exam/demo-exam?qa=M-37-exam-timeup&state=timeup', '393x852'),
    ('D-42-exam-proctored-warning', 'Proctored exam, tab-switch notice', '/exam/demo-exam?qa=D-42-exam-proctored-warning&state=warning', '1440x900'),
    ('M-40-proctor-consent', 'Proctoring rules & consent', '/mocks/mock-chem-3/proctoring?qa=M-40-proctor-consent', '393x852'),
    ('M-41-proctor-checks', 'Camera & pre-exam checks', '/mocks/mock-chem-3/proctoring/checks?qa=M-41-proctor-checks', '393x852'),
    ('D-41-proctor-checks', 'Consent + camera checks (Desktop)', '/mocks/mock-chem-3/proctoring?qa=D-41-proctor-checks', '1440x900'),
    ('M-42-proctor-warning', 'In-exam monitoring notice', '/exam/demo-exam?qa=M-42-proctor-warning&state=warning', '393x852'),
    ('M-43-proctor-report', 'Proctoring report (student view)', '/results/demo-result/proctoring?qa=M-43-proctor-report', '393x852'),
    ('M-50-result', 'Result page (Mobile)', '/results/demo-result?qa=M-50-result', '393x852'),
    ('D-50-result', 'Result page (Desktop)', '/results/demo-result?qa=D-50-result', '1440x900'),
    ('M-51-review', 'Answer review', '/results/demo-result/review?qa=M-51-review', '393x852'),
    ('M-52-performance', 'My Performance (Mobile)', '/performance?qa=M-52-performance', '393x852'),
    ('D-52-performance', 'My Performance (Desktop)', '/performance?qa=D-52-performance', '1440x900'),
    ('M-54-performance-empty', 'Analytics empty state', '/performance?qa=M-54-performance-empty&state=empty', '393x852'),
    ('M-55-weak-areas', 'Weak areas (Mobile)', '/weak-areas?qa=M-55-weak-areas', '393x852'),
    ('D-55-weak-areas', 'Weak areas (Desktop)', '/weak-areas?qa=D-55-weak-areas', '1440x900'),
    ('M-56-weak-detail', 'Weak topic detail', '/weak-areas/101?qa=M-56-weak-detail', '393x852'),
    ('M-57-assistant', 'AI Assistant conversation (Mobile)', '/assistant?qa=M-57-assistant', '393x852'),
    ('M-58-assistant-start', 'AI Assistant start state', '/assistant?qa=M-58-assistant-start&state=start', '393x852'),
    ('D-57-assistant', 'AI Assistant (Desktop)', '/assistant?qa=D-57-assistant', '1440x900'),
    ('M-60-subscription', 'Subscription (Mobile)', '/subscription?qa=M-60-subscription', '393x852'),
    ('D-60-subscription', 'Subscription (Desktop)', '/subscription?qa=D-60-subscription', '1440x900'),
    ('M-61-checkout', 'Get access (paywall / checkout)', '/subscription/checkout?qa=M-61-checkout', '393x852'),
    ('M-62-payment-verifying', 'Payment verifying', '/subscription/verifying?qa=M-62-payment-verifying', '393x852'),
    ('M-63-payment-success', 'Payment success', '/subscription/success?qa=M-63-payment-success', '393x852'),
    ('M-64-payment-failed', 'Payment failed', '/subscription/failed?qa=M-64-payment-failed', '393x852'),
    ('M-65-expired', 'Access expired (gate)', '/subscription/expired?qa=M-65-expired', '393x852'),
    ('M-66-keypoints', 'Keypoints library (Mobile)', '/keypoints?qa=M-66-keypoints', '393x852'),
    ('D-66-keypoints', 'Keypoints library (Desktop)', '/keypoints?qa=D-66-keypoints', '1440x900'),
    ('M-67-notifications', 'Notifications', '/notifications?qa=M-67-notifications', '393x852'),
    ('M-68-account', 'My Account & settings (Mobile)', '/account?qa=M-68-account', '393x852'),
    ('D-68-account', 'My Account: profile & settings (Desktop)', '/account?qa=D-68-account', '1440x900'),
]


@student_ui_bp.route('/_design')
def design_index():
    if not is_qa_allowed():
        abort(404)
    screens = [{'id': i, 'title': t, 'url': u, 'viewport': v} for i, t, u, v in QA_SCREEN_CATALOG]
    return render_template('omr/design_index.html', screens=screens)


# ==================== LEGAL & HELP PAGES (ZERO DEAD LINKS) ====================

@student_ui_bp.route('/privacy')
def privacy_notice():
    return render_template(
        'omr/info_page.html',
        slug='privacy',
        eyebrow='Legal · Privacy',
        page_title='Privacy Notice',
        subtitle='How IGLOBALS Educational Services collects, uses, and protects your data on iTEST under the Nigeria Data Protection Act (NDPA).',
        updated='December 2026',
        sections=[
            ('01', 'What we collect', 'We only collect information required to run your JUPEB or IJMB preparation account and keep your practice and mock exam history accurate.', [
                'Account details shared via your IGLOBALS Central Account (ICA): full name, email address, phone number, and linked IES Keypoints package entitlement.',
                'Academic setup: exam category (JUPEB or IJMB), academic session, and registered subjects.',
                'Assessment data: your answers, timestamps, scores, accuracy metrics, and topic-level diagnostic bands.',
                'Payment verification records: package reference and verification status from IES. We never store your debit card number or banking PIN.',
            ]),
            ('02', 'How we use your data', 'Your data powers your personal study dashboard and never gets sold to third-party advertisers.', [
                'Calculate dual Score and Accuracy metrics and identify weak syllabus topics after you answer enough questions.',
                'Sync your Keypoints eBook package with iTEST so you never pay twice for the same academic year.',
                'Autosave timed exam responses locally and on our server so network interruptions do not cost you a sitting.',
            ]),
            ('03', 'Camera proctoring data', 'Practice sessions never use your camera. Camera monitoring only applies to explicitly labelled proctored mock exams after you give consent.', [
                'Pre-exam camera previews are local to your browser and are not recorded until you start the paper.',
                'Monitoring events are time-stamped for human review and automatically deleted under the IES retention schedule.',
            ]),
            ('04', 'Your rights', 'You stay in control of your study data at all times.', [
                'Request a copy of your account and assessment history from My Account or by emailing support@iglobals.ng.',
                'Update your subjects, session, or contact details at any time without losing your past results.',
                'Request permanent account deletion, subject to statutory payment-record retention.',
            ]),
        ],
    )


@student_ui_bp.route('/terms')
def terms_of_use():
    return render_template(
        'omr/info_page.html',
        slug='terms',
        eyebrow='Legal · Terms',
        page_title='Terms of Use',
        subtitle='The clear rules for using iTEST by IGLOBALS Technology Inc. and IGLOBALS Educational Services (IES).',
        updated='December 2026',
        sections=[
            ('01', 'Preparation platform disclaimer', 'iTEST is an independent A-Level examination preparation and practice platform.', [
                'iTEST is not an official JUPEB or IJMB examination body and does not certify results or award qualifications.',
                'Mock exam scores and weak-area bands are diagnostic study indicators based strictly on your completed questions.',
            ]),
            ('02', 'Accounts and IES packages', 'One IGLOBALS Central Account (ICA) opens both IES Keypoints and iTEST.', [
                'Your Keypoints + iTEST package runs for the academic session stated on your receipt and expires automatically on that date.',
                'Sharing login credentials, scraping question banks, or redistributing Keypoints content violates these terms and may suspend access.',
            ]),
            ('03', 'Timed exams and server clock', 'Mock exams simulate real examination hall timing.', [
                'The exam countdown is maintained by our server; refreshing or closing your tab does not pause the clock.',
                'Unanswered questions at 00:00 are automatically submitted alongside all saved answers.',
            ]),
            ('04', 'AI Academic Assistant', 'The AI assistant explains concepts using Keypoints and verified answer keys.', [
                'AI explanations are study aids and can occasionally make mistakes; official marking always follows IES-verified answer keys.',
            ]),
        ],
    )


@student_ui_bp.route('/proctoring-policy')
def proctoring_policy():
    return render_template(
        'omr/info_page.html',
        slug='proctoring-policy',
        eyebrow='Integrity · Proctoring',
        page_title='Proctoring Policy',
        subtitle='How optional camera monitoring works on designated mock exams: transparent, consent-first, and human-reviewed.',
        updated='December 2026',
        sections=[
            ('01', 'When proctoring is used', 'Practice sessions and standard timed papers never turn on your camera.', [
                'Only mock exams explicitly marked "Proctored" request camera access, and you can always choose unproctored practice instead.',
                'You see the exact rules and a live preview before anything starts.',
            ]),
            ('02', 'What is checked', 'During a proctored mock, the system notes basic exam-hall signals:', [
                'Whether one face remains in view, or if a second face enters the frame.',
                'Leaving the exam browser tab or window losing focus.',
            ]),
            ('03', 'A flag is a note, never a verdict', 'Automated signals never accuse you of cheating or cancel your score on their own.', [
                'Every logged event is time-stamped and visible to you in your own Monitoring Report.',
                'If a human reviewer ever needs clarification, we notify you directly in the app.',
            ]),
        ],
    )


@student_ui_bp.route('/help')
def help_centre():
    return render_template(
        'omr/info_page.html',
        slug='help',
        eyebrow='Support · Help Centre',
        page_title='Help & Support',
        subtitle='Quick answers on linking your IES Keypoints account, sitting mocks on unstable networks, and understanding your scores.',
        updated='December 2026',
        sections=[
            ('01', 'Already bought IES Keypoints?', 'You do not need to pay again for iTEST.', [
                'Click "Continue with your IES account" on the login page using the exact email or phone number on your Keypoints purchase.',
                'If your package does not appear immediately, visit /link-ies or email support@iglobals.ng with your payment reference.',
            ]),
            ('02', 'Score vs. Accuracy', 'iTEST always displays both numbers together so nothing is hidden.', [
                'Score = correct answers divided by total questions on the paper (e.g. 35 of 50 = 70%).',
                'Accuracy = correct answers divided by questions you actually attempted (e.g. 35 of 45 = 77.8%).',
            ]),
            ('03', 'Network dropped during a mock?', 'Stay calm and keep answering.', [
                'Every tap saves immediately to your device and syncs automatically once your connection returns.',
                'The countdown stays accurate on our server so your remaining time never drifts.',
            ]),
            ('04', 'Weak-area bands not showing yet?', 'iTEST never guesses from too few answers.', [
                'Complete at least 15 questions in a topic to unlock its diagnostic band (Strong, Good, Needs work, or Weak).',
            ]),
        ],
    )
