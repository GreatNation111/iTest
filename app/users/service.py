"""User profile, subject registration, avatar & Didit KYC services (PostgreSQL)."""
from datetime import datetime
from app.extensions import db
from app.models import AcademicSession, ExamCategory, StudentProfile, StudentSubject, Subject, User


def update_student_academic_setup(user: User, category_id: int, academic_session_id: int,
                                  subject_ids: list[int], phone: str | None = None,
                                  target_score_pct: int | None = None) -> StudentProfile:
    category = db.session.get(ExamCategory, category_id)
    if not category or not category.is_active:
        raise ValueError('Selected examination category is not available.')

    acad_session = db.session.get(AcademicSession, academic_session_id)
    if not acad_session or not acad_session.is_active:
        raise ValueError('Selected academic session is not available.')

    profile = StudentProfile.query.filter_by(user_id=user.id).first()
    if not profile:
        profile = StudentProfile(user_id=user.id)
        db.session.add(profile)

    profile.exam_category_id = category.id
    profile.academic_session_id = acad_session.id
    if target_score_pct is not None:
        profile.target_score_pct = max(40, min(100, int(target_score_pct)))
    profile.updated_at = datetime.utcnow()

    if phone is not None:
        user.phone = phone.strip()

    # Replace subject registrations for this user + session
    valid_subjects = Subject.query.filter(
        Subject.id.in_(subject_ids or []),
        Subject.category_id == category.id,
        Subject.is_active.is_(True),
    ).all()

    StudentSubject.query.filter_by(user_id=user.id, academic_session_id=acad_session.id).delete()
    for subj in valid_subjects:
        db.session.add(StudentSubject(
            user_id=user.id,
            subject_id=subj.id,
            academic_session_id=acad_session.id,
        ))

    user.onboarded = True
    user.updated_at = datetime.utcnow()
    db.session.commit()
    return profile


def update_user_profile(user: User, data: dict) -> User:
    if 'phone' in data:
        user.phone = (data.get('phone') or '').strip()
    if 'avatar_url' in data and data.get('avatar_url'):
        user.avatar_url = data['avatar_url'].strip()
    if 'target_score_pct' in data and user.profile:
        try:
            user.profile.target_score_pct = max(40, min(100, int(data['target_score_pct'])))
        except (TypeError, ValueError):
            pass
    user.updated_at = datetime.utcnow()
    db.session.commit()
    return user


def start_didit_verification(user: User, callback_url: str, force_new: bool = False) -> dict:
    from app.utils import didit_client
    if user.liveness_status == 'completed':
        raise ValueError('Your identity is already verified.')

    current = dict(user.liveness_data or {})
    started_iso = current.get('started_at')
    is_recent = False
    if started_iso:
        try:
            is_recent = (datetime.utcnow() - datetime.fromisoformat(started_iso)).total_seconds() < 1200
        except ValueError:
            pass

    if not force_new and is_recent and current.get('didit_session_id'):
        try:
            info = didit_client.get_session(current['didit_session_id'])
            if (info.get('status') or '') not in {'Approved', 'Declined', 'Expired', 'Kyc Expired', 'Abandoned'}:
                token = info.get('session_token') or ''
                url = didit_client.verification_url(token) if token else current.get('verification_url')
                if url:
                    return {'verification_url': url, 'status': user.liveness_status}
        except Exception:
            pass

    session_data = didit_client.create_session(user.id, user.email, user.full_name, callback_url)
    user.liveness_status = 'pending'
    user.liveness_data = {
        'provider': 'didit',
        'didit_session_id': session_data['session_id'],
        'verification_url': session_data['verification_url'],
        'started_at': datetime.utcnow().isoformat(),
        'reason': None,
    }
    db.session.commit()
    return {'verification_url': session_data['verification_url'], 'status': 'pending'}


def apply_didit_result(parsed: dict) -> User | None:
    user = None
    if parsed.get('user_id'):
        user = db.session.get(User, str(parsed['user_id']))
    if not user and parsed.get('session_id'):
        for candidate in User.query.filter(User.liveness_status != 'not_started').all():
            if (candidate.liveness_data or {}).get('didit_session_id') == parsed['session_id']:
                user = candidate
                break
    if not user:
        return None
    if not parsed.get('update') or user.liveness_status == 'completed':
        return user

    data = dict(user.liveness_data or {})
    data['provider'] = 'didit'
    data['didit_status'] = parsed.get('didit_status')
    data['reason'] = parsed.get('reason')
    if parsed.get('session_id'):
        data['didit_session_id'] = parsed['session_id']
    if parsed['status'] == 'completed':
        data['completed_at'] = datetime.utcnow().isoformat()
    if parsed['status'] in ('rejected', 'expired'):
        data['verification_url'] = None

    user.liveness_status = parsed['status']
    user.liveness_data = data
    user.updated_at = datetime.utcnow()
    db.session.commit()
    return user


def refresh_didit_status(user: User) -> User:
    from app.utils import didit_client
    data = user.liveness_data or {}
    if user.liveness_status not in ('pending', 'under_review') or not data.get('didit_session_id'):
        return user
    try:
        res = didit_client.get_session(data['didit_session_id'])
    except didit_client.DiditError:
        return user
    res.setdefault('session_id', data['didit_session_id'])
    res.setdefault('vendor_data', user.id)
    return apply_didit_result(didit_client.parse_result(res)) or user
