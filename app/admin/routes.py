"""Internal Administrative & Content Operations Dashboard (PRD Section 5)."""
import csv
import json
import re
import uuid
from datetime import datetime, timedelta
from io import StringIO
from flask import Blueprint, current_app, flash, g, jsonify, redirect, render_template, request, url_for

from app.auth.decorators import require_role
from app.extensions import db
from app.models import (
    AcademicSession,
    Assessment,
    AssessmentAttempt,
    AssessmentQuestion,
    AuditLog,
    Entitlement,
    ExamCategory,
    KeypointsResource,
    PackageDefinition,
    Payment,
    PlatformSetting,
    ProctoringEvent,
    Question,
    Subject,
    Subtopic,
    Topic,
    User,
)
from app.services.analytics_service import get_admin_overview_metrics
from app.services.config_service import get_current_academic_session, invalidate_settings_cache, set_setting
from app.utils.sanitize import sanitize_rich_html

admin_bp = Blueprint('admin_bp', __name__, url_prefix='/dashboard/admin')


def _audit(action: str, entity_type: str = '', entity_id: str = '', details: dict | None = None):
    db.session.add(AuditLog(
        actor_id=g.current_user.id,
        actor_email=g.current_user.email,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id or ''),
        details=details or {},
        ip_address=request.remote_addr or '',
    ))


def _slugify(text: str) -> str:
    return re.sub(r'[^a-z0-9]+', '-', (text or '').lower()).strip('-') or 'item'


@admin_bp.route('/')
@require_role('platform_admin', 'content_admin')
def home():
    overview = get_admin_overview_metrics()
    recent_students = User.query.filter_by(role='student').order_by(User.created_at.desc()).limit(6).all()
    recent_grants = Entitlement.query.order_by(Entitlement.created_at.desc()).limit(8).all()
    recent_payments = Payment.query.order_by(Payment.created_at.desc()).limit(6).all()

    return render_template(
        'admin/overview.html',
        overview=overview,
        recent_students=recent_students,
        recent_grants=recent_grants,
        recent_payments=recent_payments,
        webhook_configured=bool(current_app.config.get('IGS_WEBHOOK_SECRET')),
        webhook_url=url_for('webhooks.igs_exam_access', _external=True),
    )


# ---------------------------------------------------------------------------
# 5.2 Student Management & Entitlements (platform_admin only)
# ---------------------------------------------------------------------------

@admin_bp.route('/students')
@require_role('platform_admin')
def students():
    q = (request.args.get('q') or '').strip().lower()
    role_filter = (request.args.get('role') or '').strip()

    query = User.query
    if role_filter:
        query = query.filter_by(role=role_filter)
    if q:
        query = query.filter((User.email.ilike(f'%{q}%')) | (User.full_name.ilike(f'%{q}%')))

    users_list = query.order_by(User.created_at.desc()).limit(100).all()
    subjects = Subject.query.filter_by(is_active=True).order_by(Subject.category_id.asc(), Subject.name.asc()).all()
    categories = ExamCategory.query.filter_by(is_active=True).order_by(ExamCategory.display_order.asc()).all()
    sessions = AcademicSession.query.filter_by(is_active=True).order_by(AcademicSession.is_current.desc()).all()
    entitlements = Entitlement.query.order_by(Entitlement.created_at.desc()).limit(50).all()

    selected_id = request.args.get('inspect')
    inspected_user = db.session.get(User, selected_id) if selected_id else None
    inspected_attempts = []
    inspected_entitlements = []
    if inspected_user:
        inspected_attempts = AssessmentAttempt.query.filter_by(user_id=inspected_user.id).order_by(AssessmentAttempt.started_at.desc()).limit(20).all()
        inspected_entitlements = Entitlement.query.filter(
            (Entitlement.user_id == inspected_user.id) | (Entitlement.email == inspected_user.email)
        ).order_by(Entitlement.created_at.desc()).all()

    return render_template(
        'admin/students.html',
        users_list=users_list,
        q=q,
        role_filter=role_filter,
        subjects=subjects,
        categories=categories,
        sessions=sessions,
        entitlements=entitlements,
        inspected_user=inspected_user,
        inspected_attempts=inspected_attempts,
        inspected_entitlements=inspected_entitlements,
    )


@admin_bp.route('/students/<user_id>/toggle-suspend', methods=['POST'])
@require_role('platform_admin')
def toggle_suspend(user_id):
    user = db.session.get(User, user_id)
    if not user or user.id == g.current_user.id:
        flash('Cannot modify this user status.', 'error')
        return redirect(url_for('admin_bp.students'))
    user.is_suspended = not user.is_suspended
    _audit('user_suspend_toggled', 'user', user.id, {'is_suspended': user.is_suspended, 'email': user.email})
    db.session.commit()
    flash(f"{user.email} is now {'suspended' if user.is_suspended else 'active'}.", 'success')
    return redirect(url_for('admin_bp.students', inspect=user.id))


@admin_bp.route('/students/<user_id>/role', methods=['POST'])
@require_role('platform_admin')
def update_user_role(user_id):
    user = db.session.get(User, user_id)
    new_role = request.form.get('role')
    if not user or user.id == g.current_user.id or new_role not in ('student', 'content_admin', 'platform_admin'):
        flash('Invalid role change request.', 'error')
        return redirect(url_for('admin_bp.students'))
    old_role = user.role
    user.role = new_role
    if new_role in ('content_admin', 'platform_admin'):
        user.onboarded = True
    _audit('user_role_changed', 'user', user.id, {'from': old_role, 'to': new_role, 'email': user.email})
    db.session.commit()
    flash(f'Updated {user.email} role to {new_role}.', 'success')
    return redirect(url_for('admin_bp.students', inspect=user.id))


@admin_bp.route('/grants', methods=['POST'])
@require_role('platform_admin')
def grant_entitlement():
    raw_emails = request.form.get('emails') or ''
    emails = [e.strip().lower() for e in raw_emails.replace(';', ',').replace('\n', ',').split(',') if '@' in e]
    scope_type = request.form.get('scope_type', 'subject')
    subject_ids = [int(s) for s in request.form.getlist('subject_ids') if s.isdigit()]
    category_id = request.form.get('category_id', type=int)
    session_id = request.form.get('academic_session_id', type=int)
    days = request.form.get('duration_days', type=int) or 365
    includes_kp = bool(request.form.get('includes_keypoints'))
    notes = (request.form.get('notes') or 'Manual admin grant').strip()

    if not emails:
        flash('Provide at least one valid email address.', 'error')
        return redirect(url_for('admin_bp.students'))

    acad_session = db.session.get(AcademicSession, session_id) if session_id else get_current_academic_session()
    expires_at = (
        datetime.combine(acad_session.end_date, datetime.max.time())
        if (acad_session and acad_session.end_date and not request.form.get('duration_days'))
        else datetime.utcnow() + timedelta(days=days)
    )

    granted = 0
    for email in emails:
        user = User.query.filter_by(email=email).first()
        if scope_type in ('category_all', 'platform_all'):
            db.session.add(Entitlement(
                user_id=user.id if user else None,
                email=email,
                category_id=category_id if scope_type == 'category_all' else None,
                academic_session_id=acad_session.id if acad_session else None,
                scope_type=scope_type,
                includes_keypoints=includes_kp,
                source='admin-manual',
                payment_reference=f'manual:{uuid.uuid4().hex[:10]}',
                status='active',
                starts_at=datetime.utcnow(),
                expires_at=expires_at,
                granted_by_id=g.current_user.id,
                notes=notes,
            ))
            granted += 1
        else:
            for sid in subject_ids:
                subj = db.session.get(Subject, sid)
                if not subj:
                    continue
                db.session.add(Entitlement(
                    user_id=user.id if user else None,
                    email=email,
                    category_id=subj.category_id,
                    academic_session_id=acad_session.id if acad_session else None,
                    scope_type='subject',
                    subject_id=subj.id,
                    includes_keypoints=includes_kp,
                    source='admin-manual',
                    payment_reference=f'manual:{uuid.uuid4().hex[:10]}',
                    status='active',
                    starts_at=datetime.utcnow(),
                    expires_at=expires_at,
                    granted_by_id=g.current_user.id,
                    notes=notes,
                ))
                granted += 1

    _audit('manual_entitlement_granted', 'entitlement', '', {'emails': emails, 'count': granted, 'scope': scope_type})
    db.session.commit()
    flash(f'Granted {granted} entitlement(s) across {len(emails)} email(s).', 'success')
    return redirect(url_for('admin_bp.students'))


@admin_bp.route('/grants/<int:grant_id>/revoke', methods=['POST'])
@require_role('platform_admin')
def revoke_entitlement(grant_id):
    ent = db.session.get(Entitlement, grant_id)
    if not ent or ent.revoked_at:
        flash('Entitlement not found or already revoked.', 'error')
        return redirect(url_for('admin_bp.students'))
    ent.status = 'revoked'
    ent.revoked_at = datetime.utcnow()
    _audit('entitlement_revoked', 'entitlement', ent.id, {'email': ent.email})
    db.session.commit()
    flash(f'Revoked entitlement for {ent.email}.', 'success')
    return redirect(url_for('admin_bp.students'))


# ---------------------------------------------------------------------------
# 5.6 Taxonomy & Keypoints Content Management (platform_admin + content_admin)
# ---------------------------------------------------------------------------

@admin_bp.route('/taxonomy')
@require_role('platform_admin', 'content_admin')
def taxonomy():
    categories = ExamCategory.query.order_by(ExamCategory.display_order.asc(), ExamCategory.id.asc()).all()
    sessions = AcademicSession.query.order_by(AcademicSession.is_current.desc(), AcademicSession.id.desc()).all()
    subjects = Subject.query.order_by(Subject.category_id.asc(), Subject.display_order.asc(), Subject.name.asc()).all()
    topics = Topic.query.order_by(Topic.subject_id.asc(), Topic.syllabus_order.asc(), Topic.name.asc()).all()
    keypoints = KeypointsResource.query.order_by(KeypointsResource.id.desc()).limit(50).all()
    return render_template(
        'admin/taxonomy.html',
        categories=categories,
        sessions=sessions,
        subjects=subjects,
        topics=topics,
        keypoints=keypoints,
    )


@admin_bp.route('/taxonomy/category', methods=['POST'])
@require_role('platform_admin', 'content_admin')
def save_category():
    code = (request.form.get('code') or '').strip().upper()
    name = (request.form.get('name') or code).strip()
    desc = (request.form.get('description') or '').strip()
    if not code or not name:
        flash('Category code and name are required.', 'error')
        return redirect(url_for('admin_bp.taxonomy'))
    cat = ExamCategory.query.filter_by(code=code).first()
    if not cat:
        cat = ExamCategory(code=code, name=name, description=desc, is_active=True)
        db.session.add(cat)
    else:
        cat.name = name
        cat.description = desc
    _audit('category_saved', 'exam_category', code)
    db.session.commit()
    flash(f'Category {code} saved.', 'success')
    return redirect(url_for('admin_bp.taxonomy'))


@admin_bp.route('/taxonomy/session', methods=['POST'])
@require_role('platform_admin', 'content_admin')
def save_session():
    name = (request.form.get('name') or '').strip()
    if not name:
        flash('Academic session label is required.', 'error')
        return redirect(url_for('admin_bp.taxonomy'))
    is_current = bool(request.form.get('is_current'))
    start_str = request.form.get('start_date') or ''
    end_str = request.form.get('end_date') or ''

    if is_current:
        AcademicSession.query.update({'is_current': False})

    sess = AcademicSession.query.filter_by(name=name).first()
    if not sess:
        sess = AcademicSession(name=name, is_active=True)
        db.session.add(sess)
    sess.is_current = is_current
    if start_str:
        sess.start_date = datetime.strptime(start_str, '%Y-%m-%d').date()
    if end_str:
        sess.end_date = datetime.strptime(end_str, '%Y-%m-%d').date()

    _audit('academic_session_saved', 'academic_session', name, {'is_current': is_current})
    db.session.commit()
    flash(f'Academic session {name} saved.', 'success')
    return redirect(url_for('admin_bp.taxonomy'))


@admin_bp.route('/taxonomy/subject', methods=['POST'])
@require_role('platform_admin', 'content_admin')
def save_subject():
    cat_id = request.form.get('category_id', type=int)
    code = (request.form.get('code') or '').strip().upper()
    name = (request.form.get('name') or '').strip()
    catalog_key = (request.form.get('catalog_key') or '').strip().lower() or None
    accent = (request.form.get('accent_color') or '#5521B5').strip()
    desc = (request.form.get('description') or '').strip()
    if not cat_id or not code or not name:
        flash('Category, code, and subject name are required.', 'error')
        return redirect(url_for('admin_bp.taxonomy'))

    subj = Subject.query.filter_by(category_id=cat_id, code=code).first()
    if not subj:
        subj = Subject(category_id=cat_id, code=code, name=name, catalog_key=catalog_key, accent_color=accent, description=desc, is_active=True)
        db.session.add(subj)
    else:
        subj.name = name
        subj.catalog_key = catalog_key
        subj.accent_color = accent
        subj.description = desc
    _audit('subject_saved', 'subject', code, {'category_id': cat_id, 'name': name})
    db.session.commit()
    flash(f'Subject {name} ({code}) saved.', 'success')
    return redirect(url_for('admin_bp.taxonomy'))


@admin_bp.route('/taxonomy/subject/<int:subject_id>/toggle', methods=['POST'])
@require_role('platform_admin', 'content_admin')
def toggle_subject(subject_id):
    subj = db.session.get(Subject, subject_id)
    if subj:
        subj.is_active = not subj.is_active
        _audit('subject_toggled', 'subject', subj.id, {'is_active': subj.is_active})
        db.session.commit()
        flash(f"{subj.name} {'activated' if subj.is_active else 'deactivated'}.", 'success')
    return redirect(url_for('admin_bp.taxonomy'))


@admin_bp.route('/taxonomy/topic', methods=['POST'])
@require_role('platform_admin', 'content_admin')
def save_topic():
    subject_id = request.form.get('subject_id', type=int)
    name = (request.form.get('name') or '').strip()
    subtopic_name = (request.form.get('subtopic_name') or '').strip()
    if not subject_id or not name:
        flash('Subject and topic name are required.', 'error')
        return redirect(url_for('admin_bp.taxonomy'))
    slug = _slugify(name)
    topic = Topic.query.filter_by(subject_id=subject_id, slug=slug).first()
    if not topic:
        topic = Topic(subject_id=subject_id, name=name, slug=slug, is_active=True)
        db.session.add(topic)
        db.session.flush()
    if subtopic_name:
        db.session.add(Subtopic(topic_id=topic.id, name=subtopic_name, is_active=True))
    _audit('topic_saved', 'topic', topic.id, {'name': name})
    db.session.commit()
    flash(f'Topic "{name}" saved.', 'success')
    return redirect(url_for('admin_bp.taxonomy'))


@admin_bp.route('/taxonomy/keypoints', methods=['POST'])
@require_role('platform_admin', 'content_admin')
def save_keypoints():
    subject_id = request.form.get('subject_id', type=int)
    topic_id = request.form.get('topic_id', type=int) or None
    title = (request.form.get('title') or '').strip()
    external_url = (request.form.get('external_url') or '').strip()
    book_code = (request.form.get('book_code') or '').strip()
    resource_type = request.form.get('resource_type', 'chapter')
    subj = db.session.get(Subject, subject_id) if subject_id else None
    if not subj or not title:
        flash('Subject and Keypoints resource title are required.', 'error')
        return redirect(url_for('admin_bp.taxonomy'))

    db.session.add(KeypointsResource(
        category_id=subj.category_id,
        subject_id=subj.id,
        topic_id=topic_id,
        title=title,
        resource_type=resource_type,
        external_url=external_url,
        book_code=book_code,
        is_active=True,
    ))
    _audit('keypoints_resource_added', 'keypoints_resource', title)
    db.session.commit()
    flash(f'Linked Keypoints resource "{title}".', 'success')
    return redirect(url_for('admin_bp.taxonomy'))


# ---------------------------------------------------------------------------
# 5.3 Question Bank & Review Studio (platform_admin + content_admin)
# ---------------------------------------------------------------------------

@admin_bp.route('/questions')
@require_role('platform_admin', 'content_admin')
def questions():
    subject_id = request.args.get('subject_id', type=int)
    status_filter = (request.args.get('status') or '').strip()
    qtype_filter = (request.args.get('qtype') or '').strip()

    query = Question.query
    if subject_id:
        query = query.filter_by(subject_id=subject_id)
    if status_filter == 'placeholder':
        query = query.filter_by(is_placeholder=True)
    elif status_filter:
        query = query.filter_by(review_status=status_filter)
    if qtype_filter:
        query = query.filter_by(question_type=qtype_filter)

    items = query.order_by(Question.updated_at.desc()).limit(100).all()
    subjects = Subject.query.filter_by(is_active=True).order_by(Subject.category_id.asc(), Subject.name.asc()).all()
    topics = Topic.query.filter_by(is_active=True).order_by(Topic.subject_id.asc(), Topic.name.asc()).all()

    return render_template(
        'admin/questions.html',
        questions=items,
        subjects=subjects,
        topics=topics,
        subject_id=subject_id,
        status_filter=status_filter,
        qtype_filter=qtype_filter,
    )


@admin_bp.route('/questions/save', methods=['POST'])
@require_role('platform_admin', 'content_admin')
def save_question():
    data = request.get_json(silent=True) if request.is_json else request.form
    qid = (data.get('question_id') or '').strip()
    subject_id = int(data.get('subject_id') or 0)
    subj = db.session.get(Subject, subject_id)
    if not subj:
        return (jsonify({'error': 'Valid subject is required.'}), 400) if request.is_json else redirect(url_for('admin_bp.questions'))

    qtype = (data.get('question_type') or 'mcq').strip().lower()
    if qtype not in ('mcq', 'true_false', 'fill_gap', 'numerical'):
        qtype = 'mcq'

    q_text = sanitize_rich_html(data.get('question_text') or '')
    explanation = sanitize_rich_html(data.get('explanation') or '')
    if not q_text:
        return (jsonify({'error': 'Question text is required.'}), 400) if request.is_json else redirect(url_for('admin_bp.questions'))

    options = []
    correct_answer = ''
    if qtype == 'mcq':
        if request.is_json and isinstance(data.get('options'), list):
            for idx, opt in enumerate(data['options']):
                oid = opt.get('id') or f'opt_{uuid.uuid4().hex[:8]}'
                options.append({
                    'id': oid,
                    'key': opt.get('key') or chr(65 + idx),
                    'text': sanitize_rich_html(opt.get('text') or ''),
                })
            correct_answer = str(data.get('correct_answer') or (options[0]['id'] if options else ''))
        else:
            corr_key = (data.get('correct_key') or 'A').upper()
            for key in ('A', 'B', 'C', 'D'):
                txt = sanitize_rich_html(data.get(f'option_{key.lower()}') or '')
                if txt:
                    oid = f'opt_{uuid.uuid4().hex[:8]}'
                    options.append({'id': oid, 'key': key, 'text': txt})
                    if key == corr_key:
                        correct_answer = oid
    elif qtype == 'true_false':
        options = [
            {'id': 'true', 'key': 'T', 'text': 'True'},
            {'id': 'false', 'key': 'F', 'text': 'False'},
        ]
        correct_answer = 'true' if str(data.get('correct_answer') or data.get('correct_tf') or 'true').lower() == 'true' else 'false'
    else:
        correct_answer = str(data.get('correct_answer') or '').strip()

    review_status = data.get('review_status') or 'draft'
    if review_status not in ('draft', 'under_review', 'approved', 'published', 'archived'):
        review_status = 'draft'

    q = db.session.get(Question, qid) if qid else None
    if not q:
        q = Question(id=uuid.uuid4().hex, created_by_id=g.current_user.id)
        db.session.add(q)

    q.category_id = subj.category_id
    q.subject_id = subj.id
    q.topic_id = int(data['topic_id']) if data.get('topic_id') and str(data['topic_id']).isdigit() else None
    q.question_text = q_text
    q.question_type = qtype
    q.image_url = (data.get('image_url') or '').strip()
    q.options = options
    q.correct_answer = correct_answer
    q.numeric_tolerance = float(data.get('numeric_tolerance') or 0.001)
    q.explanation = explanation
    q.difficulty = data.get('difficulty') if data.get('difficulty') in ('easy', 'medium', 'hard') else 'medium'
    q.exam_year = int(data['exam_year']) if str(data.get('exam_year') or '').isdigit() else None
    q.source_reference = (data.get('source_reference') or '').strip()
    q.marks = float(data.get('marks') or 1)
    q.review_status = review_status
    q.is_placeholder = False
    q.updated_at = datetime.utcnow()

    _audit('question_saved', 'question', q.id, {'subject_id': subj.id, 'review_status': review_status, 'type': qtype})
    db.session.commit()

    if request.is_json:
        return jsonify({'success': True, 'question_id': q.id})
    flash('Question saved to Question Bank.', 'success')
    return redirect(url_for('admin_bp.questions', subject_id=subj.id))


@admin_bp.route('/questions/<question_id>/status', methods=['POST'])
@require_role('platform_admin', 'content_admin')
def update_question_status(question_id):
    q = db.session.get(Question, question_id)
    new_status = request.form.get('review_status')
    if not q or new_status not in ('draft', 'under_review', 'approved', 'published', 'archived'):
        flash('Invalid question status transition.', 'error')
        return redirect(url_for('admin_bp.questions'))
    q.review_status = new_status
    q.reviewed_by_id = g.current_user.id
    _audit('question_status_changed', 'question', q.id, {'review_status': new_status})
    db.session.commit()
    flash(f'Question moved to {new_status.replace("_", " ").title()}.', 'success')
    return redirect(request.referrer or url_for('admin_bp.questions'))


@admin_bp.route('/questions/import', methods=['POST'])
@require_role('platform_admin', 'content_admin')
def bulk_import_questions():
    subject_id = request.form.get('subject_id', type=int)
    subj = db.session.get(Subject, subject_id) if subject_id else None
    if not subj:
        flash('Select a target subject before importing.', 'error')
        return redirect(url_for('admin_bp.questions'))

    file = request.files.get('file')
    if not file or not file.filename:
        flash('Please upload a CSV or JSON file.', 'error')
        return redirect(url_for('admin_bp.questions'))

    target_status = request.form.get('review_status', 'draft')
    if target_status not in ('draft', 'under_review', 'published'):
        target_status = 'draft'
    if target_status == 'published' and g.current_user.role != 'platform_admin':
        target_status = 'under_review'

    topic_by_name = {t.name.strip().lower(): t for t in Topic.query.filter_by(subject_id=subj.id).all()}
    imported = 0

    try:
        raw_text = file.read().decode('utf-8-sig')
        if file.filename.lower().endswith('.json'):
            payload = json.loads(raw_text)
            rows = payload.get('questions', payload) if isinstance(payload, dict) else payload
        else:
            rows = list(csv.DictReader(StringIO(raw_text)))

        for row in rows:
            q_text = sanitize_rich_html(row.get('question_text') or row.get('text') or '')
            if not q_text:
                continue
            qtype = (row.get('question_type') or row.get('type') or 'mcq').strip().lower()
            if qtype not in ('mcq', 'true_false', 'fill_gap', 'numerical'):
                qtype = 'mcq'

            topic_obj = None
            t_name = (row.get('topic') or '').strip().lower()
            if t_name:
                topic_obj = topic_by_name.get(t_name)
                if not topic_obj:
                    topic_obj = Topic(subject_id=subj.id, name=row.get('topic').strip(), slug=_slugify(t_name), is_active=True)
                    db.session.add(topic_obj)
                    db.session.flush()
                    topic_by_name[t_name] = topic_obj

            options = []
            corr = str(row.get('correct_answer') or '').strip()
            if qtype == 'mcq':
                corr_key = corr.upper()
                corr_id = ''
                for key, col in (('A', 'option_a'), ('B', 'option_b'), ('C', 'option_c'), ('D', 'option_d')):
                    val = sanitize_rich_html(row.get(col) or '')
                    if val:
                        oid = f'opt_{uuid.uuid4().hex[:8]}'
                        options.append({'id': oid, 'key': key, 'text': val})
                        if key == corr_key:
                            corr_id = oid
                corr = corr_id or (options[0]['id'] if options else '')
            elif qtype == 'true_false':
                options = [{'id': 'true', 'key': 'T', 'text': 'True'}, {'id': 'false', 'key': 'F', 'text': 'False'}]
                corr = 'true' if corr.lower() in ('true', 't', '1') else 'false'

            db.session.add(Question(
                id=uuid.uuid4().hex,
                category_id=subj.category_id,
                subject_id=subj.id,
                topic_id=topic_obj.id if topic_obj else None,
                question_text=q_text,
                question_type=qtype,
                options=options,
                correct_answer=corr,
                explanation=sanitize_rich_html(row.get('explanation') or ''),
                difficulty=(row.get('difficulty') or 'medium').strip().lower() if (row.get('difficulty') or '').strip().lower() in ('easy', 'medium', 'hard') else 'medium',
                exam_year=int(row['exam_year']) if str(row.get('exam_year') or '').isdigit() else None,
                source_reference=(row.get('source') or 'Bulk Import').strip(),
                marks=float(row.get('marks') or 1),
                review_status=target_status,
                is_placeholder=False,
                created_by_id=g.current_user.id,
            ))
            imported += 1

        _audit('questions_bulk_imported', 'subject', subj.id, {'count': imported, 'status': target_status})
        db.session.commit()
        flash(f'Imported {imported} question(s) into {subj.name} ({target_status}).', 'success')
    except Exception as exc:
        db.session.rollback()
        flash(f'Import failed: {exc}', 'error')

    return redirect(url_for('admin_bp.questions', subject_id=subj.id))


# ---------------------------------------------------------------------------
# 5.4 Examination Management (platform_admin + content_admin)
# ---------------------------------------------------------------------------

@admin_bp.route('/assessments')
@require_role('platform_admin', 'content_admin')
def assessments():
    items = Assessment.query.order_by(Assessment.created_at.desc()).all()
    subjects = Subject.query.filter_by(is_active=True).order_by(Subject.category_id.asc(), Subject.name.asc()).all()
    sessions = AcademicSession.query.filter_by(is_active=True).all()
    return render_template('admin/assessments.html', assessments=items, subjects=subjects, sessions=sessions)


@admin_bp.route('/assessments/save', methods=['POST'])
@require_role('platform_admin', 'content_admin')
def save_assessment():
    title = (request.form.get('title') or '').strip()
    subject_id = request.form.get('subject_id', type=int)
    subj = db.session.get(Subject, subject_id) if subject_id else None
    if not title or not subj:
        flash('Title and subject are required.', 'error')
        return redirect(url_for('admin_bp.assessments'))

    duration = request.form.get('duration_minutes', type=int) or 60
    total_q = request.form.get('total_questions', type=int) or 20
    assm_type = request.form.get('assessment_type', 'mock')
    if assm_type not in ('timed', 'mock'):
        assm_type = 'mock'
    status = request.form.get('status', 'draft')
    if status not in ('draft', 'published', 'archived'):
        status = 'draft'

    slug = f"{_slugify(title)}-{uuid.uuid4().hex[:6]}"
    assm = Assessment(
        id=uuid.uuid4().hex,
        title=title,
        slug=slug,
        assessment_type=assm_type,
        category_id=subj.category_id,
        academic_session_id=request.form.get('academic_session_id', type=int) or None,
        subject_id=subj.id,
        instructions=(request.form.get('instructions') or '').strip(),
        duration_minutes=duration,
        total_questions=total_q,
        randomize_questions=bool(request.form.get('randomize_questions')),
        randomize_options=bool(request.form.get('randomize_options')),
        passing_score_pct=float(request.form.get('passing_score_pct') or 50),
        allow_retake=bool(request.form.get('allow_retake')),
        max_attempts=request.form.get('max_attempts', type=int) or None,
        proctoring_enabled=bool(request.form.get('proctoring_enabled')),
        status=status,
        created_by_id=g.current_user.id,
    )
    db.session.add(assm)
    db.session.flush()

    # Attach up to total_q published questions from the subject automatically
    pool = Question.query.filter_by(subject_id=subj.id, review_status='published').limit(total_q).all()
    for idx, q in enumerate(pool, start=1):
        db.session.add(AssessmentQuestion(assessment_id=assm.id, question_id=q.id, display_order=idx))

    _audit('assessment_created', 'assessment', assm.id, {'title': title, 'status': status})
    db.session.commit()
    flash(f'Assessment "{title}" created ({len(pool)} published questions linked).', 'success')
    return redirect(url_for('admin_bp.assessments'))


@admin_bp.route('/assessments/<assessment_id>/status', methods=['POST'])
@require_role('platform_admin', 'content_admin')
def toggle_assessment_status(assessment_id):
    assm = db.session.get(Assessment, assessment_id)
    new_status = request.form.get('status')
    if assm and new_status in ('draft', 'published', 'archived'):
        assm.status = new_status
        _audit('assessment_status_changed', 'assessment', assm.id, {'status': new_status})
        db.session.commit()
        flash(f'{assm.title} set to {new_status}.', 'success')
    return redirect(url_for('admin_bp.assessments'))


# ---------------------------------------------------------------------------
# 5.5 Subscriptions, Payments & Dynamic Platform Configuration (platform_admin)
# ---------------------------------------------------------------------------

@admin_bp.route('/commerce')
@require_role('platform_admin')
def commerce():
    packages = PackageDefinition.query.order_by(PackageDefinition.id.asc()).all()
    settings_rows = PlatformSetting.query.order_by(PlatformSetting.category.asc(), PlatformSetting.key.asc()).all()
    payments = Payment.query.order_by(Payment.created_at.desc()).limit(50).all()
    categories = ExamCategory.query.filter_by(is_active=True).all()
    return render_template(
        'admin/commerce.html',
        packages=packages,
        settings_rows=settings_rows,
        payments=payments,
        categories=categories,
    )


@admin_bp.route('/commerce/package', methods=['POST'])
@require_role('platform_admin')
def save_package():
    pkg_id = request.form.get('package_id', type=int)
    pkg = db.session.get(PackageDefinition, pkg_id) if pkg_id else None
    code = (request.form.get('code') or '').strip().lower()
    name = (request.form.get('name') or '').strip()
    if not pkg and not (code and name):
        flash('Package code and name are required.', 'error')
        return redirect(url_for('admin_bp.commerce'))

    if not pkg:
        pkg = PackageDefinition(code=code, name=name)
        db.session.add(pkg)
    else:
        pkg.name = name or pkg.name

    pkg.source = request.form.get('source', pkg.source or 'itest_direct')
    pkg.category_id = request.form.get('category_id', type=int) or None
    pkg.price_ngn = float(request.form.get('price_ngn') or 0)
    pkg.duration_days = request.form.get('duration_days', type=int) or 365
    pkg.academic_session_bound = bool(request.form.get('academic_session_bound'))
    pkg.unlock_all_subjects = bool(request.form.get('unlock_all_subjects'))
    pkg.includes_keypoints = bool(request.form.get('includes_keypoints'))
    pkg.is_active = bool(request.form.get('is_active'))
    pkg.description = (request.form.get('description') or '').strip()

    _audit('package_saved', 'package_definition', pkg.code, {'price_ngn': float(pkg.price_ngn), 'is_active': pkg.is_active})
    db.session.commit()
    flash(f'Package "{pkg.name}" updated.', 'success')
    return redirect(url_for('admin_bp.commerce'))


@admin_bp.route('/commerce/settings', methods=['POST'])
@require_role('platform_admin')
def update_platform_settings():
    for row in PlatformSetting.query.all():
        field_name = f'setting_{row.key}'
        if isinstance(row.value, bool):
            new_val = field_name in request.form
        elif isinstance(row.value, int):
            raw = request.form.get(field_name)
            try:
                new_val = int(raw) if raw is not None else row.value
            except ValueError:
                new_val = row.value
        else:
            new_val = request.form.get(field_name, row.value)
        set_setting(row.key, new_val, actor_id=g.current_user.id)

    invalidate_settings_cache()
    _audit('platform_settings_updated', 'platform_settings', 'bulk')
    db.session.commit()
    flash('Platform settings updated dynamically.', 'success')
    return redirect(url_for('admin_bp.commerce'))


# ---------------------------------------------------------------------------
# 5.7 Proctoring Review & Audit Logs (platform_admin)
# ---------------------------------------------------------------------------

@admin_bp.route('/proctoring')
@require_role('platform_admin')
def proctoring():
    flagged_attempts = AssessmentAttempt.query.filter(
        AssessmentAttempt.review_outcome != 'clean'
    ).order_by(AssessmentAttempt.submitted_at.desc().nullslast()).limit(50).all()
    events = ProctoringEvent.query.order_by(ProctoringEvent.occurred_at.desc()).limit(100).all()
    return render_template('admin/proctoring.html', flagged_attempts=flagged_attempts, events=events)


@admin_bp.route('/proctoring/<attempt_id>/review', methods=['POST'])
@require_role('platform_admin')
def review_proctoring(attempt_id):
    attempt = db.session.get(AssessmentAttempt, attempt_id)
    outcome = request.form.get('review_outcome')
    if attempt and outcome in ('cleared', 'invalidated', 'flagged_pending_review'):
        attempt.review_outcome = outcome
        notes = (request.form.get('review_notes') or '').strip()
        for ev in ProctoringEvent.query.filter_by(attempt_id=attempt.id).all():
            ev.reviewed_by_id = g.current_user.id
            ev.reviewed_at = datetime.utcnow()
            if notes:
                ev.review_notes = notes
        _audit('proctoring_reviewed', 'assessment_attempt', attempt.id, {'outcome': outcome})
        db.session.commit()
        flash(f'Recorded proctoring outcome: {outcome}.', 'success')
    return redirect(url_for('admin_bp.proctoring'))


@admin_bp.route('/audit-logs')
@require_role('platform_admin')
def audit_logs():
    logs = AuditLog.query.order_by(AuditLog.created_at.desc()).limit(120).all()
    return render_template('admin/audit_logs.html', logs=logs)
