"""ICA OAuth 2.0 + PKCE authentication blueprint backed by PostgreSQL + optional Redis."""
import os
import uuid
from datetime import datetime, timedelta
from flask import Blueprint, current_app, redirect, request, session, url_for, render_template
from iglobals_auth import IGlobalsAuth

from app.extensions import db, limiter
from app.models import OAuthState, User
from app.services.entitlement_service import claim_pending_entitlements_for_user

auth_bp = Blueprint('auth', __name__)

_redis_client = None
_memory_store = {}


def admin_emails() -> set[str]:
    raw = os.environ.get('ITEST_ADMIN_EMAILS', 'eoluwaseyi205@gmail.com,babalolagreatnation@gmail.com')
    return {e.strip().lower() for e in raw.split(',') if e.strip()}


def get_redis():
    global _redis_client
    if _redis_client is None:
        redis_url = os.environ.get('REDIS_URL')
        if redis_url:
            try:
                import redis
                _redis_client = redis.from_url(redis_url, decode_responses=True, socket_connect_timeout=2)
                _redis_client.ping()
            except Exception:
                _redis_client = False
        else:
            _redis_client = False
    return _redis_client if _redis_client else None


def store_oauth_state(state: str, code_verifier: str, next_url: str | None = None):
    expires_at = datetime.utcnow() + timedelta(minutes=30)
    try:
        # Clean up expired states opportunistically
        OAuthState.query.filter(OAuthState.expires_at <= datetime.utcnow()).delete()
        row = OAuthState(
            state=state,
            code_verifier=code_verifier,
            next_url=next_url,
            expires_at=expires_at,
        )
        db.session.add(row)
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        current_app.logger.warning('Failed to persist OAuthState in Postgres: %s', exc)

    redis_client = get_redis()
    if redis_client:
        try:
            redis_client.setex(f'oauth_state:{state}', timedelta(minutes=30), code_verifier)
        except Exception:
            pass

    _memory_store[state] = {'code_verifier': code_verifier, 'expires_at': expires_at}


def get_oauth_state(state: str):
    if not state:
        return None
    try:
        row = OAuthState.query.filter(
            OAuthState.state == state,
            OAuthState.expires_at > datetime.utcnow(),
        ).first()
        if row:
            return {'code_verifier': row.code_verifier, 'next_url': row.next_url}
    except Exception as exc:
        current_app.logger.warning('OAuthState Postgres lookup failed: %s', exc)

    redis_client = get_redis()
    if redis_client:
        try:
            val = redis_client.get(f'oauth_state:{state}')
            if val:
                return {'code_verifier': val, 'next_url': None}
        except Exception:
            pass

    entry = _memory_store.get(state)
    if entry and entry['expires_at'] > datetime.utcnow():
        return {'code_verifier': entry['code_verifier'], 'next_url': None}
    return None


def delete_oauth_state(state: str):
    if not state:
        return
    try:
        OAuthState.query.filter_by(state=state).delete()
        db.session.commit()
    except Exception:
        db.session.rollback()

    redis_client = get_redis()
    if redis_client:
        try:
            redis_client.delete(f'oauth_state:{state}')
        except Exception:
            pass
    _memory_store.pop(state, None)


def _resolve_redirect_uri() -> str:
    configured = (current_app.config.get('ICA_REDIRECT_URI') or '').strip()
    host = (request.headers.get('X-Forwarded-Host') or request.host or '').split(',')[0].strip()
    is_local_req = host.startswith('localhost') or host.startswith('127.0.0.1') or host.startswith('192.168.') or host.startswith('172.')
    is_local_cfg = 'localhost' in configured or '127.0.0.1' in configured

    # If configured URI is explicitly set and appropriate for this host, use it
    if configured and (is_local_req or not is_local_cfg):
        return configured

    # Otherwise derive dynamically from the live request host (e.g., Vercel production)
    proto = (request.headers.get('X-Forwarded-Proto') or request.scheme or 'https').split(',')[0].strip()
    if not is_local_req:
        proto = 'https'
    if host:
        return f'{proto}://{host}/auth/callback'
    return url_for('auth.callback', _external=True, _scheme=proto)


def get_ica_client():
    return IGlobalsAuth(
        base_url=current_app.config['ICA_BASE_URL'],
        client_id=current_app.config['ICA_CLIENT_ID'],
        client_secret=current_app.config['ICA_CLIENT_SECRET'],
        redirect_uri=_resolve_redirect_uri(),
        scopes=['openid', 'profile', 'email'],
    )


def promote_if_admin(user: User) -> User:
    if not user:
        return user
    email = (user.email or '').strip().lower()
    if email in admin_emails() and user.role != 'platform_admin':
        user.role = 'platform_admin'
        user.onboarded = True
        db.session.commit()
    return user


@auth_bp.route('/login')
@limiter.limit('30 per minute')
def login():
    session.permanent = True
    next_url = request.args.get('next', '')
    if next_url.startswith('/') and not next_url.startswith('//'):
        session['post_login_next'] = next_url
    else:
        next_url = None
        session.pop('post_login_next', None)

    client = get_ica_client()
    pkce = client.generate_pkce()
    state = str(uuid.uuid4())
    store_oauth_state(state, pkce['code_verifier'], next_url=next_url)

    auth_url = client.get_authorization_url(state, pkce['code_challenge'])
    return redirect(auth_url)


@auth_bp.route('/callback')
@limiter.limit('30 per minute')
def callback():
    client = get_ica_client()
    state = request.args.get('state')
    state_data = get_oauth_state(state)
    if not state_data:
        return render_template('errors/auth_error.html', message='Invalid or expired login state. Please sign in again.'), 400

    code = request.args.get('code')
    if not code:
        return render_template('errors/auth_error.html', message='Missing authorization code from iGlobals Auth.'), 400

    try:
        tokens = client.exchange_code(code, state_data['code_verifier'])
        delete_oauth_state(state)

        access_token = tokens.access_token
        user_info = client.get_user_info(access_token)
        sub = user_info.get('sub')
        email = (user_info.get('email') or '').strip().lower()
        full_name = (
            f"{user_info.get('given_name', '')} {user_info.get('family_name', '')}".strip()
            or user_info.get('name')
            or user_info.get('preferred_username')
            or (email.split('@')[0] if email else 'Student')
        )

        if not sub or not email:
            return render_template('errors/auth_error.html', message='Incomplete profile returned by iGlobals Auth.'), 400

        user = User.query.filter_by(ica_sub=sub).first()
        if not user:
            user = User.query.filter_by(email=email).first()
            if user:
                user.ica_sub = sub

        now = datetime.utcnow()
        if not user:
            is_admin = email in admin_emails()
            user = User(
                id=uuid.uuid4().hex,
                ica_sub=sub,
                email=email,
                full_name=full_name,
                avatar_url=user_info.get('picture', '') or '',
                role='platform_admin' if is_admin else 'student',
                onboarded=is_admin,
                is_active=True,
                is_suspended=False,
                created_at=now,
                last_login_at=now,
            )
            db.session.add(user)
        else:
            user.last_login_at = now
            if full_name and (not user.full_name or user.full_name == 'Unknown User'):
                user.full_name = full_name
            if not user.avatar_url and user_info.get('picture'):
                user.avatar_url = user_info.get('picture')

        db.session.flush()
        promote_if_admin(user)
        claim_pending_entitlements_for_user(user)
        db.session.commit()

        session['access_token'] = access_token
        session['refresh_token'] = tokens.refresh_token
        session['user_info'] = {
            'name': user.full_name,
            'avatar_url': user.avatar_url or '',
            'role': user.role,
        }

        target = session.pop('post_login_next', None) or state_data.get('next_url') or url_for('dashboard.index')
        return redirect(target)

    except Exception as exc:
        db.session.rollback()
        current_app.logger.exception('ICA OAuth callback failed: %s', exc)
        return render_template('errors/auth_error.html', message='Authentication could not be completed. Please try again.'), 500


@auth_bp.route('/logout', methods=['GET', 'POST'])
def logout():
    session.clear()
    return redirect(url_for('landing.index'))
