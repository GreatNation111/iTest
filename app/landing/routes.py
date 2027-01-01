"""Public landing, PWA manifest/service worker, and dynamic pricing routes."""
import os
from flask import Blueprint, current_app, g, redirect, render_template, request, send_from_directory, session, url_for

from app.services.omr_viewmodels import build_landing_vm, get_qa_screen

landing_bp = Blueprint('landing', __name__)


@landing_bp.route('/manifest.webmanifest')
def webmanifest():
    resp = send_from_directory(
        os.path.join(current_app.root_path, 'static'),
        'manifest.webmanifest',
        mimetype='application/manifest+json',
    )
    resp.headers['Cache-Control'] = 'public, max-age=3600'
    return resp


@landing_bp.route('/favicon.ico')
def favicon():
    resp = send_from_directory(
        os.path.join(current_app.root_path, 'static', 'brand'),
        'favicon.ico',
        mimetype='image/x-icon',
    )
    resp.headers['Cache-Control'] = 'public, max-age=86400'
    return resp


@landing_bp.route('/sw.js')
def service_worker():
    resp = send_from_directory(
        os.path.join(current_app.root_path, 'static'),
        'sw.js',
        mimetype='application/javascript',
    )
    resp.headers['Service-Worker-Allowed'] = '/'
    resp.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    return resp


@landing_bp.route('/')
def index():
    qa = get_qa_screen()
    user = getattr(g, 'current_user', None)
    # PWA & signed-in UX: show the landing page once (when signed out).
    # Once signed in, open straight to the student homepage unless ?landing=1 or ?qa= is requested.
    is_signed_in = bool(user or session.get('access_token'))
    if is_signed_in and not qa and request.args.get('landing') != '1':
        if user and not user.onboarded and user.role == 'student':
            return redirect(url_for('student_ui.onboarding_category'))
        return redirect(url_for('student_ui.dashboard_home'))
    vm = build_landing_vm(user, qa_screen=qa)
    return render_template('omr/landing.html', vm=vm)


@landing_bp.route('/pricing')
def pricing():
    qa = get_qa_screen()
    vm = build_landing_vm(getattr(g, 'current_user', None), qa_screen=qa)
    return render_template('omr/landing.html', vm=vm)


# Public discovery endpoints. Existing account / exam API routes are untouched.
from flask import Response, jsonify
from app.landing.agent_readiness import LLMS, ORIGIN, sitemap_xml
from app.landing.public_info import render_public_info

@landing_bp.route('/about')
def about():
    return render_public_info('about')

@landing_bp.route('/contact')
def contact():
    return render_public_info('contact')

@landing_bp.route('/api-docs')
def api_docs():
    return render_public_info('api-docs')

@landing_bp.route('/sitemap.xml')
def sitemap():
    return sitemap_xml()

@landing_bp.route('/robots.txt')
def robots():
    rules = 'User-agent: *\nDisallow: /admin/\nDisallow: /dashboard\nDisallow: /auth/\nDisallow: /account\nDisallow: /onboarding/\nDisallow: /exam/\nDisallow: /results/\nDisallow: /r/\nDisallow: /_design\nDisallow: /api/\nAllow: /api/taxonomy/overview\nSitemap: ' + ORIGIN + '/sitemap.xml\n'
    return Response(rules, content_type='text/plain; charset=utf-8')

@landing_bp.route('/llms.txt')
def llms():
    return Response(LLMS, content_type='text/plain; charset=utf-8')

@landing_bp.route('/index.md')
def homepage_markdown():
    # Direct Markdown always exposes public marketing only, even with a signed-in cookie.
    return render_template('omr/landing.html', vm=build_landing_vm(None))

@landing_bp.route('/<slug>.md')
def public_markdown(slug):
    from flask import abort
    from app.student_ui import routes as student_routes
    if slug in ('about', 'contact', 'api-docs', 'link-ies'):
        return render_public_info(slug)
    views = {
        'privacy': student_routes.privacy_notice,
        'terms': student_routes.terms_of_use,
        'proctoring-policy': student_routes.proctoring_policy,
        'help': student_routes.help_centre,
    }
    if slug not in views:
        abort(404)
    return views[slug]()


@landing_bp.route('/docs')
def docs_alias():
    return redirect(url_for('landing.api_docs'), code=308)


@landing_bp.route('/openapi.json')
def openapi():
    from app.landing.public_api import openapi_document
    return jsonify(openapi_document())


@landing_bp.route('/.well-known/api-catalog')
def public_api_catalog():
    from app.landing.public_api import api_catalog
    response = jsonify(api_catalog())
    response.content_type = 'application/linkset+json; profile="https://www.rfc-editor.org/info/rfc9727"'
    return response
