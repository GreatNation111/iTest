"""Authentication, token refresh caching, suspension check, and RBAC decorators."""
import hashlib
import json
import time
from functools import wraps
from flask import g, jsonify, redirect, render_template, request, session, url_for

from app.auth.routes import get_ica_client, get_redis, promote_if_admin
from app.extensions import db
from app.models import User

_refresh_memory = {}
_verify_memory = {}


def _token_expired(token: str, leeway: int = 30) -> bool:
    import jwt
    try:
        exp = jwt.decode(token, options={'verify_signature': False}).get('exp')
    except Exception:
        return True
    return bool(exp) and exp - leeway < time.time()


def _refresh_session_tokens():
    old_refresh = session.get('refresh_token')
    if not old_refresh:
        return None

    key = 'itest_refresh:' + hashlib.sha256(old_refresh.encode()).hexdigest()
    redis_client = get_redis()

    def cached():
        if redis_client:
            raw = redis_client.get(key)
            return json.loads(raw) if raw else None
        entry = _refresh_memory.get(key)
        return entry['tokens'] if entry and entry['exp'] > time.time() else None

    def apply(tokens):
        session['access_token'] = tokens['access_token']
        session['refresh_token'] = tokens['refresh_token']
        session.modified = True
        return tokens['access_token']

    hit = cached()
    if hit:
        return apply(hit)

    if redis_client:
        got_lock = bool(redis_client.set(key + ':lock', '1', nx=True, ex=10))
        if not got_lock:
            for _ in range(30):
                time.sleep(0.2)
                hit = cached()
                if hit:
                    return apply(hit)
            return None

    try:
        new_tokens = get_ica_client().refresh_access_token(old_refresh)
    except Exception:
        return None

    tokens = {'access_token': new_tokens.access_token, 'refresh_token': new_tokens.refresh_token}
    if redis_client:
        redis_client.setex(key, 120, json.dumps(tokens))
        redis_client.delete(key + ':lock')
    else:
        _refresh_memory[key] = {'tokens': tokens, 'exp': time.time() + 120}
        for k in [k for k, v in _refresh_memory.items() if v['exp'] < time.time()]:
            _refresh_memory.pop(k, None)
    return apply(tokens)


def _verify_with_refresh(token: str) -> dict:
    """Verify ICA token with a 60s cache to avoid per-request outbound HTTP latency."""
    client = get_ica_client()
    refreshed = False
    if _token_expired(token):
        refreshed = True
        token = _refresh_session_tokens() or token

    token_hash = hashlib.sha256(token.encode()).hexdigest()
    cache_key = f'itest_verify:{token_hash}'
    redis_client = get_redis()

    if redis_client:
        try:
            raw = redis_client.get(cache_key)
            if raw:
                return json.loads(raw)
        except Exception:
            pass
    else:
        mem = _verify_memory.get(cache_key)
        if mem and mem['exp'] > time.time():
            return mem['payload']

    try:
        payload = client.verify_token(token)
    except Exception:
        if refreshed:
            raise
        new_token = _refresh_session_tokens()
        if not new_token or new_token == token:
            raise
        token = new_token
        payload = client.verify_token(token)
        cache_key = 'itest_verify:' + hashlib.sha256(token.encode()).hexdigest()

    if redis_client:
        try:
            redis_client.setex(cache_key, 60, json.dumps(payload))
        except Exception:
            pass
    else:
        _verify_memory[cache_key] = {'payload': payload, 'exp': time.time() + 60}
        if len(_verify_memory) > 256:
            _verify_memory.clear()
    return payload


def _is_api_request() -> bool:
    return (
        request.path.startswith('/api/')
        or request.is_json
        or 'application/json' in (request.headers.get('Accept') or '')
        or request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    )


def require_auth(redirect_on_fail: bool = True):
    def decorator(f):
        @wraps(f)
        def decorated(*args, **kwargs):
            should_redirect = redirect_on_fail and not _is_api_request()
            token = session.get('access_token')
            if not token:
                if should_redirect:
                    return redirect(url_for('auth.login', next=request.path))
                return jsonify({'error': 'Unauthorized', 'login_required': True}), 401

            # Allow tests to inject g.current_user cleanly via test session flag when TESTING=True
            try:
                from flask import current_app
                if current_app.config.get('TESTING') and session.get('test_user_id'):
                    user = db.session.get(User, session['test_user_id'])
                    if not user:
                        return jsonify({'error': 'User not found'}), 401
                else:
                    ica_payload = _verify_with_refresh(token)
                    user = User.query.filter_by(ica_sub=ica_payload.get('sub')).first()
                    if not user:
                        if should_redirect:
                            return redirect(url_for('auth.login'))
                        return jsonify({'error': 'User not found'}), 401
                    g.ica_payload = ica_payload

                user = promote_if_admin(user)
                if user.is_suspended or not user.is_active:
                    if should_redirect:
                        return render_template(
                            'errors/auth_error.html',
                            title='Account Suspended',
                            message='Your iTEST account has been suspended by an administrator. Contact support for assistance.',
                        ), 403
                    return jsonify({'error': 'Account suspended'}), 403

                g.current_user = user

                if not user.onboarded and user.role == 'student':
                    endpoint = request.endpoint or ''
                    if not endpoint.startswith('onboarding.') and not endpoint.startswith('auth.') and not endpoint.startswith('static'):
                        if should_redirect:
                            return redirect(url_for('onboarding.index'))
                        return jsonify({'error': 'Onboarding required'}), 403
            except Exception:
                session.clear()
                if should_redirect:
                    return redirect(url_for('auth.login'))
                return jsonify({'error': 'Your session has expired. Please sign in again.', 'login_required': True}), 401

            return f(*args, **kwargs)
        return decorated
    return decorator


def require_role(*roles):
    def decorator(f):
        @wraps(f)
        @require_auth()
        def decorated(*args, **kwargs):
            if g.current_user.role not in roles:
                if _is_api_request():
                    return jsonify({'error': 'Forbidden'}), 403
                return render_template('errors/auth_error.html', title='Access Denied', message='You do not have permission to access this area.'), 403
            return f(*args, **kwargs)
        return decorated
    return decorator
