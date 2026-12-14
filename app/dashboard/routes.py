"""Student Application Views (PRD 4.2 - 4.12 & Section 6) rendered with the OMR design system."""
from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from app.auth.decorators import require_auth
from app.extensions import db
from app.models import Assessment, AssessmentAttempt
from app.sessions.routes import _server_remaining_seconds, ensure_attempt_not_expired
from app.services.omr_viewmodels import (
    build_account_vm,
    build_assistant_vm,
    build_dashboard_vm,
    build_exam_instructions_vm,
    build_exam_take_vm,
    build_mocks_vm,
    build_performance_vm,
    build_practice_session_vm,
    build_practice_topics_vm,
    build_result_vm,
    build_weak_areas_vm,
)
from app.users.service import refresh_didit_status

dashboard_bp = Blueprint('dashboard', __name__, url_prefix='/dashboard')


def _redirect_if_admin():
    if g.current_user.role in ('platform_admin', 'content_admin'):
        return redirect(url_for('admin_bp.home'))
    return None


@dashboard_bp.route('/')
@require_auth()
def index():
    redir = _redirect_if_admin()
    if redir:
        return redir
    vm = build_dashboard_vm(g.current_user)
    return render_template('omr/dashboard.html', vm=vm)


@dashboard_bp.route('/practice')
@require_auth()
def practice():
    redir = _redirect_if_admin()
    if redir:
        return redir
    sid = request.args.get('subject_id', type=int)
    tid = request.args.get('topic_id', type=int)
    vm = build_practice_topics_vm(g.current_user, subject_id=sid, preselect_topic_id=tid)
    return render_template('omr/practice_topics.html', vm=vm)


@dashboard_bp.route('/exams')
@require_auth()
def exams():
    redir = _redirect_if_admin()
    if redir:
        return redir
    vm = build_mocks_vm(g.current_user)
    return render_template('omr/mocks.html', vm=vm)


@dashboard_bp.route('/exams/<assessment_id>/pre')
@require_auth()
def pre_exam(assessment_id):
    assessment = db.session.get(Assessment, assessment_id)
    if not assessment or assessment.status != 'published':
        flash('This examination is not currently available.', 'error')
        return redirect(url_for('dashboard.exams'))
    vm = build_exam_instructions_vm(g.current_user, assessment=assessment)
    return render_template('omr/exam_instructions.html', vm=vm)


@dashboard_bp.route('/sessions/<attempt_id>/take')
@require_auth()
def session_take(attempt_id):
    attempt = AssessmentAttempt.query.filter_by(id=attempt_id, user_id=g.current_user.id).first()
    if not attempt:
        flash('Examination session not found.', 'error')
        return redirect(url_for('dashboard.index'))

    attempt = ensure_attempt_not_expired(attempt)
    if attempt.status in ('submitted', 'timed_out'):
        return redirect(url_for('dashboard.view_result', attempt_id=attempt.id))

    if attempt.mode == 'practice':
        vm = build_practice_session_vm(g.current_user, attempt=attempt)
        return render_template('omr/practice_session.html', vm=vm)

    vm = build_exam_take_vm(g.current_user, attempt=attempt, time_remaining=_server_remaining_seconds(attempt))
    return render_template('omr/exam_take.html', vm=vm)


@dashboard_bp.route('/sessions/<attempt_id>/result')
@require_auth()
def view_result(attempt_id):
    attempt = db.session.get(AssessmentAttempt, attempt_id)
    if not attempt:
        flash('Result not found.', 'error')
        return redirect(url_for('dashboard.index'))

    is_admin = g.current_user.role in ('platform_admin', 'content_admin')
    if attempt.user_id != g.current_user.id and not is_admin:
        flash('Unauthorized to view this result.', 'error')
        return redirect(url_for('dashboard.index'))

    if attempt.status == 'in_progress':
        return redirect(url_for('dashboard.session_take', attempt_id=attempt.id))

    vm = build_result_vm(g.current_user, attempt=attempt)
    return render_template('omr/result.html', vm=vm)


@dashboard_bp.route('/performance')
@require_auth()
def performance():
    redir = _redirect_if_admin()
    if redir:
        return redir
    vm = build_performance_vm(g.current_user)
    return render_template('omr/performance.html', vm=vm)


@dashboard_bp.route('/weak-areas')
@require_auth()
def weak_areas():
    redir = _redirect_if_admin()
    if redir:
        return redir
    vm = build_weak_areas_vm(g.current_user)
    return render_template('omr/weak_areas.html', vm=vm)


@dashboard_bp.route('/ai-assistant')
@require_auth()
def ai_assistant():
    redir = _redirect_if_admin()
    if redir:
        return redir
    vm = build_assistant_vm(g.current_user)
    return render_template('omr/assistant.html', vm=vm)


@dashboard_bp.route('/settings')
@require_auth()
def settings():
    vm = build_account_vm(g.current_user)
    return render_template('omr/account.html', vm=vm)


@dashboard_bp.route('/verification/complete')
@require_auth()
def verification_complete():
    user = refresh_didit_status(g.current_user)
    nxt = request.args.get('next') or ''
    nxt = nxt if nxt.startswith('/') and not nxt.startswith('//') else None
    if user.liveness_status == 'completed':
        flash('Identity verified successfully.', 'success')
        return redirect(nxt or url_for('dashboard.settings'))
    flash('Identity verification status updated.', 'info')
    return redirect(url_for('dashboard.settings'))
