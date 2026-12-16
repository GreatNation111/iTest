import uuid
from datetime import datetime
from app.extensions import db


def _uuid() -> str:
    return uuid.uuid4().hex


# ---------------------------------------------------------------------------
# Identity, Academic Hierarchy & Student Profiles
# ---------------------------------------------------------------------------

class User(db.Model):
    __tablename__ = 'users'

    id = db.Column(db.String(64), primary_key=True, default=_uuid)
    ica_sub = db.Column(db.Text, unique=True, index=True, nullable=True)
    email = db.Column(db.Text, unique=True, index=True, nullable=False)
    full_name = db.Column(db.Text, nullable=False, default='Student')
    phone = db.Column(db.Text)
    avatar_url = db.Column(db.Text)
    # 'student' | 'content_admin' | 'platform_admin'
    role = db.Column(db.String(32), nullable=False, default='student', index=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    is_suspended = db.Column(db.Boolean, nullable=False, default=False)
    onboarded = db.Column(db.Boolean, nullable=False, default=False)
    liveness_status = db.Column(db.String(32), nullable=False, default='not_started')
    liveness_data = db.Column(db.JSON)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)
    last_login_at = db.Column(db.DateTime(timezone=True), nullable=False, default=datetime.utcnow)

    profile = db.relationship('StudentProfile', back_populates='user', uselist=False, cascade='all, delete-orphan')
    registered_subjects = db.relationship('StudentSubject', back_populates='user', cascade='all, delete-orphan')

    def __repr__(self):
        return f'<User {self.email} ({self.role})>'


class ExamCategory(db.Model):
    __tablename__ = 'exam_categories'

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(32), unique=True, nullable=False, index=True)  # 'JUPEB', 'IJMB'
    name = db.Column(db.Text, nullable=False)
    description = db.Column(db.Text)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    display_order = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=datetime.utcnow)

    subjects = db.relationship('Subject', back_populates='category', cascade='all, delete-orphan')


class AcademicSession(db.Model):
    __tablename__ = 'academic_sessions'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(64), unique=True, nullable=False)  # e.g. '2026/2027'
    start_date = db.Column(db.Date)
    end_date = db.Column(db.Date)
    is_current = db.Column(db.Boolean, nullable=False, default=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=datetime.utcnow)


class Subject(db.Model):
    __tablename__ = 'subjects'

    id = db.Column(db.Integer, primary_key=True)
    category_id = db.Column(db.Integer, db.ForeignKey('exam_categories.id', ondelete='CASCADE'), nullable=False, index=True)
    code = db.Column(db.String(32), nullable=False)
    name = db.Column(db.Text, nullable=False)
    catalog_key = db.Column(db.String(128), unique=True, index=True)  # e.g. 'jupeb-mathematics'
    description = db.Column(db.Text)
    icon = db.Column(db.String(64), default='book-open')
    accent_color = db.Column(db.String(32), default='#5521B5')
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    display_order = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=datetime.utcnow)

    category = db.relationship('ExamCategory', back_populates='subjects')
    topics = db.relationship('Topic', back_populates='subject', cascade='all, delete-orphan')

    __table_args__ = (
        db.UniqueConstraint('category_id', 'code', name='uq_subject_category_code'),
    )


class Topic(db.Model):
    __tablename__ = 'topics'

    id = db.Column(db.Integer, primary_key=True)
    subject_id = db.Column(db.Integer, db.ForeignKey('subjects.id', ondelete='CASCADE'), nullable=False, index=True)
    academic_session_id = db.Column(db.Integer, db.ForeignKey('academic_sessions.id', ondelete='SET NULL'), nullable=True)
    name = db.Column(db.Text, nullable=False)
    slug = db.Column(db.String(128), nullable=False)
    description = db.Column(db.Text)
    syllabus_order = db.Column(db.Integer, nullable=False, default=0)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=datetime.utcnow)

    subject = db.relationship('Subject', back_populates='topics')
    subtopics = db.relationship('Subtopic', back_populates='topic', cascade='all, delete-orphan')

    __table_args__ = (
        db.UniqueConstraint('subject_id', 'slug', name='uq_topic_subject_slug'),
    )


class Subtopic(db.Model):
    __tablename__ = 'subtopics'

    id = db.Column(db.Integer, primary_key=True)
    topic_id = db.Column(db.Integer, db.ForeignKey('topics.id', ondelete='CASCADE'), nullable=False, index=True)
    name = db.Column(db.Text, nullable=False)
    description = db.Column(db.Text)
    display_order = db.Column(db.Integer, nullable=False, default=0)
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    topic = db.relationship('Topic', back_populates='subtopics')


class StudentProfile(db.Model):
    __tablename__ = 'student_profiles'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.String(64), db.ForeignKey('users.id', ondelete='CASCADE'), unique=True, nullable=False)
    exam_category_id = db.Column(db.Integer, db.ForeignKey('exam_categories.id', ondelete='SET NULL'), nullable=True)
    academic_session_id = db.Column(db.Integer, db.ForeignKey('academic_sessions.id', ondelete='SET NULL'), nullable=True)
    target_score_pct = db.Column(db.Integer, default=80)
    study_streak_days = db.Column(db.Integer, default=0)
    last_practice_date = db.Column(db.Date)
    push_notifications_enabled = db.Column(db.Boolean, nullable=False, default=True)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    user = db.relationship('User', back_populates='profile')
    exam_category = db.relationship('ExamCategory')
    academic_session = db.relationship('AcademicSession')


class StudentSubject(db.Model):
    __tablename__ = 'student_subjects'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.String(64), db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    subject_id = db.Column(db.Integer, db.ForeignKey('subjects.id', ondelete='CASCADE'), nullable=False, index=True)
    academic_session_id = db.Column(db.Integer, db.ForeignKey('academic_sessions.id', ondelete='SET NULL'), nullable=True)
    registered_at = db.Column(db.DateTime(timezone=True), nullable=False, default=datetime.utcnow)

    user = db.relationship('User', back_populates='registered_subjects')
    subject = db.relationship('Subject')
    academic_session = db.relationship('AcademicSession')

    __table_args__ = (
        db.UniqueConstraint('user_id', 'subject_id', 'academic_session_id', name='uq_student_subject_session'),
    )


# ---------------------------------------------------------------------------
# Question Bank, Assessments, CBT Attempts & Granular Responses
# ---------------------------------------------------------------------------

class Question(db.Model):
    __tablename__ = 'questions'

    id = db.Column(db.String(64), primary_key=True, default=_uuid)
    category_id = db.Column(db.Integer, db.ForeignKey('exam_categories.id', ondelete='CASCADE'), nullable=False, index=True)
    academic_session_id = db.Column(db.Integer, db.ForeignKey('academic_sessions.id', ondelete='SET NULL'), nullable=True)
    subject_id = db.Column(db.Integer, db.ForeignKey('subjects.id', ondelete='CASCADE'), nullable=False, index=True)
    topic_id = db.Column(db.Integer, db.ForeignKey('topics.id', ondelete='SET NULL'), nullable=True, index=True)
    subtopic_id = db.Column(db.Integer, db.ForeignKey('subtopics.id', ondelete='SET NULL'), nullable=True)

    question_text = db.Column(db.Text, nullable=False)
    # 'mcq' | 'true_false' | 'fill_gap' | 'numerical'
    question_type = db.Column(db.String(32), nullable=False, default='mcq', index=True)
    image_url = db.Column(db.Text)
    options = db.Column(db.JSON, nullable=False, default=list)
    correct_answer = db.Column(db.Text, nullable=False)
    numeric_tolerance = db.Column(db.Numeric(10, 4), nullable=False, default=0.001)
    explanation = db.Column(db.Text, default='')
    # 'easy' | 'medium' | 'hard'
    difficulty = db.Column(db.String(16), nullable=False, default='medium', index=True)
    exam_year = db.Column(db.Integer)
    source_reference = db.Column(db.Text, default='')
    marks = db.Column(db.Numeric(6, 2), nullable=False, default=1)
    # 'draft' | 'under_review' | 'approved' | 'published' | 'archived'
    review_status = db.Column(db.String(24), nullable=False, default='draft', index=True)
    is_placeholder = db.Column(db.Boolean, nullable=False, default=False)
    created_by_id = db.Column(db.String(64), db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    reviewed_by_id = db.Column(db.String(64), db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    category = db.relationship('ExamCategory')
    subject = db.relationship('Subject')
    topic = db.relationship('Topic')
    subtopic = db.relationship('Subtopic')


class Assessment(db.Model):
    __tablename__ = 'assessments'

    id = db.Column(db.String(64), primary_key=True, default=_uuid)
    title = db.Column(db.Text, nullable=False)
    slug = db.Column(db.String(160), unique=True, nullable=False, index=True)
    # 'timed' | 'mock'
    assessment_type = db.Column(db.String(24), nullable=False, default='timed', index=True)
    category_id = db.Column(db.Integer, db.ForeignKey('exam_categories.id', ondelete='CASCADE'), nullable=False, index=True)
    academic_session_id = db.Column(db.Integer, db.ForeignKey('academic_sessions.id', ondelete='SET NULL'), nullable=True)
    subject_id = db.Column(db.Integer, db.ForeignKey('subjects.id', ondelete='CASCADE'), nullable=False, index=True)
    instructions = db.Column(db.Text, default='')
    duration_minutes = db.Column(db.Integer, nullable=False, default=60)
    total_questions = db.Column(db.Integer, nullable=False, default=20)
    question_allocation = db.Column(db.JSON, default=dict)
    randomize_questions = db.Column(db.Boolean, nullable=False, default=True)
    randomize_options = db.Column(db.Boolean, nullable=False, default=True)
    passing_score_pct = db.Column(db.Numeric(5, 2), nullable=False, default=50)
    allow_retake = db.Column(db.Boolean, nullable=False, default=True)
    max_attempts = db.Column(db.Integer, nullable=True)
    proctoring_enabled = db.Column(db.Boolean, nullable=False, default=False)
    ai_proctoring_enabled = db.Column(db.Boolean, nullable=False, default=False)
    available_from = db.Column(db.DateTime(timezone=True), nullable=True)
    available_until = db.Column(db.DateTime(timezone=True), nullable=True)
    # 'draft' | 'published' | 'archived'
    status = db.Column(db.String(24), nullable=False, default='draft', index=True)
    catalog_key = db.Column(db.String(128), index=True)
    created_by_id = db.Column(db.String(64), db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    category = db.relationship('ExamCategory')
    subject = db.relationship('Subject')
    academic_session = db.relationship('AcademicSession')
    items = db.relationship('AssessmentQuestion', back_populates='assessment', order_by='AssessmentQuestion.display_order', cascade='all, delete-orphan')


class AssessmentQuestion(db.Model):
    __tablename__ = 'assessment_questions'

    id = db.Column(db.Integer, primary_key=True)
    assessment_id = db.Column(db.String(64), db.ForeignKey('assessments.id', ondelete='CASCADE'), nullable=False, index=True)
    question_id = db.Column(db.String(64), db.ForeignKey('questions.id', ondelete='CASCADE'), nullable=False, index=True)
    display_order = db.Column(db.Integer, nullable=False, default=0)
    marks_override = db.Column(db.Numeric(6, 2), nullable=True)

    assessment = db.relationship('Assessment', back_populates='items')
    question = db.relationship('Question')

    __table_args__ = (
        db.UniqueConstraint('assessment_id', 'question_id', name='uq_assessment_question'),
    )


class AssessmentAttempt(db.Model):
    __tablename__ = 'assessment_attempts'

    id = db.Column(db.String(64), primary_key=True, default=_uuid)
    user_id = db.Column(db.String(64), db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    assessment_id = db.Column(db.String(64), db.ForeignKey('assessments.id', ondelete='SET NULL'), nullable=True, index=True)
    # 'practice' | 'timed' | 'mock'
    mode = db.Column(db.String(24), nullable=False, default='practice', index=True)
    practice_config = db.Column(db.JSON, default=dict)
    category_id = db.Column(db.Integer, db.ForeignKey('exam_categories.id', ondelete='SET NULL'), nullable=True)
    subject_id = db.Column(db.Integer, db.ForeignKey('subjects.id', ondelete='SET NULL'), nullable=True, index=True)
    academic_session_id = db.Column(db.Integer, db.ForeignKey('academic_sessions.id', ondelete='SET NULL'), nullable=True)
    title = db.Column(db.Text, nullable=False)
    attempt_number = db.Column(db.Integer, nullable=False, default=1)
    # 'in_progress' | 'submitted' | 'timed_out' | 'abandoned'
    status = db.Column(db.String(24), nullable=False, default='in_progress', index=True)
    started_at = db.Column(db.DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    deadline = db.Column(db.DateTime(timezone=True), nullable=True)
    submitted_at = db.Column(db.DateTime(timezone=True), nullable=True, index=True)
    time_spent_secs = db.Column(db.Integer, nullable=False, default=0)

    question_order = db.Column(db.JSON, nullable=False, default=list)
    question_snapshot = db.Column(db.JSON, nullable=False, default=list)
    draft_answers = db.Column(db.JSON, nullable=False, default=dict)
    flagged_questions = db.Column(db.JSON, nullable=False, default=list)

    total_questions = db.Column(db.Integer, nullable=False, default=0)
    attempted_count = db.Column(db.Integer, nullable=False, default=0)
    correct_count = db.Column(db.Integer, nullable=False, default=0)
    incorrect_count = db.Column(db.Integer, nullable=False, default=0)
    unanswered_count = db.Column(db.Integer, nullable=False, default=0)
    score_earned = db.Column(db.Numeric(10, 2), nullable=False, default=0)
    total_marks = db.Column(db.Numeric(10, 2), nullable=False, default=0)
    score_pct = db.Column(db.Numeric(5, 2), nullable=False, default=0)
    accuracy_pct = db.Column(db.Numeric(5, 2), nullable=False, default=0)
    passed = db.Column(db.Boolean, nullable=True)

    proctoring_summary = db.Column(db.JSON, default=dict)
    # 'clean' | 'flagged_pending_review' | 'cleared' | 'invalidated'
    review_outcome = db.Column(db.String(32), nullable=False, default='clean')

    user = db.relationship('User')
    assessment = db.relationship('Assessment')
    category = db.relationship('ExamCategory')
    subject = db.relationship('Subject')
    responses = db.relationship('StudentResponse', back_populates='attempt', cascade='all, delete-orphan')


class StudentResponse(db.Model):
    __tablename__ = 'student_responses'

    id = db.Column(db.Integer, primary_key=True)
    attempt_id = db.Column(db.String(64), db.ForeignKey('assessment_attempts.id', ondelete='CASCADE'), nullable=False, index=True)
    user_id = db.Column(db.String(64), db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    question_id = db.Column(db.String(64), db.ForeignKey('questions.id', ondelete='SET NULL'), nullable=True, index=True)
    subject_id = db.Column(db.Integer, db.ForeignKey('subjects.id', ondelete='SET NULL'), nullable=True, index=True)
    topic_id = db.Column(db.Integer, db.ForeignKey('topics.id', ondelete='SET NULL'), nullable=True, index=True)
    difficulty = db.Column(db.String(16), default='medium')
    mode = db.Column(db.String(24), default='practice')
    student_answer = db.Column(db.Text)
    is_attempted = db.Column(db.Boolean, nullable=False, default=False)
    is_correct = db.Column(db.Boolean, nullable=False, default=False)
    marks_awarded = db.Column(db.Numeric(6, 2), nullable=False, default=0)
    marks_possible = db.Column(db.Numeric(6, 2), nullable=False, default=1)
    answered_at = db.Column(db.DateTime(timezone=True), nullable=False, default=datetime.utcnow)

    attempt = db.relationship('AssessmentAttempt', back_populates='responses')
    topic = db.relationship('Topic')
    subject = db.relationship('Subject')


# ---------------------------------------------------------------------------
# IES Keypoints, Dynamic Packages, Entitlements & Platform Configuration
# ---------------------------------------------------------------------------

class KeypointsResource(db.Model):
    __tablename__ = 'keypoints_resources'

    id = db.Column(db.Integer, primary_key=True)
    category_id = db.Column(db.Integer, db.ForeignKey('exam_categories.id', ondelete='CASCADE'), nullable=False, index=True)
    subject_id = db.Column(db.Integer, db.ForeignKey('subjects.id', ondelete='CASCADE'), nullable=False, index=True)
    topic_id = db.Column(db.Integer, db.ForeignKey('topics.id', ondelete='SET NULL'), nullable=True, index=True)
    title = db.Column(db.Text, nullable=False)
    resource_type = db.Column(db.String(32), nullable=False, default='ebook')  # 'ebook' | 'chapter' | 'summary'
    external_url = db.Column(db.Text, default='')
    book_code = db.Column(db.String(128), default='')
    description = db.Column(db.Text, default='')
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=datetime.utcnow)

    category = db.relationship('ExamCategory')
    subject = db.relationship('Subject')
    topic = db.relationship('Topic')


class PackageDefinition(db.Model):
    __tablename__ = 'package_definitions'

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(64), unique=True, nullable=False, index=True)
    name = db.Column(db.Text, nullable=False)
    # 'ies_bundle' | 'itest_direct'
    source = db.Column(db.String(32), nullable=False, default='ies_bundle')
    category_id = db.Column(db.Integer, db.ForeignKey('exam_categories.id', ondelete='SET NULL'), nullable=True)
    price_ngn = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    duration_days = db.Column(db.Integer, nullable=True)
    academic_session_bound = db.Column(db.Boolean, nullable=False, default=True)
    unlock_all_subjects = db.Column(db.Boolean, nullable=False, default=False)
    included_subject_ids = db.Column(db.JSON, nullable=False, default=list)
    includes_keypoints = db.Column(db.Boolean, nullable=False, default=False)
    paystack_plan_code = db.Column(db.Text, nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=False)  # Safe draft default
    description = db.Column(db.Text, default='')
    features = db.Column(db.JSON, nullable=False, default=list)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    category = db.relationship('ExamCategory')


class Entitlement(db.Model):
    __tablename__ = 'entitlements'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.String(64), db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True, index=True)
    email = db.Column(db.Text, nullable=False, index=True)
    package_id = db.Column(db.Integer, db.ForeignKey('package_definitions.id', ondelete='SET NULL'), nullable=True)
    category_id = db.Column(db.Integer, db.ForeignKey('exam_categories.id', ondelete='SET NULL'), nullable=True)
    academic_session_id = db.Column(db.Integer, db.ForeignKey('academic_sessions.id', ondelete='SET NULL'), nullable=True)
    # 'subject' | 'category_all' | 'platform_all'
    scope_type = db.Column(db.String(24), nullable=False, default='subject')
    subject_id = db.Column(db.Integer, db.ForeignKey('subjects.id', ondelete='SET NULL'), nullable=True, index=True)
    includes_keypoints = db.Column(db.Boolean, nullable=False, default=False)
    # 'igs-elibrary' | 'paystack-direct' | 'admin-manual'
    source = db.Column(db.String(32), nullable=False, default='igs-elibrary')
    payment_reference = db.Column(db.Text, index=True)
    event_id = db.Column(db.Text, index=True)
    # 'active' | 'expired' | 'revoked'
    status = db.Column(db.String(24), nullable=False, default='active', index=True)
    starts_at = db.Column(db.DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=True, index=True)
    granted_by_id = db.Column(db.String(64), db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    notes = db.Column(db.Text, default='')
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    revoked_at = db.Column(db.DateTime(timezone=True), nullable=True)

    user = db.relationship('User', foreign_keys=[user_id])
    package = db.relationship('PackageDefinition')
    category = db.relationship('ExamCategory')
    academic_session = db.relationship('AcademicSession')
    subject = db.relationship('Subject')


class PlatformSetting(db.Model):
    __tablename__ = 'platform_settings'

    key = db.Column(db.String(128), primary_key=True)
    value = db.Column(db.JSON, nullable=False)
    category = db.Column(db.String(32), nullable=False, default='commercial', index=True)
    label = db.Column(db.Text, nullable=False)
    description = db.Column(db.Text, default='')
    updated_by_id = db.Column(db.String(64), db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


# ---------------------------------------------------------------------------
# Auth State, Webhooks, AI Assistant, Proctoring, Notifications & Audit
# ---------------------------------------------------------------------------

class OAuthState(db.Model):
    __tablename__ = 'oauth_states'

    state = db.Column(db.String(128), primary_key=True)
    code_verifier = db.Column(db.Text, nullable=False)
    next_url = db.Column(db.Text, nullable=True)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False, index=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=datetime.utcnow)


class WebhookEvent(db.Model):
    __tablename__ = 'webhook_events'

    event_key = db.Column(db.String(160), primary_key=True)
    provider = db.Column(db.String(32), nullable=False)
    payload = db.Column(db.JSON, nullable=False, default=dict)
    result = db.Column(db.JSON, nullable=False, default=dict)
    received_at = db.Column(db.DateTime(timezone=True), nullable=False, default=datetime.utcnow)


class AIConversation(db.Model):
    __tablename__ = 'ai_conversations'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.String(64), db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    subject_id = db.Column(db.Integer, db.ForeignKey('subjects.id', ondelete='SET NULL'), nullable=True)
    topic_id = db.Column(db.Integer, db.ForeignKey('topics.id', ondelete='SET NULL'), nullable=True)
    question_id = db.Column(db.String(64), db.ForeignKey('questions.id', ondelete='SET NULL'), nullable=True)
    prompt = db.Column(db.Text, nullable=False)
    response = db.Column(db.Text, nullable=False)
    provider = db.Column(db.String(32), nullable=False, default='grounded-fallback')
    tokens_used = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=datetime.utcnow, index=True)


class ProctoringEvent(db.Model):
    __tablename__ = 'proctoring_events'

    id = db.Column(db.Integer, primary_key=True)
    attempt_id = db.Column(db.String(64), db.ForeignKey('assessment_attempts.id', ondelete='CASCADE'), nullable=False, index=True)
    user_id = db.Column(db.String(64), db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    event_type = db.Column(db.String(64), nullable=False)
    severity = db.Column(db.String(16), nullable=False, default='warning')
    confidence = db.Column(db.Numeric(5, 3), nullable=True)
    evidence_metadata = db.Column(db.JSON, default=dict)
    occurred_at = db.Column(db.DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    reviewed_by_id = db.Column(db.String(64), db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    review_notes = db.Column(db.Text, default='')
    reviewed_at = db.Column(db.DateTime(timezone=True), nullable=True)


class Notification(db.Model):
    __tablename__ = 'notifications'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.String(64), db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    type = db.Column(db.String(32), nullable=False, default='system')
    title = db.Column(db.Text, nullable=False)
    body = db.Column(db.Text, nullable=False)
    action_url = db.Column(db.Text, nullable=True)
    is_read = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=datetime.utcnow, index=True)


class AuditLog(db.Model):
    __tablename__ = 'audit_logs'

    id = db.Column(db.Integer, primary_key=True)
    actor_id = db.Column(db.String(64), db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    actor_email = db.Column(db.Text, default='')
    action = db.Column(db.String(96), nullable=False, index=True)
    entity_type = db.Column(db.String(64), default='')
    entity_id = db.Column(db.String(64), default='')
    details = db.Column(db.JSON, default=dict)
    ip_address = db.Column(db.String(64), default='')
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=datetime.utcnow, index=True)


# ---------------------------------------------------------------------------
# Legacy Neon PostgreSQL Tables (Preserved & Extended Non-Destructively)
# ---------------------------------------------------------------------------

class ExamScore(db.Model):
    __tablename__ = 'exam_scores'

    id = db.Column(db.BigInteger().with_variant(db.Integer, 'sqlite'), primary_key=True)
    session_id = db.Column(db.Text, nullable=False, unique=True)
    exam_id = db.Column(db.Text, nullable=False, index=True)
    student_id = db.Column(db.Text, nullable=False, index=True)
    organization_id = db.Column(db.Text, index=True)
    class_id = db.Column(db.Text)
    subject_tag_id = db.Column(db.Text, index=True)
    subject_tag_name = db.Column(db.Text)
    exam_title = db.Column(db.Text, nullable=False)
    attempt_number = db.Column(db.Integer, nullable=False, default=1)
    score = db.Column(db.Numeric(10, 2), nullable=False)
    total_marks = db.Column(db.Numeric(10, 2), nullable=False)
    score_percent = db.Column(db.Numeric(5, 2), nullable=False)
    passed = db.Column(db.Boolean, nullable=False)
    time_spent_secs = db.Column(db.Integer)
    total_questions = db.Column(db.Integer)
    correct_count = db.Column(db.Integer)
    incorrect_count = db.Column(db.Integer)
    unanswered_count = db.Column(db.Integer)
    is_graded = db.Column(db.Boolean, default=False)
    results_published = db.Column(db.Boolean, default=False)
    submitted_at = db.Column(db.DateTime(timezone=True), nullable=False, index=True)
    created_at = db.Column(db.DateTime(timezone=True), default=datetime.utcnow)


class NationalRanking(db.Model):
    __tablename__ = 'national_rankings'

    id = db.Column(db.BigInteger().with_variant(db.Integer, 'sqlite'), primary_key=True)
    exam_id = db.Column(db.Text, nullable=False, index=True)
    student_id = db.Column(db.Text, nullable=False, index=True)
    student_name = db.Column(db.Text, nullable=False)
    best_score_pct = db.Column(db.Numeric(5, 2), nullable=False)
    attempt_count = db.Column(db.Integer, nullable=False, default=1)
    national_rank = db.Column(db.Integer)
    subject_rank = db.Column(db.Integer)
    period = db.Column(db.Text, nullable=False)
    period_label = db.Column(db.Text)
    updated_at = db.Column(db.DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow)


class SubscriptionPlan(db.Model):
    __tablename__ = 'subscription_plans'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.Text, nullable=False, unique=True)
    tier = db.Column(db.Text, nullable=False)
    interval = db.Column(db.Text)
    price_ngn = db.Column(db.Numeric(12, 2), nullable=False)
    price_usd = db.Column(db.Numeric(12, 2))
    billing = db.Column(db.Text, nullable=False)
    paystack_plan_code = db.Column(db.Text)
    limits = db.Column(db.JSON, nullable=False)
    features = db.Column(db.JSON, nullable=False)
    is_active = db.Column(db.Boolean, default=True)
    is_draft = db.Column(db.Boolean, default=True)
    duration_days = db.Column(db.Integer)
    category_code = db.Column(db.Text)
    created_at = db.Column(db.DateTime(timezone=True), default=datetime.utcnow)


class Payment(db.Model):
    __tablename__ = 'payments'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Text, nullable=False, index=True)
    organization_id = db.Column(db.Text, index=True)
    plan_id = db.Column(db.Integer, db.ForeignKey('subscription_plans.id'))
    provider = db.Column(db.Text, nullable=False)
    provider_ref = db.Column(db.Text, nullable=False, unique=True)
    amount_ngn = db.Column(db.Numeric(12, 2), nullable=False)
    currency = db.Column(db.Text, default='NGN')
    status = db.Column(db.Text, nullable=False)
    # PostgreSQL column is named 'metadata'; mapped safely via payment_metadata
    payment_metadata = db.Column('metadata', db.JSON)
    academic_session_id = db.Column(db.Integer)
    package_code = db.Column(db.Text)
    reconciled_by_id = db.Column(db.Text)
    reconciled_at = db.Column(db.DateTime(timezone=True))
    paid_at = db.Column(db.DateTime(timezone=True))
    created_at = db.Column(db.DateTime(timezone=True), default=datetime.utcnow)


class PushSubscription(db.Model):
    __tablename__ = 'push_subscriptions'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.String(64), db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    endpoint = db.Column(db.Text, unique=True, nullable=False)
    p256dh = db.Column(db.Text, nullable=False)
    auth = db.Column(db.Text, nullable=False)
    user_agent = db.Column(db.Text, default='')
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)
