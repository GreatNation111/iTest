"""External webhook endpoints (IES e-library & Didit KYC) backed by PostgreSQL."""
import hashlib
import hmac as _hmac
import json
import time
from datetime import datetime, timedelta
from flask import Blueprint, current_app, jsonify, request

from app.extensions import csrf, db
from app.models import (
    AcademicSession,
    AuditLog,
    Entitlement,
    Notification,
    PackageDefinition,
    Subject,
    User,
    WebhookEvent,
)
from app.services.config_service import get_current_academic_session
from app.users.service import apply_didit_result

webhooks_bp = Blueprint('webhooks', __name__, url_prefix='/api/webhooks')


@webhooks_bp.route('/didit', methods=['POST'])
@csrf.exempt
def didit_webhook():
    from app.utils import didit_client
    raw = request.get_data()
    if not didit_client.verify_webhook(raw, request.headers):
        return jsonify({'error': 'Invalid signature'}), 401
    try:
        payload = json.loads(raw or b'{}')
        parsed = didit_client.parse_result(payload)
        user = apply_didit_result(parsed)
        return jsonify({'success': bool(user)}), 200
    except Exception:
        return jsonify({'success': False}), 200


@webhooks_bp.route('/igs/exam-access', methods=['POST'])
@csrf.exempt
def igs_exam_access():
    """iGlobal e-library (IES) -> iTEST entitlement synchronization webhook.

    Headers:
      X-IGS-Timestamp: unix seconds
      X-IGS-Signature: hex HMAC-SHA256(IGS_WEBHOOK_SECRET, f"{timestamp}." + raw_body)

    Payload:
      {
        "event_id": "...",
        "action": "grant" | "revoke",
        "email": "student@example.com",
        "full_name": "...",
        "exam_keys": ["jupeb-chemistry", ...],
        "package_code": "ies-jupeb-single" | "ies-jupeb-combined" (optional),
        "academic_session": "2026/2027" (optional),
        "expires_at": "2027-08-31T23:59:59Z" (optional),
        "reference": "paystack_or_ies_ref",
        "book_id": "...",
        "book_title": "..."
      }
    """
    secret = current_app.config.get('IGS_WEBHOOK_SECRET')
    if not secret:
        return jsonify({'error': 'Webhook not configured'}), 503

    raw = request.get_data()
    ts = request.headers.get('X-IGS-Timestamp', '')
    sig = (request.headers.get('X-IGS-Signature') or '').strip()
    try:
        fresh = abs(time.time() - int(ts)) <= 300
    except ValueError:
        fresh = False

    expected = _hmac.new(secret.encode(), ts.encode() + b'.' + raw, hashlib.sha256).hexdigest()
    if not fresh or not sig or not _hmac.compare_digest(expected, sig):
        return jsonify({'error': 'Invalid or expired signature'}), 401

    try:
        data = json.loads(raw or b'{}')
    except ValueError:
        return jsonify({'error': 'Invalid JSON'}), 400

    event_id = str(data.get('event_id') or '').strip()
    email = (data.get('email') or '').strip().lower()
    keys = [k.strip() for k in (data.get('exam_keys') or []) if isinstance(k, str) and k.strip()]
    action = data.get('action', 'grant')
    package_code = (data.get('package_code') or '').strip()

    if not event_id or '@' not in email or action not in ('grant', 'revoke') or (not keys and not package_code):
        return jsonify({'error': 'event_id, email, action (grant|revoke), and exam_keys or package_code are required'}), 400

    event_key = f'igs:{event_id}'
    seen = db.session.get(WebhookEvent, event_key)
    if seen:
        return jsonify({**(seen.result or {}), 'duplicate': True}), 200

    # Resolve academic session & expiry
    acad_session = None
    if data.get('academic_session'):
        acad_session = AcademicSession.query.filter_by(name=str(data['academic_session']).strip()).first()
    if not acad_session:
        acad_session = get_current_academic_session()

    pkg = PackageDefinition.query.filter_by(code=package_code).first() if package_code else None
    expires_at = None
    if data.get('expires_at'):
        try:
            expires_at = datetime.fromisoformat(str(data['expires_at']).replace('Z', '+00:00')).replace(tzinfo=None)
        except ValueError:
            expires_at = None
    if not expires_at:
        if acad_session and acad_session.end_date:
            expires_at = datetime.combine(acad_session.end_date, datetime.max.time())
        elif pkg and pkg.duration_days:
            expires_at = datetime.utcnow() + timedelta(days=pkg.duration_days)
        else:
            expires_at = datetime.utcnow() + timedelta(days=365)

    user = User.query.filter_by(email=email).first()
    reference = str(data.get('reference') or event_id)
    done, unknown = [], []

    if action == 'grant':
        if pkg and pkg.unlock_all_subjects and pkg.category_id:
            existing = Entitlement.query.filter_by(
                email=email,
                package_id=pkg.id,
                category_id=pkg.category_id,
                scope_type='category_all',
                payment_reference=reference,
                revoked_at=None,
            ).first()
            if not existing:
                db.session.add(Entitlement(
                    user_id=user.id if user else None,
                    email=email,
                    package_id=pkg.id,
                    category_id=pkg.category_id,
                    academic_session_id=acad_session.id if acad_session else None,
                    scope_type='category_all',
                    includes_keypoints=True,
                    source='igs-elibrary',
                    payment_reference=reference,
                    event_id=event_id,
                    status='active',
                    starts_at=datetime.utcnow(),
                    expires_at=expires_at,
                    notes=f"IES combined package: {pkg.code}",
                ))
            done.append(pkg.code)

        for key in dict.fromkeys(keys):
            subj = Subject.query.filter_by(catalog_key=key, is_active=True).first()
            if not subj:
                unknown.append(key)
                continue
            existing = Entitlement.query.filter_by(
                email=email,
                subject_id=subj.id,
                payment_reference=reference,
                revoked_at=None,
            ).first()
            if not existing:
                db.session.add(Entitlement(
                    user_id=user.id if user else None,
                    email=email,
                    package_id=pkg.id if pkg else None,
                    category_id=subj.category_id,
                    academic_session_id=acad_session.id if acad_session else None,
                    scope_type='subject',
                    subject_id=subj.id,
                    includes_keypoints=True,
                    source='igs-elibrary',
                    payment_reference=reference,
                    event_id=event_id,
                    status='active',
                    starts_at=datetime.utcnow(),
                    expires_at=expires_at,
                    notes=data.get('book_title') or f'IES Keypoints bundle ({key})',
                ))
            done.append(key)

        if user and done:
            db.session.add(Notification(
                user_id=user.id,
                type='entitlement',
                title='IES Keypoints + iTEST Access Activated',
                body=f"Your IES purchase unlocked {len(done)} subject/package entitlement(s) on iTEST.",
                action_url='/dashboard',
            ))
    else:
        # Revoke matching grants
        subjects = Subject.query.filter(Subject.catalog_key.in_(keys)).all() if keys else []
        subj_ids = [s.id for s in subjects]
        found_keys = {s.catalog_key for s in subjects}
        unknown = [k for k in keys if k not in found_keys]

        q = Entitlement.query.filter_by(email=email, source='igs-elibrary', revoked_at=None)
        if data.get('reference'):
            q = q.filter_by(payment_reference=str(data['reference']))
        if subj_ids:
            q = q.filter(Entitlement.subject_id.in_(subj_ids))
        for ent in q.all():
            ent.status = 'revoked'
            ent.revoked_at = datetime.utcnow()
        done = list(found_keys)

    result = {
        'success': True,
        'action': action,
        ('granted' if action == 'grant' else 'revoked'): done,
        'unknown_keys': unknown,
    }
    db.session.add(WebhookEvent(
        event_key=event_key,
        provider='igs-elibrary',
        payload=data,
        result=result,
    ))
    db.session.add(AuditLog(
        actor_email=email,
        action=f'ies_webhook_{action}',
        entity_type='entitlement',
        entity_id=reference,
        details=result,
        ip_address=request.remote_addr or '',
    ))
    db.session.commit()
    return jsonify(result), 200
