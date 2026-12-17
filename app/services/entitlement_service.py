"""Entitlement evaluation, free-tier metering, and IES Keypoints access."""
from datetime import datetime, timezone
from sqlalchemy import or_

from app.extensions import db
from app.models import AssessmentAttempt, Entitlement, KeypointsResource, StudentResponse, Subject
from app.services.config_service import get_int_setting, get_setting


def _as_naive_utc(dt):
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def claim_pending_entitlements_for_user(user) -> int:
    """Attach pre-signup email-based entitlements (e.g. from IES purchase) to user.id."""
    if not user or not user.email:
        return 0
    email = user.email.strip().lower()
    pending = Entitlement.query.filter(
        Entitlement.email == email,
        Entitlement.user_id.is_(None),
    ).all()
    for ent in pending:
        ent.user_id = user.id
    if pending:
        db.session.flush()
    return len(pending)


def _sync_expired_entitlements(rows: list[Entitlement]) -> None:
    now = datetime.utcnow()
    dirty = False
    for ent in rows:
        exp = _as_naive_utc(ent.expires_at)
        if ent.status == 'active' and exp and exp <= now:
            ent.status = 'expired'
            dirty = True
    if dirty:
        db.session.flush()


def get_student_entitlement_summary(user) -> dict:
    """Compute a student's active entitlements, unlocked subjects, expiry, and
    configured free-tier limits dynamically from PostgreSQL."""
    free_practice_limit = get_int_setting('free_practice_questions_per_subject', 10)
    free_timed_limit = get_int_setting('free_timed_attempts_limit', 1)
    keypoints_base_url = get_setting('ies_keypoints_base_url', 'https://iglobalseducationalservices.org')

    if not user:
        return {
            'has_any_active': False,
            'has_full_access': False,
            'unlocked_category_ids': set(),
            'unlocked_subject_ids': set(),
            'has_keypoints_access': False,
            'nearest_expiry': None,
            'active_entitlements': [],
            'free_practice_limit_per_subject': free_practice_limit,
            'free_timed_limit': free_timed_limit,
            'keypoints_base_url': keypoints_base_url,
            'status_label': 'Free Tier',
        }

    email = (user.email or '').strip().lower()
    rows = Entitlement.query.filter(
        or_(Entitlement.user_id == user.id, Entitlement.email == email),
        Entitlement.status == 'active',
        Entitlement.revoked_at.is_(None),
    ).order_by(Entitlement.expires_at.asc().nullslast()).all()

    _sync_expired_entitlements(rows)
    active = [r for r in rows if r.status == 'active']

    has_full_access = any(r.scope_type == 'platform_all' for r in active)
    unlocked_category_ids = {r.category_id for r in active if r.scope_type == 'category_all' and r.category_id}
    unlocked_subject_ids = {r.subject_id for r in active if r.subject_id}

    if unlocked_category_ids:
        cat_subjects = Subject.query.filter(Subject.category_id.in_(unlocked_category_ids), Subject.is_active.is_(True)).all()
        unlocked_subject_ids.update(s.id for s in cat_subjects)

    if has_full_access:
        all_subjects = Subject.query.filter(Subject.is_active.is_(True)).all()
        unlocked_subject_ids.update(s.id for s in all_subjects)

    expiries = [_as_naive_utc(r.expires_at) for r in active if r.expires_at]
    nearest_expiry = max(expiries) if expiries else None
    has_keypoints = any(r.includes_keypoints for r in active)

    if active:
        sources = {r.source for r in active}
        if 'igs-elibrary' in sources:
            status_label = 'IES Keypoints + iTEST Active'
        elif 'paystack-direct' in sources:
            status_label = 'iTEST Subscription Active'
        else:
            status_label = 'Active Access'
    else:
        status_label = 'Free Tier'

    return {
        'has_any_active': bool(active),
        'has_full_access': has_full_access,
        'unlocked_category_ids': unlocked_category_ids,
        'unlocked_subject_ids': unlocked_subject_ids,
        'has_keypoints_access': has_keypoints,
        'nearest_expiry': nearest_expiry,
        'active_entitlements': active,
        'free_practice_limit_per_subject': free_practice_limit,
        'free_timed_limit': free_timed_limit,
        'keypoints_base_url': keypoints_base_url,
        'status_label': status_label,
    }


def check_practice_access(user, subject_id: int) -> dict:
    """Return access decision and remaining free-tier quota for Practice Mode."""
    if user.role in ('platform_admin', 'content_admin'):
        return {'allowed': True, 'is_paid': True, 'remaining_free': None, 'reason': None}

    summary = get_student_entitlement_summary(user)
    if summary['has_full_access'] or subject_id in summary['unlocked_subject_ids']:
        return {'allowed': True, 'is_paid': True, 'remaining_free': None, 'reason': None}

    limit = summary['free_practice_limit_per_subject']
    if limit <= 0:
        return {
            'allowed': False,
            'is_paid': False,
            'remaining_free': 0,
            'reason': 'This subject requires an active IES Keypoints + iTEST bundle or iTEST subscription.',
        }

    used = StudentResponse.query.filter_by(
        user_id=user.id,
        subject_id=subject_id,
        mode='practice',
        is_attempted=True,
    ).count()
    remaining = max(0, limit - used)
    if remaining <= 0:
        return {
            'allowed': False,
            'is_paid': False,
            'remaining_free': 0,
            'reason': f'You have completed all {limit} free practice questions for this subject. Activate your IES Keypoints + iTEST access to continue.',
        }
    return {'allowed': True, 'is_paid': False, 'remaining_free': remaining, 'reason': None}


def check_timed_assessment_access(user, assessment) -> dict:
    """Check whether a student can enter a formal Timed or Mock Assessment."""
    if user.role in ('platform_admin', 'content_admin'):
        return {'allowed': True, 'reason': None}

    now = datetime.utcnow()
    avail_from = _as_naive_utc(assessment.available_from)
    avail_until = _as_naive_utc(assessment.available_until)
    if avail_from and now < avail_from:
        return {'allowed': False, 'reason': 'This examination is not open yet.'}
    if avail_until and now > avail_until:
        return {'allowed': False, 'reason': 'The availability window for this examination has closed.'}

    summary = get_student_entitlement_summary(user)
    is_unlocked = summary['has_full_access'] or assessment.subject_id in summary['unlocked_subject_ids']

    if not is_unlocked:
        free_timed_limit = summary['free_timed_limit']
        used_timed = AssessmentAttempt.query.filter(
            AssessmentAttempt.user_id == user.id,
            AssessmentAttempt.mode.in_(['timed', 'mock']),
            AssessmentAttempt.status.in_(['submitted', 'timed_out']),
        ).count()
        if free_timed_limit <= 0 or used_timed >= free_timed_limit:
            return {
                'allowed': False,
                'upgrade_required': True,
                'reason': 'Activate an IES Keypoints + iTEST package or subscription to unlock full timed and mock examinations.',
            }

    if not assessment.allow_retake:
        completed = AssessmentAttempt.query.filter(
            AssessmentAttempt.user_id == user.id,
            AssessmentAttempt.assessment_id == assessment.id,
            AssessmentAttempt.status.in_(['submitted', 'timed_out']),
        ).count()
        if completed >= 1:
            return {'allowed': False, 'reason': 'You have already completed your allowed attempt for this examination.'}
    elif assessment.max_attempts:
        completed = AssessmentAttempt.query.filter(
            AssessmentAttempt.user_id == user.id,
            AssessmentAttempt.assessment_id == assessment.id,
            AssessmentAttempt.status.in_(['submitted', 'timed_out']),
        ).count()
        if completed >= assessment.max_attempts:
            return {'allowed': False, 'reason': f'You have reached the maximum {assessment.max_attempts} attempt(s) for this examination.'}

    return {'allowed': True, 'reason': None}


def get_relevant_keypoints_resources(subject_ids: list[int] | None = None, topic_id: int | None = None, limit: int = 8):
    q = KeypointsResource.query.filter_by(is_active=True)
    if topic_id:
        q = q.filter((KeypointsResource.topic_id == topic_id) | (KeypointsResource.topic_id.is_(None)))
    if subject_ids:
        q = q.filter(KeypointsResource.subject_id.in_(subject_ids))
    return q.order_by(KeypointsResource.topic_id.desc().nullslast(), KeypointsResource.id.asc()).limit(limit).all()
