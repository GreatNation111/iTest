"""Public landing and dynamic pricing routes."""
from flask import Blueprint, g, render_template

from app.services.omr_viewmodels import build_landing_vm, get_qa_screen

landing_bp = Blueprint('landing', __name__)


@landing_bp.route('/')
def index():
    qa = get_qa_screen()
    vm = build_landing_vm(getattr(g, 'current_user', None), qa_screen=qa)
    return render_template('omr/landing.html', vm=vm)


@landing_bp.route('/pricing')
def pricing():
    qa = get_qa_screen()
    vm = build_landing_vm(getattr(g, 'current_user', None), qa_screen=qa)
    return render_template('omr/landing.html', vm=vm)
