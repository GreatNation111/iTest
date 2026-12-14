"""Student & account API routes (PostgreSQL)."""
from flask import Blueprint, g, jsonify, request, url_for

from app.auth.decorators import require_auth
from app.extensions import db
from app.models import Notification
from app.users.service import (
    refresh_didit_status,
    start_didit_verification,
    update_student_academic_setup,
    update_user_profile,
)

users_bp = Blueprint('users_bp', __name__, url_prefix='/api/users')


def _serialize_user(user) -> dict:
    profile = user.profile
    return {
        'id': user.id,
        'email': user.email,
        'full_name': user.full_name,
        'phone': user.phone or '',
        'avatar_url': user.avatar_url or '',
        'role': user.role,
        'onboarded': user.onboarded,
        'liveness_status': user.liveness_status,
        'created_at': user.created_at.isoformat() if user.created_at else None,
        'profile': {
            'exam_category_id': profile.exam_category_id if profile else None,
            'exam_category_code': profile.exam_category.code if (profile and profile.exam_category) else None,
            'academic_session_id': profile.academic_session_id if profile else None,
            'academic_session_name': profile.academic_session.name if (profile and profile.academic_session) else None,
            'target_score_pct': profile.target_score_pct if profile else 80,
            'study_streak_days': profile.study_streak_days if profile else 0,
        },
        'registered_subject_ids': [r.subject_id for r in user.registered_subjects],
    }


@users_bp.route('/me', methods=['GET'])
@require_auth(redirect_on_fail=False)
def get_me():
    return jsonify(_serialize_user(g.current_user))


@users_bp.route('/me', methods=['PATCH'])
@require_auth(redirect_on_fail=False)
def patch_me():
    data = request.get_json(silent=True) or {}
    updated = update_user_profile(g.current_user, data)
    return jsonify({'success': True, 'user': _serialize_user(updated)})


@users_bp.route('/me/academic', methods=['PUT'])
@require_auth(redirect_on_fail=False)
def update_academic_preferences():
    data = request.get_json(silent=True) or {}
    try:
        category_id = int(data.get('exam_category_id') or 0)
        session_id = int(data.get('academic_session_id') or 0)
        subject_ids = [int(s) for s in (data.get('subject_ids') or [])]
        update_student_academic_setup(
            g.current_user,
            category_id=category_id,
            academic_session_id=session_id,
            subject_ids=subject_ids,
            phone=data.get('phone'),
            target_score_pct=data.get('target_score_pct'),
        )
        return jsonify({'success': True, 'user': _serialize_user(g.current_user)})
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400


@users_bp.route('/me/avatar', methods=['POST'])
@require_auth(redirect_on_fail=False)
def post_avatar():
    if 'avatar' not in request.files:
        return jsonify({'error': 'Missing avatar file'}), 400
    file = request.files['avatar']
    if not (file.mimetype or '').startswith('image/'):
        return jsonify({'error': 'Please choose an image file.'}), 400

    from app.uploads.cloudinary_client import upload_image
    try:
        res = upload_image(file)
    except Exception:
        return jsonify({'error': 'Could not upload the image. Please try again.'}), 502

    updated = update_user_profile(g.current_user, {'avatar_url': res['url']})
    return jsonify({'success': True, 'avatar_url': updated.avatar_url})


@users_bp.route('/me/notifications', methods=['GET'])
@require_auth(redirect_on_fail=False)
def get_notifications():
    rows = Notification.query.filter_by(user_id=g.current_user.id).order_by(Notification.created_at.desc()).limit(20).all()
    unread = sum(1 for r in rows if not r.is_read)
    return jsonify({
        'unread_count': unread,
        'items': [
            {
                'id': r.id,
                'type': r.type,
                'title': r.title,
                'body': r.body,
                'action_url': r.action_url,
                'is_read': r.is_read,
                'created_at': r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ],
    })


@users_bp.route('/me/notifications/read-all', methods=['POST'])
@require_auth(redirect_on_fail=False)
def mark_notifications_read():
    Notification.query.filter_by(user_id=g.current_user.id, is_read=False).update({'is_read': True})
    db.session.commit()
    return jsonify({'success': True})


@users_bp.route('/me/kyc/didit', methods=['POST'])
@require_auth(redirect_on_fail=False)
def start_didit():
    from app.utils import didit_client
    if not didit_client.is_configured():
        return jsonify({'error': 'Automatic verification is not enabled.'}), 503
    body = request.get_json(silent=True) or {}
    nxt = body.get('next') or ''
    nxt = nxt if nxt.startswith('/') and not nxt.startswith('//') else None
    callback = url_for('dashboard.verification_complete', _external=True, **({'next': nxt} if nxt else {}))
    try:
        res = start_didit_verification(g.current_user, callback, force_new=bool(body.get('force_new')))
        return jsonify({'success': True, **res})
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 409
    except didit_client.DiditError:
        return jsonify({'error': 'Verification service unavailable right now.'}), 502


@users_bp.route('/me/kyc', methods=['GET'])
@require_auth(redirect_on_fail=False)
def kyc_status():
    user = refresh_didit_status(g.current_user)
    return jsonify({
        'status': user.liveness_status,
        'provider': (user.liveness_data or {}).get('provider', 'didit'),
        'reason': (user.liveness_data or {}).get('reason'),
    })
