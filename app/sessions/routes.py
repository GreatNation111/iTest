"""CBT Session engine: start, sync, flag-for-review, submit & Phase 3 proctoring hooks."""
import random
import uuid
from datetime import datetime, timedelta, timezone
from flask import Blueprint, g, jsonify, request

from app.assessments.routes import build_question_snapshot
from app.auth.decorators import require_auth
from app.extensions import db
from app.models import Assessment, AssessmentAttempt, ProctoringEvent, Question
from app.services.config_service import get_bool_setting
from app.services.entitlement_service import check_timed_assessment_access
from app.services.scoring_service import finalize_attempt, grade_response, resolve_correct_display
from app.utils.sanitize import sanitize_questions_for_client

sessions_bp = Blueprint('sessions', __name__, url_prefix='/api/sessions')


def _naive_utc(dt):
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def ensure_attempt_not_expired(attempt: AssessmentAttempt) -> AssessmentAttempt:
    """Authoritative server-side deadline guard."""
    if attempt.status != 'in_progress' or not attempt.deadline:
        return attempt
    deadline = _naive_utc(attempt.deadline)
    if deadline and datetime.utcnow() > deadline:
        finalize_attempt(attempt, reason='timeout')
    return attempt


def _server_remaining_seconds(attempt: AssessmentAttempt):
    if not attempt.deadline:
        return None
    deadline = _naive_utc(attempt.deadline)
    return max(0, int((deadline - datetime.utcnow()).total_seconds()))


@sessions_bp.route('/start', methods=['POST'])
@require_auth(redirect_on_fail=False)
def start_session():
    data = request.get_json(silent=True) or {}
    assessment_id = data.get('assessment_id') or data.get('exam_id')
    if not assessment_id:
        return jsonify({'error': 'assessment_id is required.'}), 400

    assessment = db.session.get(Assessment, str(assessment_id))
    if not assessment or assessment.status != 'published':
        return jsonify({'error': 'This examination is not currently available.'}), 404

    # Resume existing in-progress attempt if not expired
    existing = AssessmentAttempt.query.filter_by(
        user_id=g.current_user.id,
        assessment_id=assessment.id,
        status='in_progress',
    ).order_by(AssessmentAttempt.started_at.desc()).first()

    if existing:
        existing = ensure_attempt_not_expired(existing)
        if existing.status == 'in_progress':
            return jsonify({
                'success': True,
                'resumed': True,
                'attempt_id': existing.id,
                'redirect_url': f'/dashboard/sessions/{existing.id}/take',
                'time_remaining_seconds': _server_remaining_seconds(existing),
                'questions': sanitize_questions_for_client(existing.question_snapshot),
                'draft_answers': existing.draft_answers or {},
                'flagged_questions': existing.flagged_questions or [],
            }), 200

    access = check_timed_assessment_access(g.current_user, assessment)
    if not access['allowed']:
        code = 402 if access.get('upgrade_required') else 403
        return jsonify({'error': access['reason'], 'upgrade_required': bool(access.get('upgrade_required'))}), code

    # Collect published questions attached to assessment (or dynamic topic pool if none attached)
    q_rows = [item.question for item in assessment.items if item.question and item.question.review_status == 'published']
    if not q_rows:
        alloc = assessment.question_allocation or {}
        q_query = Question.query.filter_by(subject_id=assessment.subject_id, review_status='published')
        if alloc.get('topic_ids'):
            q_query = q_query.filter(Question.topic_id.in_(alloc['topic_ids']))
        q_rows = q_query.all()
        random.shuffle(q_rows)
        q_rows = q_rows[: (assessment.total_questions or 20)]

    if not q_rows:
        return jsonify({'error': 'This examination has no published questions yet.'}), 400

    if assessment.randomize_questions:
        random.shuffle(q_rows)

    snapshots = [build_question_snapshot(q, randomize_options=assessment.randomize_options) for q in q_rows]
    # Apply per-assessment marks override if configured
    override_map = {item.question_id: float(item.marks_override) for item in assessment.items if item.marks_override is not None}
    for s in snapshots:
        if s['id'] in override_map:
            s['marks'] = override_map[s['id']]

    q_order = [s['id'] for s in snapshots]
    prev_count = AssessmentAttempt.query.filter(
        AssessmentAttempt.user_id == g.current_user.id,
        AssessmentAttempt.assessment_id == assessment.id,
        AssessmentAttempt.status.in_(['submitted', 'timed_out']),
    ).count()

    now = datetime.utcnow()
    duration = assessment.duration_minutes or 60
    deadline = now + timedelta(minutes=duration)
    avail_until = _naive_utc(assessment.available_until)
    if avail_until and avail_until < deadline:
        deadline = avail_until

    attempt = AssessmentAttempt(
        id=uuid.uuid4().hex,
        user_id=g.current_user.id,
        assessment_id=assessment.id,
        mode=assessment.assessment_type if assessment.assessment_type in ('timed', 'mock') else 'timed',
        category_id=assessment.category_id,
        subject_id=assessment.subject_id,
        academic_session_id=assessment.academic_session_id,
        title=assessment.title,
        attempt_number=prev_count + 1,
        status='in_progress',
        started_at=now,
        deadline=deadline,
        question_order=q_order,
        question_snapshot=snapshots,
        draft_answers={},
        flagged_questions=[],
        total_questions=len(snapshots),
    )
    db.session.add(attempt)
    db.session.commit()

    return jsonify({
        'success': True,
        'attempt_id': attempt.id,
        'redirect_url': f'/dashboard/sessions/{attempt.id}/take',
        'time_remaining_seconds': _server_remaining_seconds(attempt),
        'questions': sanitize_questions_for_client(snapshots),
    }), 201


@sessions_bp.route('/<attempt_id>/sync', methods=['PUT'])
@require_auth(redirect_on_fail=False)
def sync_session(attempt_id):
    attempt = AssessmentAttempt.query.filter_by(id=attempt_id, user_id=g.current_user.id).first()
    if not attempt:
        return jsonify({'error': 'Assessment session not found.'}), 404

    attempt = ensure_attempt_not_expired(attempt)
    if attempt.status != 'in_progress':
        return jsonify({'error': 'Session has already ended.', 'expired': True, 'result_url': f'/dashboard/sessions/{attempt.id}/result'}), 400

    data = request.get_json(silent=True) or {}
    if isinstance(data.get('answers'), dict):
        attempt.draft_answers = data['answers']
    elif isinstance(data.get('answers'), list):
        # Accept array format [{question_id, selected_option}] for compatibility
        mapped = dict(attempt.draft_answers or {})
        for item in data['answers']:
            qid = str(item.get('question_id') or '')
            if qid:
                mapped[qid] = {
                    'value': item.get('selected_option', item.get('value')),
                    'answered_at': item.get('answered_at') or datetime.utcnow().isoformat(),
                }
        attempt.draft_answers = mapped

    if isinstance(data.get('flagged_questions'), list):
        attempt.flagged_questions = list(dict.fromkeys(str(q) for q in data['flagged_questions']))

    db.session.commit()
    return jsonify({
        'success': True,
        'time_remaining_seconds': _server_remaining_seconds(attempt),
    })


@sessions_bp.route('/<attempt_id>/flag-question', methods=['POST'])
@require_auth(redirect_on_fail=False)
def toggle_flag_question(attempt_id):
    attempt = AssessmentAttempt.query.filter_by(id=attempt_id, user_id=g.current_user.id).first()
    if not attempt or attempt.status != 'in_progress':
        return jsonify({'error': 'Active session not found.'}), 404

    data = request.get_json(silent=True) or {}
    qid = str(data.get('question_id') or '').strip()
    if not qid:
        return jsonify({'error': 'question_id required.'}), 400

    flagged = list(attempt.flagged_questions or [])
    if qid in flagged:
        flagged.remove(qid)
        is_flagged = False
    else:
        flagged.append(qid)
        is_flagged = True

    attempt.flagged_questions = flagged
    db.session.commit()
    return jsonify({'success': True, 'is_flagged': is_flagged, 'flagged_questions': flagged})


@sessions_bp.route('/<attempt_id>/check-question', methods=['POST'])
@require_auth(redirect_on_fail=False)
def check_practice_question(attempt_id):
    """Evaluate a single question immediately in Practice Mode ('Show answers as I go').
    Strictly forbidden during timed or mock examinations so active exam keys never leak.
    """
    attempt = AssessmentAttempt.query.filter_by(id=attempt_id, user_id=g.current_user.id).first()
    if not attempt:
        return jsonify({'error': 'Practice session not found.'}), 404
    if attempt.mode != 'practice':
        return jsonify({'error': 'Instant answer checking is disabled during timed examinations.'}), 403

    data = request.get_json(silent=True) or {}
    qid = str(data.get('question_id') or '').strip()
    raw_ans = data.get('answer')
    if not qid:
        return jsonify({'error': 'question_id is required.'}), 400

    q_map = {str(q.get('id')): q for q in (attempt.question_snapshot or [])}
    question = q_map.get(qid)
    if not question:
        return jsonify({'error': 'Question not found in session.'}), 404

    draft = dict(attempt.draft_answers or {})
    if raw_ans is not None and str(raw_ans).strip() != '':
        draft[qid] = {'value': raw_ans, 'answered_at': datetime.utcnow().isoformat()}
        attempt.draft_answers = draft
        db.session.commit()

    is_attempted, is_correct = grade_response(question, raw_ans)
    correct_key = ''
    corr_raw = str(question.get('correct_answer') or '').strip().lower()
    for idx, opt in enumerate(question.get('options') or []):
        oid = str(opt.get('id') or '').strip().lower()
        okey = str(opt.get('key') or '').strip().lower()
        if corr_raw in (oid, okey) and corr_raw != '':
            correct_key = opt.get('key') or (['A', 'B', 'C', 'D', 'E', 'F'][idx] if idx < 6 else str(idx + 1))
            break

    return jsonify({
        'ok': True,
        'question_id': qid,
        'is_attempted': is_attempted,
        'is_correct': is_correct,
        'correct_answer': question.get('correct_answer'),
        'correct_key': correct_key,
        'correct_display': resolve_correct_display(question),
        'explanation': question.get('explanation') or '',
    })


@sessions_bp.route('/<attempt_id>/submit', methods=['POST'])
@require_auth(redirect_on_fail=False)
def submit_session(attempt_id):
    attempt = AssessmentAttempt.query.filter_by(id=attempt_id, user_id=g.current_user.id).first()
    if not attempt:
        return jsonify({'error': 'Assessment session not found.'}), 404

    attempt = ensure_attempt_not_expired(attempt)
    if attempt.status in ('submitted', 'timed_out'):
        return jsonify({
            'success': True,
            'duplicate': True,
            'auto_submitted': attempt.status == 'timed_out',
            'score_pct': float(attempt.score_pct or 0),
            'accuracy_pct': float(attempt.accuracy_pct or 0),
            'result_url': f'/dashboard/sessions/{attempt.id}/result',
        }), 200

    data = request.get_json(silent=True) or {}
    answers = data.get('answers')
    if isinstance(answers, list):
        answers_map = {}
        for item in answers:
            qid = str(item.get('question_id') or '')
            if qid:
                answers_map[qid] = {
                    'value': item.get('selected_option', item.get('value')),
                    'answered_at': item.get('answered_at'),
                }
    elif isinstance(answers, dict):
        answers_map = answers
    else:
        answers_map = attempt.draft_answers or {}

    flagged = data.get('flagged_questions')
    reason = 'timeout' if data.get('reason') == 'timeout' else 'submitted'
    finalize_attempt(attempt, draft_answers=answers_map, flagged_questions=flagged, reason=reason)

    return jsonify({
        'success': True,
        'score_pct': float(attempt.score_pct or 0),
        'accuracy_pct': float(attempt.accuracy_pct or 0),
        'passed': attempt.passed,
        'result_url': f'/dashboard/sessions/{attempt.id}/result',
    }), 200


@sessions_bp.route('/<attempt_id>/proctor/event', methods=['POST'])
@require_auth(redirect_on_fail=False)
def log_proctor_event(attempt_id):
    """PRD 4.13 compliant proctoring logger: records reviewable events without
    automatically disqualifying or force-terminating the examination."""
    attempt = AssessmentAttempt.query.filter_by(id=attempt_id, user_id=g.current_user.id).first()
    if not attempt or attempt.status != 'in_progress':
        return jsonify({'error': 'Active session not found.'}), 404

    if attempt.mode == 'practice':
        return jsonify({'ignored': True}), 200

    proctoring_enabled = get_bool_setting('proctoring_phase_enabled', False) and bool(
        attempt.assessment and attempt.assessment.proctoring_enabled
    )
    if not proctoring_enabled:
        return jsonify({'ignored': True}), 200

    data = request.get_json(silent=True) or {}
    ev_type = (data.get('event_type') or 'tab_switch')[:64]
    severity = data.get('severity') if data.get('severity') in ('info', 'warning', 'high') else 'warning'

    db.session.add(ProctoringEvent(
        attempt_id=attempt.id,
        user_id=g.current_user.id,
        event_type=ev_type,
        severity=severity,
        evidence_metadata=data.get('metadata') or {},
        occurred_at=datetime.utcnow(),
    ))
    attempt.review_outcome = 'flagged_pending_review'
    summary = dict(attempt.proctoring_summary or {})
    summary[ev_type] = summary.get(ev_type, 0) + 1
    attempt.proctoring_summary = summary
    db.session.commit()

    return jsonify({'success': True, 'review_required': True, 'force_submit': False})
