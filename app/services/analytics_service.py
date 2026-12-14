"""SQL-backed Performance Analytics & Weak-Area Identification Engine (PRD 4.9 & 4.10)."""
from datetime import datetime, timedelta
from sqlalchemy import case, func

from app.extensions import db
from app.models import (
    AssessmentAttempt,
    Entitlement,
    KeypointsResource,
    Question,
    StudentResponse,
    StudentSubject,
    Subject,
    Topic,
    User,
)
from app.services.config_service import get_int_setting


def get_weak_area_thresholds() -> dict:
    return {
        'strong_min': get_int_setting('weak_area_strong_min', 80),
        'good_min': get_int_setting('weak_area_good_min', 65),
        'needs_improvement_min': get_int_setting('weak_area_needs_improvement_min', 50),
        'min_questions': get_int_setting('weak_area_min_questions', 5),
    }


def classify_topic_accuracy(accuracy_pct: float, attempted: int, thresholds: dict) -> str:
    if attempted < thresholds['min_questions']:
        return 'insufficient_data'
    if accuracy_pct >= thresholds['strong_min']:
        return 'strong'
    if accuracy_pct >= thresholds['good_min']:
        return 'good'
    if accuracy_pct >= thresholds['needs_improvement_min']:
        return 'needs_improvement'
    return 'weak'


def get_student_analytics(user) -> dict:
    """Compute real analytics across completed assessments & responses.
    Never fabricates statistics when no data exists."""
    thresholds = get_weak_area_thresholds()

    completed_attempts = AssessmentAttempt.query.filter(
        AssessmentAttempt.user_id == user.id,
        AssessmentAttempt.status.in_(['submitted', 'timed_out']),
    ).order_by(AssessmentAttempt.submitted_at.asc()).all()

    total_assessments = len(completed_attempts)
    total_questions_attempted = sum(a.attempted_count or 0 for a in completed_attempts)
    total_correct = sum(a.correct_count or 0 for a in completed_attempts)

    avg_score_pct = round(
        sum(float(a.score_pct or 0) for a in completed_attempts) / total_assessments, 1
    ) if total_assessments > 0 else 0.0
    overall_accuracy_pct = round(
        (total_correct / total_questions_attempted) * 100, 1
    ) if total_questions_attempted > 0 else 0.0

    # Trend delta: compare last 3 attempts vs prior 3
    trend_delta = None
    if len(completed_attempts) >= 4:
        recent_avg = sum(float(a.accuracy_pct or 0) for a in completed_attempts[-3:]) / 3.0
        prior_avg = sum(float(a.accuracy_pct or 0) for a in completed_attempts[-6:-3]) / len(completed_attempts[-6:-3])
        trend_delta = round(recent_avg - prior_avg, 1)

    trend_series = [
        {
            'id': a.id,
            'label': a.submitted_at.strftime('%d %b') if a.submitted_at else '',
            'title': a.title,
            'mode': a.mode,
            'score_pct': float(a.score_pct or 0),
            'accuracy_pct': float(a.accuracy_pct or 0),
            'subject': a.subject.name if a.subject else 'General',
        }
        for a in completed_attempts[-12:]
    ]

    # Registered subjects for this student
    reg_rows = StudentSubject.query.filter_by(user_id=user.id).all()
    reg_subject_ids = [r.subject_id for r in reg_rows]
    subjects_by_id = {
        s.id: s for s in Subject.query.filter(Subject.is_active.is_(True)).all()
    }

    # Per-subject aggregation from attempts + responses
    subj_map = {}
    for sid in reg_subject_ids:
        subj = subjects_by_id.get(sid)
        if subj:
            subj_map[sid] = {
                'subject_id': sid,
                'name': subj.name,
                'code': subj.code,
                'accent_color': subj.accent_color,
                'assessments_count': 0,
                'questions_attempted': 0,
                'correct_count': 0,
                'score_sum': 0.0,
                'avg_score_pct': 0.0,
                'accuracy_pct': 0.0,
                'strongest_topic': None,
                'weakest_topic': None,
            }

    for a in completed_attempts:
        sid = a.subject_id
        if not sid or sid not in subjects_by_id:
            continue
        if sid not in subj_map:
            subj = subjects_by_id[sid]
            subj_map[sid] = {
                'subject_id': sid,
                'name': subj.name,
                'code': subj.code,
                'accent_color': subj.accent_color,
                'assessments_count': 0,
                'questions_attempted': 0,
                'correct_count': 0,
                'score_sum': 0.0,
                'avg_score_pct': 0.0,
                'accuracy_pct': 0.0,
                'strongest_topic': None,
                'weakest_topic': None,
            }
        entry = subj_map[sid]
        entry['assessments_count'] += 1
        entry['questions_attempted'] += (a.attempted_count or 0)
        entry['correct_count'] += (a.correct_count or 0)
        entry['score_sum'] += float(a.score_pct or 0)

    for entry in subj_map.values():
        if entry['assessments_count'] > 0:
            entry['avg_score_pct'] = round(entry['score_sum'] / entry['assessments_count'], 1)
        if entry['questions_attempted'] > 0:
            entry['accuracy_pct'] = round((entry['correct_count'] / entry['questions_attempted']) * 100, 1)

    # Per-topic aggregation from StudentResponse
    topic_rows = db.session.query(
        StudentResponse.subject_id,
        StudentResponse.topic_id,
        func.count(StudentResponse.id).label('attempted'),
        func.sum(case((StudentResponse.is_correct.is_(True), 1), else_=0)).label('correct'),
    ).filter(
        StudentResponse.user_id == user.id,
        StudentResponse.is_attempted.is_(True),
        StudentResponse.topic_id.isnot(None),
    ).group_by(
        StudentResponse.subject_id,
        StudentResponse.topic_id,
    ).all()

    topic_ids = [r.topic_id for r in topic_rows if r.topic_id]
    topics_by_id = {t.id: t for t in Topic.query.filter(Topic.id.in_(topic_ids)).all()} if topic_ids else {}
    kp_rows = KeypointsResource.query.filter(
        KeypointsResource.is_active.is_(True),
        KeypointsResource.topic_id.in_(topic_ids),
    ).all() if topic_ids else []
    kp_by_topic = {}
    for kp in kp_rows:
        kp_by_topic.setdefault(kp.topic_id, []).append(kp)

    topic_analytics = []
    weak_areas = []
    strong_areas = []
    insufficient_topics = []

    for row in topic_rows:
        topic = topics_by_id.get(row.topic_id)
        subj = subjects_by_id.get(row.subject_id)
        if not topic or not subj:
            continue
        attempted = int(row.attempted or 0)
        correct = int(row.correct or 0)
        incorrect = max(0, attempted - correct)
        acc = round((correct / attempted) * 100, 1) if attempted > 0 else 0.0
        status = classify_topic_accuracy(acc, attempted, thresholds)

        rec_msg = None
        if status == 'weak':
            rec_msg = f'Your accuracy in {topic.name} ({acc}%) requires focused revision. Review the core notes and drill 10–15 targeted questions.'
        elif status == 'needs_improvement':
            rec_msg = f'You are building momentum in {topic.name} ({acc}%). Complete another targeted practice set to cross {thresholds["good_min"]}%.'
        elif status == 'insufficient_data':
            needed = max(1, thresholds['min_questions'] - attempted)
            rec_msg = f'Attempt {needed} more question(s) in {topic.name} for a reliable mastery classification.'

        item = {
            'subject_id': subj.id,
            'subject_name': subj.name,
            'subject_code': subj.code,
            'accent_color': subj.accent_color,
            'topic_id': topic.id,
            'topic_name': topic.name,
            'attempted': attempted,
            'correct': correct,
            'incorrect': incorrect,
            'accuracy_pct': acc,
            'status': status,
            'recommendation': rec_msg,
            'keypoints_links': kp_by_topic.get(topic.id, []),
        }
        topic_analytics.append(item)

        if status in ('weak', 'needs_improvement'):
            weak_areas.append(item)
        elif status == 'strong':
            strong_areas.append(item)
        elif status == 'insufficient_data':
            insufficient_topics.append(item)

        # Populate subject strongest/weakest topic
        if subj.id in subj_map and attempted >= thresholds['min_questions']:
            s_entry = subj_map[subj.id]
            if s_entry['strongest_topic'] is None or acc > s_entry['strongest_topic']['accuracy_pct']:
                s_entry['strongest_topic'] = {'name': topic.name, 'accuracy_pct': acc}
            if s_entry['weakest_topic'] is None or acc < s_entry['weakest_topic']['accuracy_pct']:
                s_entry['weakest_topic'] = {'name': topic.name, 'accuracy_pct': acc}

    weak_areas.sort(key=lambda x: (0 if x['status'] == 'weak' else 1, x['accuracy_pct']))
    strong_areas.sort(key=lambda x: -x['accuracy_pct'])
    topic_analytics.sort(key=lambda x: (x['accuracy_pct'], -x['attempted']))

    # Difficulty breakdown
    diff_rows = db.session.query(
        StudentResponse.difficulty,
        func.count(StudentResponse.id).label('attempted'),
        func.sum(case((StudentResponse.is_correct.is_(True), 1), else_=0)).label('correct'),
    ).filter(
        StudentResponse.user_id == user.id,
        StudentResponse.is_attempted.is_(True),
    ).group_by(StudentResponse.difficulty).all()

    difficulty_stats = []
    for d in diff_rows:
        att = int(d.attempted or 0)
        cor = int(d.correct or 0)
        difficulty_stats.append({
            'difficulty': (d.difficulty or 'medium').capitalize(),
            'attempted': att,
            'correct': cor,
            'accuracy_pct': round((cor / att) * 100, 1) if att else 0.0,
        })

    # Actionable recommendations
    recommendations = []
    for wa in weak_areas[:3]:
        recommendations.append({
            'type': 'weak_topic',
            'subject_id': wa['subject_id'],
            'topic_id': wa['topic_id'],
            'title': f"Drill {wa['topic_name']}",
            'subtitle': f"{wa['subject_name']} · {wa['accuracy_pct']}% accuracy ({wa['attempted']} attempted)",
            'reason': wa['recommendation'],
        })
    if not recommendations and reg_subject_ids:
        for sid in reg_subject_ids[:2]:
            s = subjects_by_id.get(sid)
            if s:
                recommendations.append({
                    'type': 'starter_practice',
                    'subject_id': s.id,
                    'topic_id': None,
                    'title': f"Start {s.name} Practice",
                    'subtitle': f"{s.code} · Build baseline topic diagnostics",
                    'reason': f'Attempt at least {thresholds["min_questions"]} questions per topic to unlock weak-area insights.',
                })

    return {
        'total_assessments': total_assessments,
        'total_questions_attempted': total_questions_attempted,
        'total_correct': total_correct,
        'avg_score_pct': avg_score_pct,
        'overall_accuracy_pct': overall_accuracy_pct,
        'trend_delta': trend_delta,
        'trend_series': trend_series,
        'recent_attempts': list(reversed(completed_attempts[-8:])),
        'subject_stats': list(subj_map.values()),
        'topic_analytics': topic_analytics,
        'weak_areas': weak_areas,
        'strong_areas': strong_areas,
        'insufficient_topics': insufficient_topics,
        'difficulty_stats': difficulty_stats,
        'recommendations': recommendations,
        'thresholds': thresholds,
    }


def get_attempt_topic_breakdown(attempt: AssessmentAttempt) -> list[dict]:
    """Compute per-topic accuracy breakdown for a single completed AssessmentAttempt."""
    thresholds = get_weak_area_thresholds()
    rows = db.session.query(
        StudentResponse.topic_id,
        func.count(StudentResponse.id).label('total'),
        func.sum(case((StudentResponse.is_attempted.is_(True), 1), else_=0)).label('attempted'),
        func.sum(case((StudentResponse.is_correct.is_(True), 1), else_=0)).label('correct'),
    ).filter(
        StudentResponse.attempt_id == attempt.id,
    ).group_by(StudentResponse.topic_id).all()

    topic_ids = [r.topic_id for r in rows if r.topic_id]
    topics = {t.id: t for t in Topic.query.filter(Topic.id.in_(topic_ids)).all()} if topic_ids else {}

    breakdown = []
    for r in rows:
        t = topics.get(r.topic_id)
        att = int(r.attempted or 0)
        cor = int(r.correct or 0)
        acc = round((cor / att) * 100, 1) if att > 0 else 0.0
        breakdown.append({
            'topic_id': r.topic_id,
            'topic_name': t.name if t else 'General Topic',
            'total': int(r.total or 0),
            'attempted': att,
            'correct': cor,
            'accuracy_pct': acc,
            'status': classify_topic_accuracy(acc, att, thresholds),
        })
    breakdown.sort(key=lambda x: x['accuracy_pct'])
    return breakdown


def get_admin_overview_metrics() -> dict:
    """Platform-wide KPIs for Admin Overview Dashboard (PRD 5.1)."""
    thirty_days_ago = datetime.utcnow() - timedelta(days=30)

    total_students = User.query.filter_by(role='student').count()
    active_students = User.query.filter(
        User.role == 'student',
        User.is_suspended.is_(False),
        User.last_login_at >= thirty_days_ago,
    ).count()
    active_entitlements = Entitlement.query.filter(
        Entitlement.status == 'active',
        Entitlement.revoked_at.is_(None),
    ).count()
    assessments_completed = AssessmentAttempt.query.filter(
        AssessmentAttempt.status.in_(['submitted', 'timed_out'])
    ).count()
    questions_attempted = int(
        db.session.query(func.coalesce(func.sum(AssessmentAttempt.attempted_count), 0))
        .filter(AssessmentAttempt.status.in_(['submitted', 'timed_out']))
        .scalar() or 0
    )

    popular_subjects = db.session.query(
        Subject.name,
        Subject.code,
        func.count(AssessmentAttempt.id).label('attempts'),
    ).join(AssessmentAttempt, AssessmentAttempt.subject_id == Subject.id).group_by(
        Subject.id, Subject.name, Subject.code
    ).order_by(func.count(AssessmentAttempt.id).desc()).limit(5).all()

    difficult_topics = db.session.query(
        Topic.name.label('topic_name'),
        Subject.name.label('subject_name'),
        func.count(StudentResponse.id).label('attempted'),
        func.sum(case((StudentResponse.is_correct.is_(True), 1), else_=0)).label('correct'),
    ).join(Topic, StudentResponse.topic_id == Topic.id).join(
        Subject, Topic.subject_id == Subject.id
    ).filter(
        StudentResponse.is_attempted.is_(True)
    ).group_by(Topic.id, Topic.name, Subject.name).having(
        func.count(StudentResponse.id) >= 3
    ).all()

    difficult_list = []
    for row in difficult_topics:
        att = int(row.attempted or 0)
        cor = int(row.correct or 0)
        difficult_list.append({
            'topic_name': row.topic_name,
            'subject_name': row.subject_name,
            'attempted': att,
            'accuracy_pct': round((cor / att) * 100, 1) if att else 0.0,
        })
    difficult_list.sort(key=lambda x: x['accuracy_pct'])

    published_questions = Question.query.filter_by(review_status='published').count()
    pending_review_questions = Question.query.filter(
        Question.review_status.in_(['draft', 'under_review', 'approved'])
    ).count()
    placeholder_questions = Question.query.filter_by(is_placeholder=True).count()

    return {
        'total_students': total_students,
        'active_students': active_students,
        'active_entitlements': active_entitlements,
        'assessments_completed': assessments_completed,
        'questions_attempted': questions_attempted,
        'popular_subjects': popular_subjects,
        'difficult_topics': difficult_list[:5],
        'published_questions': published_questions,
        'pending_review_questions': pending_review_questions,
        'placeholder_questions': placeholder_questions,
    }
