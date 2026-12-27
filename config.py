import os
import secrets
from dotenv import load_dotenv

basedir = os.path.abspath(os.path.dirname(__file__))
load_dotenv(os.path.join(basedir, '.env'))


def _is_production() -> bool:
    return (
        os.environ.get('FLASK_ENV', '').lower() == 'production'
        or os.environ.get('VERCEL') == '1'
        or os.environ.get('VERCEL_ENV') == 'production'
    )


def _resolve_secret_key() -> str:
    key = os.environ.get('FLASK_SECRET_KEY') or os.environ.get('SECRET_KEY')
    if key and key != 'replace-with-your-secret':
        return key
    if _is_production():
        raise RuntimeError('FLASK_SECRET_KEY must be set in production.')
    return secrets.token_hex(32)


def _normalize_postgres_uri(uri: str) -> str:
    if not uri:
        return ''
    for legacy in ('postgresql+pg8000://', 'postgresql+psycopg://', 'postgresql://'):
        if uri.startswith(legacy):
            return 'postgresql+psycopg2://' + uri[len(legacy):]
    return uri


class Config:
    SECRET_KEY = _resolve_secret_key()

    SESSION_COOKIE_SECURE = _is_production()
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = 'Lax'
    SESSION_COOKIE_NAME = 'itest_session'
    PERMANENT_SESSION_LIFETIME = 7 * 24 * 3600  # 7 days
    SESSION_REFRESH_EACH_REQUEST = True

    WTF_CSRF_TIME_LIMIT = 3600 * 6
    WTF_CSRF_HEADERS = ['X-CSRFToken', 'X-CSRF-Token']

    SQLALCHEMY_DATABASE_URI = _normalize_postgres_uri(os.environ.get('POSTGRES_URI', ''))
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        'pool_pre_ping': True,
        'pool_recycle': 240,
        'connect_args': {
            'keepalives': 1,
            'keepalives_idle': 30,
            'keepalives_interval': 10,
            'keepalives_count': 5,
        },
    }

    RATELIMIT_STORAGE_URI = os.environ.get('REDIS_URL') or 'memory://'
    RATELIMIT_HEADERS_ENABLED = True

    # ICA Integration
    ICA_BASE_URL = (os.environ.get('ICA_BASE_URL') or '').rstrip('/')
    ICA_CLIENT_ID = os.environ.get('ICA_CLIENT_ID', '')
    ICA_CLIENT_SECRET = os.environ.get('ICA_CLIENT_SECRET', '')
    ICA_REDIRECT_URI = os.environ.get('ICA_REDIRECT_URI', 'http://localhost:5000/auth/callback')
    ICA_ACCOUNT_URL = os.environ.get('ICA_ACCOUNT_URL', '#')

    # AI Proctoring (Phase 3 optional sibling service)
    PROCTOR_API_BASE_URL = os.environ.get('PROCTOR_API_BASE_URL', 'http://localhost:8000')
    PROCTOR_API_KEY = os.environ.get('PROCTOR_API_KEY', '')

    # Paystack + ICA Webhook Relay
    PAYSTACK_SECRET_KEY = os.environ.get('PAYSTACK_SECRET_KEY', '')
    PAYSTACK_PUBLIC_KEY = os.environ.get('PAYSTACK_PUBLIC_KEY', '')
    ICA_WEBHOOK_RELAY_SECRET = os.environ.get('ICA_WEBHOOK_RELAY_SECRET', '')

    # IES / iGlobal e-library webhook
    WEBHOOK_SECRET = os.environ.get('WEBHOOK_SECRET', '')
    IGS_WEBHOOK_SECRET = os.environ.get('IGS_WEBHOOK_SECRET', '')

    # Cloudinary Media
    CLOUDINARY_CLOUD_NAME = os.environ.get('CLOUDINARY_CLOUD_NAME', '')
    CLOUDINARY_API_KEY = os.environ.get('CLOUDINARY_API_KEY', '')
    CLOUDINARY_API_SECRET = os.environ.get('CLOUDINARY_API_SECRET', '')
    CLOUDINARY_URL = os.environ.get('CLOUDINARY_URL', '')

    # Didit KYC (Phase 3 optional)
    DIDIT_API_KEY = os.environ.get('DIDIT_API_KEY', '')
    DIDIT_WORKFLOW_ID = os.environ.get('DIDIT_WORKFLOW_ID', '')
    DIDIT_WEBHOOK_SECRET = os.environ.get('DIDIT_WEBHOOK_SECRET', '')
    DIDIT_API_URL = os.environ.get('DIDIT_API_URL', '')

    # AI Academic Assistant (Phase 2 optional LLM keys)
    GEMINI_API_KEY = os.environ.get('GEMINI_API_KEY', '')
    OPENAI_API_KEY = os.environ.get('OPENAI_API_KEY', '')
    AI_MODEL = os.environ.get('AI_MODEL', '')

    # Private IES chapter excerpt retrieval (disabled until both services are configured).
    IES_KEYPOINTS_AI_ENABLED = os.environ.get('IES_KEYPOINTS_AI_ENABLED', '').strip().lower() == 'true'
    IES_KEYPOINTS_AI_SECRET = os.environ.get('IES_KEYPOINTS_AI_SECRET', '')
    IES_KEYPOINTS_AI_BASE_URL = os.environ.get('IES_KEYPOINTS_AI_BASE_URL', 'https://iglobalseducationalservices.org')


class DevelopmentConfig(Config):
    DEBUG = True


class TestingConfig(Config):
    TESTING = True
    WTF_CSRF_ENABLED = False
    SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
    SQLALCHEMY_ENGINE_OPTIONS = {}
    RATELIMIT_STORAGE_URI = 'memory://'
    RATELIMIT_ENABLED = False
    SESSION_COOKIE_SECURE = False


class ProductionConfig(Config):
    DEBUG = False
    SESSION_COOKIE_SECURE = True


config = {
    'development': DevelopmentConfig,
    'testing': TestingConfig,
    'production': ProductionConfig,
    'default': DevelopmentConfig,
}
