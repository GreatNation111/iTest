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
