"""Media upload signature API (PostgreSQL-backed)."""
import time
import cloudinary.utils
from flask import Blueprint, current_app, g, jsonify

from app.auth.decorators import require_auth

media_bp = Blueprint('media', __name__, url_prefix='/api/media')


@media_bp.route('/cloudinary-signature', methods=['GET'])
@require_auth(redirect_on_fail=False)
def get_signature():
    cloud_name = current_app.config.get('CLOUDINARY_CLOUD_NAME')
    api_key = current_app.config.get('CLOUDINARY_API_KEY')
    api_secret = current_app.config.get('CLOUDINARY_API_SECRET')
    if not (cloud_name and api_key and api_secret):
        return jsonify({'error': 'Cloudinary credentials not configured'}), 500

    if g.current_user.role not in ('platform_admin', 'content_admin'):
        return jsonify({'error': 'Forbidden'}), 403

    timestamp = int(time.time())
    signature = cloudinary.utils.api_sign_request({'timestamp': timestamp}, api_secret)
    return jsonify({
        'success': True,
        'signature': signature,
        'timestamp': timestamp,
        'cloud_name': cloud_name,
        'api_key': api_key,
    }), 200
