"""Student-focused onboarding (Category -> Academic Session -> Registered Subjects)."""
from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from app.auth.decorators import require_auth
from app.models import AcademicSession, ExamCategory, Subject
from app.users.service import update_student_academic_setup

onboarding_bp = Blueprint('onboarding', __name__, url_prefix='/onboarding')


@onboarding_bp.route('/', methods=['GET', 'POST'])
@require_auth()
def index():
    if g.current_user.onboarded or g.current_user.role != 'student':
        return redirect(url_for('dashboard.index'))

    categories = ExamCategory.query.filter_by(is_active=True).order_by(ExamCategory.display_order.asc()).all()
    sessions = AcademicSession.query.filter_by(is_active=True).order_by(AcademicSession.is_current.desc(), AcademicSession.id.desc()).all()
    subjects = Subject.query.filter_by(is_active=True).order_by(Subject.display_order.asc(), Subject.name.asc()).all()

    if request.method == 'POST':
        try:
            category_id = int(request.form.get('exam_category_id') or 0)
            session_id = int(request.form.get('academic_session_id') or 0)
            subject_ids = [int(s) for s in request.form.getlist('subject_ids') if s.isdigit()]
            phone = request.form.get('phone', '').strip()
            update_student_academic_setup(
                g.current_user,
                category_id=category_id,
                academic_session_id=session_id,
                subject_ids=subject_ids,
                phone=phone,
            )
            flash('Your A-Level preparation workspace is ready!', 'success')
            return redirect(url_for('dashboard.index'))
        except ValueError as exc:
            flash(str(exc), 'error')

    palette = [
        '#6320EE', '#2563EB', '#059669', '#D97706', '#BE185D',
        '#0F766E', '#7C3AED', '#0369A1', '#EA580C', '#4F46E5',
    ]
    subjects_by_cat = {}
    for idx, s in enumerate(subjects):
        subjects_by_cat.setdefault(s.category_id, []).append({
            'id': s.id,
            'name': s.name,
            'code': s.code,
            'icon': s.icon or 'book-open',
            'description': s.description or '',
            'accent_color': s.accent_color or palette[idx % len(palette)],
        })

    return render_template(
        'onboarding/index.html',
        categories=categories,
        sessions=sessions,
        subjects_by_cat=subjects_by_cat,
    )
