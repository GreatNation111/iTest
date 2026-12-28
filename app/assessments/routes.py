"""Practice Mode generator, Taxonomy lookup, and Assessment catalog APIs."""
import random
import uuid
from datetime import datetime
from flask import Blueprint, current_app, g, jsonify, request
from sqlalchemy.exc import SQLAlchemyError

from app.auth.decorators import require_auth
from app.extensions import db
from app.models import (
    AcademicSession,
    Assessment,
    AssessmentAttempt,
    ExamCategory,
    Question,
    StudentResponse,
    Subject,
    Topic,
)
from app.services.entitlement_service import check_practice_access, get_student_entitlement_summary
from app.utils.sanitize import sanitize_questions_for_client

assessments_bp = Blueprint('assessments', __name__, url_prefix='/api')


def build_question_snapshot(question: Question, randomize_options: bool = True) -> dict:
    opts = [dict(o) for o in (question.options or [])]
    if randomize_options and question.question_type == 'mcq' and len(opts) > 1:
        random.shuffle(opts)
    return {
        '_id': question.id,
        'id': question.id,
        'subject_id': question.subject_id,
        'topic_id': question.topic_id,
        'topic_name': question.topic.name if question.topic else '',
        'text': question.question_text,
        'question_type': question.question_type,
        'options': opts,
        'correct_answer': question.correct_answer,
        'numeric_tolerance': float(question.numeric_tolerance or 0.001),
        'explanation': question.explanation or '',
        'marks': float(question.marks or 1),
        'image_url': question.image_url or '',
        'difficulty': question.difficulty or 'medium',
    }


@assessments_bp.route('/taxonomy/overview', methods=['GET'])
def taxonomy_overview():
    # The one public read-only catalog operation. Keep its database failure
    # responses structured, without exposing exception internals or other APIs.
    try:
        return _taxonomy_overview()
    except SQLAlchemyError:
        from app.landing.public_api import api_problem
        current_app.logger.warning('Public exam taxonomy could not be loaded')
        try:
            db.session.rollback()
        except SQLAlchemyError:
            pass
        return api_problem(503, **{'Retry-After': '30'})


def _taxonomy_overview():
    categories = ExamCategory.query.filter_by(is_active=True).order_by(ExamCategory.display_order.asc()).all()
    sessions = AcademicSession.query.filter_by(is_active=True).order_by(AcademicSession.is_current.desc(), AcademicSession.id.desc()).all()
    subjects = Subject.query.filter_by(is_active=True).order_by(Subject.display_order.asc(), Subject.name.asc()).all()
    topics = Topic.query.filter_by(is_active=True).order_by(Topic.syllabus_order.asc(), Topic.name.asc()).all()

    topics_by_subject = {}
    for t in topics:
        q_count = Question.query.filter_by(topic_id=t.id, review_status='published').count()
        topics_by_subject.setdefault(t.subject_id, []).append({
            'id': t.id,
            'name': t.name,
            'slug': t.slug,
            'published_questions': q_count,
        })

    return jsonify({
        'categories': [{'id': c.id, 'code': c.code, 'name': c.name, 'description': c.description} for c in categories],
        'sessions': [{'id': s.id, 'name': s.name, 'is_current': s.is_current} for s in sessions],
        'subjects': [
            {
                'id': s.id,
                'category_id': s.category_id,
                'code': s.code,
                'name': s.name,
                'catalog_key': s.catalog_key,
                'description': s.description,
                'accent_color': s.accent_color,
                'topics': topics_by_subject.get(s.id, []),
            }
            for s in subjects
        ],
    })


@assessments_bp.route('/practice/start', methods=['POST'])
@require_auth(redirect_on_fail=False)
def start_practice():
    """Create a Practice Mode AssessmentAttempt (no camera/AI proctoring)."""
    data = request.get_json(silent=True) or {}
    retry_attempt_id = data.get('retry_attempt_id')
    missed_only = bool(data.get('missed_only'))

    # Retry workflow
    if retry_attempt_id:
        prev = AssessmentAttempt.query.filter_by(id=retry_attempt_id, user_id=g.current_user.id).first()
        if not prev:
            return jsonify({'error': 'Previous practice session not found.'}), 404
        subject = db.session.get(Subject, prev.subject_id)
        if not subject or not subject.is_active:
            return jsonify({'error': 'Subject is no longer active.'}), 404
        access = check_practice_access(g.current_user, subject.id)
        if not access['allowed']:
            return jsonify({'error': access['reason'], 'upgrade_required': True}), 402

        if missed_only:
            missed_qids = [
                r.question_id for r in StudentResponse.query.filter_by(attempt_id=prev.id, is_correct=False).all()
                if r.question_id
            ]
            q_rows = Question.query.filter(
                Question.id.in_(missed_qids),
                Question.review_status == 'published',
            ).all() if missed_qids else []
            if not q_rows:
                return jsonify({'error': 'No missed questions found to retry.'}), 400
        else:
            q_rows = Question.query.filter(
                Question.id.in_(prev.question_order or []),
                Question.review_status == 'published',
            ).all()
        title = f'{subject.name} — Practice Retry'
        practice_cfg = dict(prev.practice_config or {})
    else:
        try:
            subject_id = int(data.get('subject_id') or 0)
        except (TypeError, ValueError):
            subject_id = 0
        subject = db.session.get(Subject, subject_id)
        if not subject or not subject.is_active:
            return jsonify({'error': 'Please choose an active subject.'}), 400

        access = check_practice_access(g.current_user, subject.id)
        if not access['allowed']:
            return jsonify({'error': access['reason'], 'upgrade_required': True}), 402

        mode_variant = data.get('mode_variant', 'subject')
        raw_topic_ids = data.get('topic_ids') or ([] if not data.get('topic_id') else [data.get('topic_id')])
        topic_ids = [int(tid) for tid in raw_topic_ids if str(tid).isdigit()]
        difficulty = (data.get('difficulty') or '').strip().lower()
        try:
            requested_count = max(1, min(100, int(data.get('question_count') or 10)))
        except (TypeError, ValueError):
            requested_count = 10

        if not access['is_paid'] and access['remaining_free'] is not None:
            requested_count = min(requested_count, access['remaining_free'])

        query = Question.query.filter(
            Question.subject_id == subject.id,
            Question.review_status == 'published',
        )
        if topic_ids and mode_variant in ('topic', 'custom'):
            query = query.filter(Question.topic_id.in_(topic_ids))
        if difficulty in ('easy', 'medium', 'hard'):
            query = query.filter(Question.difficulty == difficulty)

        q_rows = query.all()
        if not q_rows:
            return jsonify({'error': 'No published questions match your selected filters yet.'}), 400

        random.shuffle(q_rows)
        q_rows = q_rows[:requested_count]

        if len(topic_ids) == 1:
            t = db.session.get(Topic, topic_ids[0])
            title = f'{subject.name}: {t.name} Practice' if t else f'{subject.name} Topic Practice'
        elif mode_variant == 'custom':
            title = f'{subject.name} — Custom Practice ({len(q_rows)} Qs)'
        else:
            title = f'{subject.name} — General Practice'

        practice_cfg = {
            'mode_variant': mode_variant,
            'topic_ids': topic_ids,
            'difficulty': difficulty or 'all',
            'question_count': len(q_rows),
        }

    snapshots = [build_question_snapshot(q, randomize_options=True) for q in q_rows]
    q_order = [s['id'] for s in snapshots]
    profile = g.current_user.profile

    attempt = AssessmentAttempt(
        id=uuid.uuid4().hex,
        user_id=g.current_user.id,
        assessment_id=None,
        mode='practice',
        practice_config=practice_cfg,
        category_id=subject.category_id,
        subject_id=subject.id,
        academic_session_id=profile.academic_session_id if profile else None,
        title=title,
        attempt_number=1,
        status='in_progress',
        started_at=datetime.utcnow(),
        deadline=None,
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
        'questions': sanitize_questions_for_client(snapshots),
    }), 201


@assessments_bp.route('/assessments', methods=['GET'])
@require_auth(redirect_on_fail=False)
def list_assessments():
    summary = get_student_entitlement_summary(g.current_user)
    items = Assessment.query.filter_by(status='published').order_by(Assessment.created_at.desc()).all()
    return jsonify({
        'assessments': [
            {
                'id': a.id,
                'title': a.title,
                'slug': a.slug,
                'assessment_type': a.assessment_type,
                'category_code': a.category.code if a.category else '',
                'subject_id': a.subject_id,
                'subject_name': a.subject.name if a.subject else '',
                'duration_minutes': a.duration_minutes,
                'total_questions': len(a.items) or a.total_questions,
                'unlocked': summary['has_full_access'] or a.subject_id in summary['unlocked_subject_ids'],
            }
            for a in items
        ]
    })
