"""AI Academic Assistant API routes."""
from flask import Blueprint, g, jsonify, request
from app.ai_assistant.service import ask_academic_assistant
from app.auth.decorators import require_auth
from app.extensions import limiter
from app.models import AIConversation

ai_bp = Blueprint('ai_assistant', __name__, url_prefix='/api/ai')


@ai_bp.route('/ask', methods=['POST'])
@require_auth(redirect_on_fail=False)
@limiter.limit('20 per minute')
def ask():
    data = request.get_json(silent=True) or {}
    prompt = data.get('prompt') if isinstance(data, dict) else None
    prompt = prompt.strip() if isinstance(prompt, str) else ''
    if not prompt:
        return jsonify({'error': 'Please enter a question or topic to explore.'}), 400

    try:
        subject_id = int(data['subject_id']) if data.get('subject_id') else None
    except (TypeError, ValueError):
        subject_id = None
    try:
        topic_id = int(data['topic_id']) if data.get('topic_id') else None
    except (TypeError, ValueError):
        topic_id = None
    question_id = data.get('question_id') or None

    try:
        res = ask_academic_assistant(g.current_user, prompt, subject_id=subject_id, topic_id=topic_id, question_id=question_id)
        return jsonify({'success': True, **res})
    except PermissionError as exc:
        return jsonify({'error': str(exc)}), 429


@ai_bp.route('/history', methods=['GET'])
@require_auth(redirect_on_fail=False)
def history():
    rows = AIConversation.query.filter_by(user_id=g.current_user.id).order_by(AIConversation.created_at.desc()).limit(25).all()
    return jsonify({
        'items': [
            {
                'id': r.id,
                'prompt': r.prompt,
                'response': r.response,
                'provider': r.provider,
                'created_at': r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    })


@ai_bp.route('/status', methods=['GET'])
@require_auth(redirect_on_fail=False)
def status():
    """Admin-only diagnostic endpoint to verify GEMINI_API_KEY & live Gemini connectivity on Vercel."""
    import os
    import requests
    from flask import current_app
    from app.services.config_service import get_bool_setting

    if g.current_user.role not in ('platform_admin', 'content_admin'):
        return jsonify({'error': 'Admin access required.'}), 403

    gemini_key = (current_app.config.get('GEMINI_API_KEY') or os.environ.get('GEMINI_API_KEY') or '').strip()
    openai_key = (current_app.config.get('OPENAI_API_KEY') or os.environ.get('OPENAI_API_KEY') or '').strip()
    ai_enabled = get_bool_setting('ai_assistant_enabled', True)

    from app.ai_assistant.service import _discover_gemini_models
    probe = {'ok': False, 'detail': 'No GEMINI_API_KEY found in Vercel environment variables.'}
    available_models = []
    if gemini_key:
        available_models = _discover_gemini_models(gemini_key)
        configured = (current_app.config.get('AI_MODEL') or os.environ.get('AI_MODEL') or '').strip().removeprefix('models/')
        test_models = list(dict.fromkeys([m for m in (configured, 'gemini-2.5-flash', 'gemini-2.5-flash-lite', *available_models) if m.startswith('gemini')]))[:3]
        for model in test_models:
            try:
                r = requests.post(
                    f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent',
                    headers={'x-goog-api-key': gemini_key},
                    json={'contents': [{'role': 'user', 'parts': [{'text': 'Reply with OK'}]}]},
                    timeout=6,
                )
                if r.ok:
                    probe = {'ok': True, 'model': model, 'status': r.status_code, 'detail': 'Connected and responding live!'}
                    break
                probe = {'ok': False, 'model': model, 'status': r.status_code, 'detail': 'Provider rejected the request.'}
            except requests.RequestException:
                probe = {'ok': False, 'model': model, 'detail': 'Provider connection failed.'}

    return jsonify({
        'ai_enabled_in_admin': ai_enabled,
        'gemini_key_present': bool(gemini_key),
        'openai_key_present': bool(openai_key),
        'available_gemini_models': available_models,
        'gemini_live_probe': probe,
    })
