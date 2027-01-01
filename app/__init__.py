from datetime import datetime, timedelta, timezone

from flask import Flask, g, render_template, request
from flask_sqlalchemy import SQLAlchemy
from config import config
from app.extensions import csrf, db, limiter


# Nigeria observes UTC+1 year-round. Resolve this for each template render,
# not at deployment or process startup, so the footer rolls over by itself.
_NIGERIA_TIME = timezone(timedelta(hours=1))


def copyright_year():
    return datetime.now(_NIGERIA_TIME).year


def create_app(config_name='default'):
    app = Flask(__name__)
    app.config.from_object(config.get(config_name, config['default']))

    db.init_app(app)
    csrf.init_app(app)
    limiter.init_app(app)

    # Register PRD 2.0 Blueprints
    from app.landing.routes import landing_bp
    app.register_blueprint(landing_bp)

    from app.auth.routes import auth_bp
    app.register_blueprint(auth_bp, url_prefix='/auth')

    from app.onboarding.routes import onboarding_bp
    app.register_blueprint(onboarding_bp)

    from app.dashboard.routes import dashboard_bp
    app.register_blueprint(dashboard_bp)

    from app.assessments.routes import assessments_bp
    app.register_blueprint(assessments_bp)

    from app.sessions.routes import sessions_bp
    app.register_blueprint(sessions_bp)

    from app.billing.routes import billing_bp
    app.register_blueprint(billing_bp)

    from app.api.webhooks import webhooks_bp
    app.register_blueprint(webhooks_bp)

    from app.users.routes import users_bp
    app.register_blueprint(users_bp)

    from app.analytics.routes import analytics_bp
    app.register_blueprint(analytics_bp)

    from app.ai_assistant.routes import ai_bp
    app.register_blueprint(ai_bp)

    from app.media.routes import media_bp
    app.register_blueprint(media_bp)

    from app.admin.routes import admin_bp
    app.register_blueprint(admin_bp)

    from app.student_ui.routes import student_ui_bp
    app.register_blueprint(student_ui_bp)

    from app.services.omr_icons import (
        omr_arrow_svg,
        omr_badge_rot,
        omr_icon,
        omr_line_chart,
        omr_logo,
        omr_sparkle_svg,
        omr_squig_svg,
    )
    from app.services.ies_assets import (
        IES_LOGO_LOCAL_URL,
        IES_LOGO_PUBLIC_URL,
        get_ies_book_cover,
        get_ies_logo_url,
        ies_logo_img,
    )
    app.jinja_env.globals.update(
        copyright_year=copyright_year,
        omr_icon=omr_icon,
        omr_logo=omr_logo,
        omr_badge_rot=omr_badge_rot,
        omr_arrow_svg=omr_arrow_svg,
        omr_squig_svg=omr_squig_svg,
        omr_sparkle_svg=omr_sparkle_svg,
        omr_line_chart=omr_line_chart,
        ies_logo_url=get_ies_logo_url,
        ies_logo_img=ies_logo_img,
        ies_book_cover=get_ies_book_cover,
        IES_LOGO_LOCAL_URL=IES_LOGO_LOCAL_URL,
        IES_LOGO_PUBLIC_URL=IES_LOGO_PUBLIC_URL,
    )

    @app.route('/health')
    def health():
        return {'status': 'ok'}

    @app.template_filter('fmt_duration')
    def _fmt_duration(seconds):
        try:
            s = max(0, int(seconds or 0))
        except (TypeError, ValueError):
            return '0m'
        mins, sec = divmod(s, 60)
        hrs, mins = divmod(mins, 60)
        if hrs:
            return f'{hrs}h {mins}m'
        if mins:
            return f'{mins}m {sec}s'
        return f'{sec}s'

    @app.template_filter('fmt_ngn')
    def _fmt_ngn(amount):
        try:
            return f"₦{float(amount):,.0f}"
        except (TypeError, ValueError):
            return "₦0"

    @app.context_processor
    def _global_template_context():
        ctx = {}
        try:
            from app.services.config_service import get_current_academic_session
            ctx['current_academic_session'] = get_current_academic_session()
        except Exception:
            ctx['current_academic_session'] = None

        user = getattr(g, 'current_user', None)
        if user:
            from app.models import Notification
            try:
                ctx['unread_notifications_count'] = Notification.query.filter_by(
                    user_id=user.id, is_read=False
                ).count()
            except Exception:
                ctx['unread_notifications_count'] = 0
        else:
            ctx['unread_notifications_count'] = 0
        return ctx

    from app.landing.agent_readiness import negotiate_response, public_context, public_404, representation
    app.after_request(negotiate_response)
    app.context_processor(public_context)

    from app.landing.public_api import TAXONOMY_PATH, api_problem
    from werkzeug.exceptions import NotFound

    @app.errorhandler(405)
    def method_not_allowed(error):
        # Preserve existing response semantics for every non-taxonomy route.
        if request.path == TAXONOMY_PATH:
            return api_problem(405, Allow=', '.join(sorted(error.valid_methods or ['GET', 'HEAD', 'OPTIONS'])))
        return error

    @app.errorhandler(404)
    def not_found(_e):
        # Only router-level misses in the API namespace. Do not replace errors
        # raised by matched private student, exam, account or billing handlers.
        if ((request.path == '/api' or request.path.startswith('/api/'))
                and isinstance(request.routing_exception, NotFound)):
            return api_problem(404)
        if (request.method in ('GET', 'HEAD')
                and not request.path.startswith(('/api/', '/auth/', '/exam/', '/dashboard/', '/admin/'))
                and (representation(request.headers.get('Accept')) == 'markdown' or request.path.endswith('.md'))):
            return public_404()
        response = app.make_response((render_template('errors/auth_error.html', title='Page Not Found', message='The requested page could not be found.'), 404))
        response.vary.add('Accept')
        return response

    return app
