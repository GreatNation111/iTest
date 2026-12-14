"""Student Subscription & Paystack Billing Blueprint (Dynamic Package Configuration)."""
import hashlib
import hmac
import logging
from datetime import datetime, timedelta
from flask import Blueprint, current_app, flash, g, jsonify, redirect, render_template, request, url_for
from sqlalchemy.exc import IntegrityError

from app.auth.decorators import require_auth
from app.extensions import csrf, db
from app.models import AuditLog, Entitlement, Notification, PackageDefinition, Payment, WebhookEvent
from app.services.config_service import get_active_packages, get_current_academic_session
from app.services.entitlement_service import get_student_entitlement_summary
from app.utils import paystack_client
from app.utils.paystack_client import PaystackError

logger = logging.getLogger(__name__)
billing_bp = Blueprint('billing', __name__, url_prefix='/billing')


@billing_bp.route('/select-plan', methods=['GET', 'POST'])
@require_auth()
def select_plan():
    if request.method == 'POST':
        pkg_code = (request.form.get('package_code') or '').strip()
        pkg = PackageDefinition.query.filter_by(code=pkg_code, source='itest_direct', is_active=True).first()
        if not pkg or float(pkg.price_ngn or 0) <= 0:
            flash('That subscription package is not available for checkout right now.', 'error')
            return redirect(url_for('billing.manage'))

        try:
            data = paystack_client.initialize_transaction(
                email=g.current_user.email,
                amount_kobo=int(float(pkg.price_ngn) * 100),
                plan_code=pkg.paystack_plan_code or None,
                callback_url=url_for('billing.callback', _external=True),
                metadata={
                    'user_id': g.current_user.id,
                    'package_code': pkg.code,
                    'client_id': current_app.config.get('ICA_CLIENT_ID', ''),
                    'purpose': 'itest_student_subscription',
                },
            )
            return redirect(data['authorization_url'])
        except PaystackError as exc:
            logger.error('Paystack initialize failed for user=%s pkg=%s: %s', g.current_user.id, pkg.code, exc)
            flash('Could not start payment checkout. Please try again shortly.', 'error')
            return redirect(url_for('billing.manage'))

    return redirect(url_for('billing.manage'))


@billing_bp.route('/callback')
@require_auth()
def callback():
    reference = request.args.get('reference')
    if not reference:
        flash('No payment reference received.', 'error')
        return redirect(url_for('billing.manage'))

    try:
        data = paystack_client.verify_transaction(reference)
    except PaystackError:
        flash('Could not confirm your payment yet — if charged, it will reflect shortly.', 'error')
        return redirect(url_for('billing.manage'))

    if data.get('status') == 'success':
        _apply_successful_charge(data)
        flash('Your iTEST subscription is now active!', 'success')
        return redirect(url_for('dashboard.index'))

    flash('Payment was not completed.', 'error')
    return redirect(url_for('billing.manage'))


@billing_bp.route('/webhook', methods=['POST'])
@csrf.exempt
def webhook():
    """ICA Centralized Paystack Webhook Relay endpoint."""
    relay_secret = (current_app.config.get('ICA_WEBHOOK_RELAY_SECRET') or '').encode()
    signature = request.headers.get('x-ica-relay-signature', '')
    computed = hmac.new(relay_secret, request.get_data(), hashlib.sha512).hexdigest()
    if not relay_secret or not hmac.compare_digest(computed, signature):
        return jsonify({'error': 'invalid signature'}), 401

    payload = request.get_json(silent=True) or {}
    event = payload.get('event')
    data = payload.get('data', {})

    if event == 'charge.success':
        _apply_successful_charge(data)

    return jsonify({'received': True}), 200


@billing_bp.route('/manage')
@require_auth()
def manage():
    from app.services.omr_viewmodels import build_subscription_vm
    vm = build_subscription_vm(g.current_user)
    return render_template('omr/subscription.html', vm=vm, sub_view='overview')


def _apply_successful_charge(data: dict):
    reference = data.get('reference')
    if not reference or Payment.query.filter_by(provider_ref=reference).first():
        return

    metadata = data.get('metadata') or {}
    user = None
    if metadata.get('user_id'):
        user = db.session.get(g.current_user.__class__ if hasattr(g, 'current_user') else None, metadata['user_id']) if False else None
    from app.models import User
    if metadata.get('user_id'):
        user = db.session.get(User, str(metadata['user_id']))
    if not user:
        email = ((data.get('customer') or {}).get('email') or '').strip().lower()
        if email:
            user = User.query.filter_by(email=email).first()
    if not user:
        return

    pkg_code = metadata.get('package_code')
    pkg = PackageDefinition.query.filter_by(code=pkg_code, is_active=True).first() if pkg_code else None
    if not pkg:
        logger.warning('Charge %s missing active package_code (%s)', reference, pkg_code)
        return

    expected_kobo = int(float(pkg.price_ngn) * 100)
    paid_kobo = int(data.get('amount') or 0)
    if paid_kobo < expected_kobo or (data.get('currency') and data.get('currency') != 'NGN'):
        logger.error('Rejected underpaid charge %s: paid=%s expected=%s', reference, paid_kobo, expected_kobo)
        return

    acad_session = get_current_academic_session()
    expires_at = None
    if pkg.academic_session_bound and acad_session and acad_session.end_date:
        expires_at = datetime.combine(acad_session.end_date, datetime.max.time())
    elif pkg.duration_days:
        expires_at = datetime.utcnow() + timedelta(days=pkg.duration_days)
    else:
        expires_at = datetime.utcnow() + timedelta(days=365)

    payment = Payment(
        user_id=user.id,
        provider='paystack',
        provider_ref=reference,
        amount_ngn=paid_kobo / 100.0,
        currency=data.get('currency', 'NGN'),
        status='success',
        payment_metadata=data,
        academic_session_id=acad_session.id if acad_session else None,
        package_code=pkg.code,
        paid_at=datetime.utcnow(),
    )
    db.session.add(payment)

    scope = 'category_all' if (pkg.unlock_all_subjects and pkg.category_id) else ('platform_all' if pkg.unlock_all_subjects else 'subject')
    db.session.add(Entitlement(
        user_id=user.id,
        email=user.email,
        package_id=pkg.id,
        category_id=pkg.category_id,
        academic_session_id=acad_session.id if acad_session else None,
        scope_type=scope,
        includes_keypoints=bool(pkg.includes_keypoints),
        source='paystack-direct',
        payment_reference=reference,
        status='active',
        starts_at=datetime.utcnow(),
        expires_at=expires_at,
        notes=f'Direct Paystack subscription ({pkg.name})',
    ))
    db.session.add(Notification(
        user_id=user.id,
        type='entitlement',
        title='Subscription Activated',
        body=f'Your {pkg.name} subscription is active.',
        action_url='/dashboard',
    ))
    db.session.add(AuditLog(
        actor_id=user.id,
        actor_email=user.email,
        action='paystack_charge_applied',
        entity_type='payment',
        entity_id=reference,
        details={'package_code': pkg.code, 'amount_ngn': paid_kobo / 100.0},
    ))
    db.session.add(WebhookEvent(
        event_key=f'paystack:{reference}',
        provider='paystack',
        payload=data,
        result={'status': 'applied', 'package_code': pkg.code},
    ))

    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
