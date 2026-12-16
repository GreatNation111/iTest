"""Web Push Notification delivery service (Android Chrome + iOS Safari 16.4+ PWA)."""
import json
import os
from flask import current_app

from app.extensions import db
from app.models import PushSubscription, StudentProfile


def get_vapid_public_key() -> str:
    return (
        os.environ.get('VAPID_PUBLIC_KEY')
        or current_app.config.get('VAPID_PUBLIC_KEY')
        or ''
    ).strip()


def get_vapid_private_key() -> str:
    return (
        os.environ.get('VAPID_PRIVATE_KEY')
        or current_app.config.get('VAPID_PRIVATE_KEY')
        or ''
    ).strip()


def send_push_to_user(user_id: str, title: str, body: str, url: str = '/dashboard', tag: str = 'itest-notice') -> dict:
    """Send a Web Push notification to all active subscribed devices for user_id."""
    prof = StudentProfile.query.filter_by(user_id=user_id).first()
    if prof and not getattr(prof, 'push_notifications_enabled', True):
        return {'sent': 0, 'skipped': 'disabled_by_user'}

    subs = PushSubscription.query.filter_by(user_id=user_id, is_active=True).all()
    if not subs:
        return {'sent': 0, 'skipped': 'no_subscriptions'}

    private_key = get_vapid_private_key()
    public_key = get_vapid_public_key()
    if not private_key or not public_key:
        return {'sent': 0, 'skipped': 'vapid_not_configured', 'subscriptions': len(subs)}

    try:
        from pywebpush import webpush, WebPushException
    except ImportError:
        return {'sent': 0, 'skipped': 'pywebpush_not_installed', 'subscriptions': len(subs)}

    claims_email = os.environ.get('VAPID_CLAIMS_EMAIL', 'mailto:support@iglobalseducationalservices.org')
    payload = json.dumps({
        'title': title,
        'body': body,
        'url': url,
        'tag': tag,
    })

    sent = 0
    deactivated = 0
    for sub in subs:
        try:
            webpush(
                subscription_info={
                    'endpoint': sub.endpoint,
                    'keys': {'p256dh': sub.p256dh, 'auth': sub.auth},
                },
                data=payload,
                vapid_private_key=private_key,
                vapid_claims={'sub': claims_email},
            )
            sent += 1
        except WebPushException as exc:
            status_code = getattr(getattr(exc, 'response', None), 'status_code', None)
            if status_code in (404, 410):
                sub.is_active = False
                deactivated += 1
        except Exception:
            continue

    if deactivated:
        db.session.commit()
    return {'sent': sent, 'deactivated': deactivated}
