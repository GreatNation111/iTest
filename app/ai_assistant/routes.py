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
    prompt = (data.get('prompt') or '').strip()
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
