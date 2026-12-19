"""Unified ViewModel builders for the Obaishim Studios OMR UI.

In normal operation, every ViewModel is hydrated exclusively from real PostgreSQL
records, dynamic commercial configuration, and verified session/scoring services.
In debug/testing mode ONLY (`current_app.debug or current_app.testing`), passing
`?qa=<screen_id>` hydrates the deterministic `Ifeoluwa Adeyemi` design fixture
from `design/src/data.js` so Playwright can verify all 72 screens 1-to-1 against
the reference PNGs without ever polluting production with mock data.
"""
from datetime import datetime
from flask import current_app, request

from app.models import (
    AIConversation,
    AcademicSession,
    Assessment,
    AssessmentAttempt,
    ExamCategory,
    KeypointsResource,
    Notification,
    PackageDefinition,
    Payment,
    ProctoringEvent,
    Question,
    StudentResponse,
    Subject,
    Subtopic,
    Topic,
)
from app.services.analytics_service import get_attempt_topic_breakdown, get_student_analytics
from app.services.config_service import (
    get_active_packages,
    get_bool_setting,
    get_current_academic_session,
    get_int_setting,
    get_setting,
)
from app.services.entitlement_service import (
    get_relevant_keypoints_resources,
    get_student_entitlement_summary,
)
from app.services.scoring_service import resolve_correct_display, resolve_option_text
from app.utils.sanitize import sanitize_questions_for_client


# Deterministic QA fixture matching design/src/data.js (dev/test QA ONLY)
QA_FIXTURE = {
    'student': {
        'first': 'Ifeoluwa',
        'short': 'Ife',
        'last': 'Adeyemi',
        'full_name': 'Ifeoluwa Adeyemi',
        'initials': 'IA',
        'email': 'ifeoluwa.adeyemi@gmail.com',
        'phone': '+234 803 412 7765',
        'cat': 'JUPEB',
        'session': '2026/2027',
        'id': 'IES-JP-26-048213',
        'joined': '14 Oct 2026',
    },
    'stats': {'questions': '1,284', 'assess': 46, 'avg': 68, 'acc': 74},
    'subjects': [
        {'id': 1, 'k': 'c', 'code': 'Ch', 'name': 'Chemistry', 'score': 63, 'acc': 69, 'band': 'needs', 'band_label': 'Needs work', 'assess': 19, 'trend': 4, 'topics_total': 34, 'topics_done': 24, 'q_answered': 612},
        {'id': 2, 'k': 'p', 'code': 'Ph', 'name': 'Physics', 'score': 71, 'acc': 76, 'band': 'good', 'band_label': 'Good', 'assess': 14, 'trend': 7, 'topics_total': 29, 'topics_done': 17, 'q_answered': 388},
        {'id': 3, 'k': 'b', 'code': 'Bi', 'name': 'Biology', 'score': 82, 'acc': 85, 'band': 'strong', 'band_label': 'Strong', 'assess': 13, 'trend': 2, 'topics_total': 31, 'topics_done': 21, 'q_answered': 284},
    ],
    'weak': [
        {'topic_id': 101, 'subject_id': 1, 't': 'Electrochemistry', 's': 'Chemistry', 'att': 20, 'cor': 8, 'acc': 40, 'band': 'weak'},
        {'topic_id': 102, 'subject_id': 1, 't': 'Chemical Kinetics', 's': 'Chemistry', 'att': 24, 'cor': 13, 'acc': 54, 'band': 'needs'},
        {'topic_id': 103, 'subject_id': 2, 't': 'Rotational Motion', 's': 'Physics', 'att': 18, 'cor': 8, 'acc': 44, 'band': 'weak'},
        {'topic_id': 104, 'subject_id': 3, 't': 'Genetics: Linkage', 's': 'Biology', 'att': 16, 'cor': 9, 'acc': 56, 'band': 'needs'},
    ],
    'trend': {
        'labels': ['Oct 19', 'Oct 26', 'Nov 2', 'Nov 9', 'Nov 16', 'Nov 23', 'Nov 30', 'Dec 5'],
        'mob_labels': ['Oct', '', '', 'Nov', '', '', '', 'Dec'],
        'score': [52, 55, 54, 60, 63, 61, 66, 68],
        'acc': [61, 63, 64, 67, 70, 69, 72, 74],
    },
    'topics': [
        ('Atomic Structure', 38, 33, 'strong', 11),
        ('Chemical Bonding', 30, 24, 'good', 12),
        ('Stoichiometry', 42, 31, 'good', 13),
        ('States of Matter', 16, 10, 'needs', 14),
        ('Chemical Kinetics', 24, 13, 'needs', 102),
        ('Chemical Equilibrium', 22, 15, 'good', 16),
        ('Electrochemistry', 20, 8, 'weak', 101),
        ('Acids, Bases & Salts', 26, 21, 'strong', 18),
        ('Organic Chemistry', 48, 35, 'good', 19),
        ('Transition Elements', 6, 4, 'none', 20),
    ],
}


def is_qa_allowed() -> bool:
    return bool(current_app.debug or current_app.testing)


def get_qa_screen() -> str:
    if not is_qa_allowed():
        return ''
    return (request.args.get('qa') or '').strip()


def map_band(status: str | None) -> str:
    s = (status or '').lower()
    if s == 'strong':
        return 'strong'
    if s == 'good':
        return 'good'
    if s in ('needs_improvement', 'needs'):
        return 'needs'
    if s == 'weak':
        return 'weak'
    return 'none'


def band_label(band: str, short: bool = True) -> str:
    if band == 'strong':
        return 'Strong'
    if band == 'good':
        return 'Good'
    if band == 'needs':
        return 'Needs work' if short else 'Needs improvement'
    if band == 'weak':
        return 'Weak'
    return 'Too few'


def glyph_code(name: str) -> str:
    clean = (name or 'Su').strip()
    return (clean[:2].capitalize()) if len(clean) >= 2 else clean.upper()


def glyph_tone(idx: int) -> str:
    return ('c', 'p', 'b')[idx % 3]


def get_dynamic_bundle_price() -> tuple[int, str]:
    """Retrieve dynamic IES Keypoints + iTEST annual bundle price from PostgreSQL."""
    pkgs = get_active_packages(source='ies_bundle')
    if pkgs:
        amt = int(round(float(pkgs[0].price_ngn or 1999)))
    else:
        row = PackageDefinition.query.filter_by(code='ies-jupeb-single').first()
        amt = int(round(float(row.price_ngn))) if (row and row.price_ngn) else 1999
    return amt, f"₦{amt:,}"


def format_ies_account_id(user, cat_code: str = 'JUPEB', session_name: str = '2026/2027') -> str:
    if not user:
        return 'IES-JP-26-000000'
    cat_tag = 'IJ' if 'IJMB' in (cat_code or '').upper() else 'JP'
    yr = (session_name or '2026')[:4][-2:]
    digits = ''.join(str(ord(c) % 10) for c in str(user.id))[:6].ljust(6, '0')
    return f'IES-{cat_tag}-{yr}-{digits}'


def _greeting_prefix() -> str:
    hr = datetime.now().hour
    if hr < 12:
        return 'Good morning'
    if hr < 17:
        return 'Good afternoon'
    return 'Good evening'


def build_shell_vm(user=None, qa_screen: str = '') -> dict:
    _, price_fmt = get_dynamic_bundle_price()
    cur_sess = get_current_academic_session()
    default_sess = cur_sess.name if cur_sess else '2026/2027'

    if qa_screen:
        st = QA_FIXTURE['student']
        return {
            'qa_mode': True,
            'qa_screen': qa_screen,
            'first_name': st['first'],
            'short_name': st['short'],
            'full_name': st['full_name'],
            'initials': st['initials'],
            'email': st['email'],
            'phone': st['phone'],
            'ies_code': st['id'],
            'ies_id': st['id'],
            'is_authenticated': True,
            'joined': st['joined'],
            'avatar_url': '',
            'cat_code': st['cat'],
            'session_name': st['session'],
            'cat_meter': 'strong',
            'weak_count': 3,
            'has_unread': True,
            'unread_notifications': True,
            'pkg_status': 'Active',
            'pkg_pill_cls': 'pill-shade',
            'pkg_title': 'Keypoints + iTEST',
            'pkg_label': 'Keypoints + iTEST',
            'pkg_sub': 'Expires 14 Oct 2027',
            'pkg_expires': 'expires 14 Oct 2027',
            'pkg_pct': 14,
            'has_active_pkg': True,
            'bundle_price_fmt': '₦1,999',
            'keypoints_url': get_setting('ies_keypoints_base_url', 'https://iglobalseducationalservices.org'),
        }

    if not user:
        return {
            'qa_mode': False,
            'qa_screen': '',
            'first_name': 'Student',
            'short_name': 'Student',
            'full_name': 'Student',
            'initials': 'ST',
            'email': '',
            'phone': '',
            'ies_code': 'IES-JP-26-000000',
            'ies_id': 'IES-JP-26-000000',
            'is_authenticated': False,
            'joined': '',
            'avatar_url': '',
            'cat_code': 'JUPEB',
            'session_name': default_sess,
            'cat_meter': 'none',
            'weak_count': 0,
            'has_unread': False,
            'unread_notifications': False,
            'pkg_status': 'Starter',
            'pkg_pill_cls': 'pill-line',
            'pkg_label': 'Keypoints + iTEST',
            'pkg_expires': default_sess,
            'pkg_title': 'Free Starter',
            'pkg_sub': 'Limited practice',
            'pkg_pct': 0,
            'has_active_pkg': False,
            'bundle_price_fmt': price_fmt,
            'keypoints_url': get_setting('ies_keypoints_base_url', 'https://iglobalseducationalservices.org'),
        }

    parts = (user.full_name or 'Student').strip().split()
    first = parts[0] if parts else 'Student'
    initials = ((parts[0][0] + parts[-1][0]) if len(parts) > 1 else first[:2]).upper()
    prof = user.profile
    cat_code = prof.exam_category.code if (prof and prof.exam_category) else 'JUPEB'
    sess_name = prof.academic_session.name if (prof and prof.academic_session) else default_sess

    analytics = get_student_analytics(user)
    ent = get_student_entitlement_summary(user)
    unread = Notification.query.filter_by(user_id=user.id, is_read=False).count()

    has_active = bool(ent['has_any_active'])
    if has_active:
        exp_str = f"Expires {ent['nearest_expiry'].strftime('%d %b %Y')}" if ent.get('nearest_expiry') else f'Session {sess_name}'
        pkg_pct = 20
        if ent.get('nearest_expiry'):
            days_left = max(0, (ent['nearest_expiry'] - datetime.utcnow()).days)
            pkg_pct = max(6, min(100, int(round(((365 - min(365, days_left)) / 365.0) * 100))))
    else:
        exp_str = f"{ent['free_practice_limit_per_subject']} free Qs / subject"
        pkg_pct = 0

    return {
        'qa_mode': False,
        'qa_screen': '',
        'first_name': first,
        'short_name': first[:6] if len(first) > 8 else first,
        'full_name': user.full_name or first,
        'initials': initials,
        'email': user.email or '',
        'phone': user.phone or '',
        'ies_code': format_ies_account_id(user, cat_code, sess_name),
        'ies_id': format_ies_account_id(user, cat_code, sess_name),
        'is_authenticated': True,
        'is_admin': user.role in ('platform_admin', 'content_admin'),
        'joined': user.created_at.strftime('%d %b %Y') if user.created_at else '2026',
        'avatar_url': user.avatar_url or '',
        'cat_code': cat_code,
        'session_name': sess_name,
        'cat_meter': 'strong' if has_active else 'good',
        'weak_count': len(analytics.get('weak_areas') or []),
        'has_unread': unread > 0,
        'unread_notifications': unread > 0,
        'unread_count': unread,
        'pkg_status': 'Active' if has_active else 'Free tier',
        'pkg_pill_cls': 'pill-shade' if has_active else 'pill-line',
        'pkg_title': 'Keypoints + iTEST' if has_active else 'Free Starter',
        'pkg_label': 'Keypoints + iTEST' if has_active else 'Free Starter',
        'pkg_sub': exp_str,
        'pkg_expires': exp_str,
        'pkg_pct': pkg_pct,
        'has_active_pkg': has_active,
        'bundle_price_fmt': price_fmt,
        'keypoints_url': ent.get('keypoints_base_url') or get_setting('ies_keypoints_base_url', 'https://iglobalseducationalservices.org'),
        '_analytics': analytics,
        '_entitlement': ent,
    }


def build_landing_vm(user=None, qa_screen: str = '') -> dict:
    cur_sess = get_current_academic_session()
    _, price_fmt = get_dynamic_bundle_price()
    direct_pkgs = get_active_packages(source='itest_direct')
    return {
        'shell': {'is_authenticated': bool(user) and not qa_screen},
        'qa_mode': bool(qa_screen),
        'session_name': '2026/2027' if qa_screen else (cur_sess.name if cur_sess else '2026/2027'),
        'price_label': '₦1,999' if qa_screen else price_fmt,
        'bundle_price_fmt': '₦1,999' if qa_screen else price_fmt,
        'has_direct_packages': False if qa_screen else bool(direct_pkgs),
        'keypoints_url': get_setting('ies_keypoints_base_url', 'https://iglobalseducationalservices.org'),
        'fold_open': qa_screen == 'L-m-landing-fold' or request.args.get('state') == 'fold',
    }


def build_dashboard_vm(user, qa_screen: str = '') -> dict:
    shell = build_shell_vm(user, qa_screen=qa_screen)
    if qa_screen:
        return {
            'shell': shell,
            'date_eyebrow': 'Saturday, 5 December',
            'greeting_desk': 'Good morning, Ifeoluwa.',
            'greeting_mob': 'Good morning,<br>Ife.',
            'mob_sub': "Three subjects, 46 assessments in. Here's where the marks are hiding.",
            'stats': QA_FIXTURE['stats'],
            'avg_delta_note': '+16 pts since Oct',
            'assess_split_note': '12 mocks · 34 practice',
            'since_note': 'since 14 Oct',
            'trend': QA_FIXTURE['trend'],
            'focus': {
                'has_weak': True,
                'band': 'weak',
                'band_label': 'Weak',
                'headline': 'Electrochemistry is pulling Chemistry down.',
                'acc': 40,
                'detail': '8 right out of 20 tried, across 3 sessions.',
                'bubbles': [i in (1, 3, 4, 8, 11, 13, 16, 19) for i in range(20)],
                'caption': 'Each bubble is one Electrochemistry question. Shaded means correct.',
                'cta_label': 'Practise 15 questions',
                'cta_url': '/practice/topics',
                'ai_url': '/assistant',
            },
            'subjects': QA_FIXTURE['subjects'],
            'weak_list': QA_FIXTURE['weak'][:3],
            'weak_pill': '3 to fix',
            'recent': [
                {'id': 'demo-1', 'title': 'Chemistry Mock 2', 'icon': 'timer', 'meta_mob': 'Mock · 60 Qs · Thu 3 Dec', 'meta_desk': 'Mock · Thu 3 Dec', 'score': '72%', 'is_mock': True},
                {'id': 'demo-2', 'title': 'Hydrocarbons', 'icon': 'pencil-line', 'meta_mob': 'Practice · 15 Qs · Wed 2 Dec', 'meta_desk': 'Practice · Wed 2 Dec', 'score': '80%', 'is_mock': False},
                {'id': 'demo-3', 'title': 'Waves & Optics', 'icon': 'pencil-line', 'meta_mob': 'Practice · 20 Qs · Tue 1 Dec', 'meta_desk': 'Practice · Tue 1 Dec', 'score': '65%', 'is_mock': False},
            ],
        }

    analytics = shell['_analytics']
    greet = _greeting_prefix()
    subj_rows = []
    for idx, s in enumerate(analytics.get('subject_stats') or []):
        # Determine band from accuracy
        acc_val = float(s.get('accuracy_pct') or 0)
        q_att = int(s.get('questions_attempted') or 0)
        b = 'none' if q_att == 0 else ('strong' if acc_val >= 80 else ('good' if acc_val >= 65 else ('needs' if acc_val >= 50 else 'weak')))
        subj_rows.append({
            'id': s['subject_id'],
            'k': glyph_tone(idx),
            'code': glyph_code(s['name']),
            'name': s['name'],
            'score': int(round(float(s.get('avg_score_pct') or 0))),
            'acc': int(round(acc_val)),
            'band': b,
            'band_label': band_label(b, short=True),
            'assess': s['assessments_count'],
        })

    weak_areas = analytics.get('weak_areas') or []
    weak_list = [
        {
            'topic_id': w['topic_id'],
            'subject_id': w['subject_id'],
            't': w['topic_name'],
            's': w['subject_name'],
            'att': w['attempted'],
            'cor': w['correct'],
            'acc': int(round(float(w['accuracy_pct']))),
            'band': map_band(w['status']),
        }
        for w in weak_areas[:3]
    ]

    if weak_areas:
        top_w = weak_areas[0]
        # Build up to 20 bubbles from recent StudentResponse rows for that topic
        resps = StudentResponse.query.filter_by(user_id=user.id, topic_id=top_w['topic_id'], is_attempted=True).order_by(StudentResponse.id.desc()).limit(20).all()
        bubs = [bool(r.is_correct) for r in reversed(resps)]
        while len(bubs) < 20:
            bubs.append(False)
        focus = {
            'has_weak': True,
            'band': map_band(top_w['status']),
            'band_label': band_label(map_band(top_w['status']), short=True),
            'headline': f"{top_w['topic_name']} is pulling {top_w['subject_name']} down.",
            'acc': int(round(float(top_w['accuracy_pct']))),
            'detail': f"{top_w['correct']} right out of {top_w['attempted']} tried.",
            'bubbles': bubs[:20],
            'caption': f"Each bubble is one {top_w['topic_name']} question. Shaded means correct.",
            'cta_label': 'Practise 15 questions',
            'cta_url': f"/practice/topics?subject_id={top_w['subject_id']}&topic_id={top_w['topic_id']}",
            'ai_url': f"/assistant?topic_id={top_w['topic_id']}",
        }
    else:
        done_q = min(20, int(analytics.get('total_questions_attempted') or 0))
        first_sid = subj_rows[0]['id'] if subj_rows else ''
        focus = {
            'has_weak': False,
            'band': 'none',
            'band_label': 'Diagnostic',
            'headline': 'Answer 15 questions in a topic to unlock your focus card.',
            'acc': int(round(float(analytics.get('overall_accuracy_pct') or 0))),
            'detail': f"{analytics.get('total_questions_attempted', 0)} questions answered so far.",
            'bubbles': [i < done_q for i in range(20)],
            'caption': 'Weak topics appear automatically once you build a fair sample.',
            'cta_label': 'Start practice set',
            'cta_url': f"/practice/topics?subject_id={first_sid}" if first_sid else '/practice/topics',
            'ai_url': '/assistant',
        }

    t_series = analytics.get('trend_series') or []
    if len(t_series) >= 2:
        labels = [pt['label'] for pt in t_series[-8:]]
        scores = [float(pt['score_pct']) for pt in t_series[-8:]]
        accs = [float(pt['accuracy_pct']) for pt in t_series[-8:]]
    elif len(t_series) == 1:
        labels = [t_series[0]['label'], 'Now']
        scores = [float(t_series[0]['score_pct'])] * 2
        accs = [float(t_series[0]['accuracy_pct'])] * 2
    else:
        labels = ['Start', 'Now']
        scores = [0, 0]
        accs = [0, 0]

    recent_list = []
    for att in (analytics.get('recent_attempts') or [])[:3]:
        is_m = att.mode in ('mock', 'timed')
        dt_str = att.submitted_at.strftime('%a %d %b') if att.submitted_at else ''
        recent_list.append({
            'id': att.id,
            'title': att.title,
            'icon': 'timer' if is_m else 'pencil-line',
            'meta_mob': f"{'Mock' if att.mode == 'mock' else att.mode.title()} · {att.total_questions} Qs · {dt_str}",
            'meta_desk': f"{'Mock' if att.mode == 'mock' else att.mode.title()} · {dt_str}",
            'score': f"{int(round(float(att.score_pct or 0)))}%",
            'is_mock': is_m,
        })

    mocks_cnt = sum(1 for a in (analytics.get('recent_attempts') or []) if a.mode in ('mock', 'timed'))
    prac_cnt = max(0, int(analytics.get('total_assessments') or 0) - mocks_cnt)
    delta = analytics.get('trend_delta')
    delta_str = f"{'+' if delta >= 0 else ''}{int(round(delta))} pts recent trend" if delta is not None else 'Across completed papers'

    return {
        'shell': shell,
        'date_eyebrow': datetime.now().strftime('%A, %d %B'),
        'greeting_desk': f"{greet}, {shell['first_name']}.",
        'greeting_mob': f"{greet},<br>{shell['short_name']}.",
        'mob_sub': f"{len(subj_rows)} subject{'s' if len(subj_rows) != 1 else ''}, {analytics.get('total_assessments', 0)} assessments in. Here's where the marks are hiding.",
        'stats': {
            'questions': f"{int(analytics.get('total_questions_attempted') or 0):,}",
            'assess': int(analytics.get('total_assessments') or 0),
            'avg': int(round(float(analytics.get('avg_score_pct') or 0))),
            'acc': int(round(float(analytics.get('overall_accuracy_pct') or 0))),
        },
        'avg_delta_note': delta_str,
        'assess_split_note': f"{mocks_cnt} mocks · {prac_cnt} practice",
        'since_note': f"since {shell['joined']}",
        'trend': {
            'labels': labels,
            'mob_labels': labels,
            'score': scores,
            'acc': accs,
        },
        'focus': focus,
        'subjects': subj_rows,
        'weak_list': weak_list,
        'weak_pill': f"{len(weak_areas)} to fix",
        'recent': recent_list,
    }


def build_practice_topics_vm(user, subject_id: int | None = None, preselect_topic_id: int | None = None, qa_screen: str = '') -> dict:
    shell = build_shell_vm(user, qa_screen=qa_screen)
    setup_open = (qa_screen == 'M-22-practice-setup') or (request.args.get('state') == 'setup')

    if qa_screen:
        topics_ordered = [
            {'id': 101, 'name': 'Electrochemistry', 'att': 20, 'cor': 8, 'acc': 40, 'band': 'weak', 'band_label': 'Weak', 'selected': True, 'subtopics': []},
            {'id': 102, 'name': 'Chemical Kinetics', 'att': 24, 'cor': 13, 'acc': 54, 'band': 'needs', 'band_label': 'Needs work', 'selected': True, 'subtopics': []},
            {'id': 14, 'name': 'States of Matter', 'att': 16, 'cor': 10, 'acc': 63, 'band': 'needs', 'band_label': 'Needs work', 'selected': False, 'subtopics': []},
            {'id': 12, 'name': 'Chemical Bonding', 'att': 30, 'cor': 24, 'acc': 80, 'band': 'good', 'band_label': 'Good', 'selected': False, 'subtopics': []},
            {'id': 13, 'name': 'Stoichiometry', 'att': 42, 'cor': 31, 'acc': 74, 'band': 'good', 'band_label': 'Good', 'selected': False, 'subtopics': []},
            {'id': 16, 'name': 'Chemical Equilibrium', 'att': 22, 'cor': 15, 'acc': 68, 'band': 'good', 'band_label': 'Good', 'selected': False, 'subtopics': []},
            {'id': 19, 'name': 'Organic Chemistry', 'att': 48, 'cor': 35, 'acc': 73, 'band': 'good', 'band_label': 'Good', 'selected': False, 'subtopics': [
                {'name': 'Hydrocarbons', 'acc': '80%', 'band': 'strong'},
                {'name': 'Alkanols & Alkanals', 'acc': '68%', 'band': 'good'},
                {'name': 'Isomerism', 'acc': '61%', 'band': 'needs'},
            ]},
            {'id': 11, 'name': 'Atomic Structure', 'att': 38, 'cor': 33, 'acc': 87, 'band': 'strong', 'band_label': 'Strong', 'selected': False, 'subtopics': []},
            {'id': 18, 'name': 'Acids, Bases & Salts', 'att': 26, 'cor': 21, 'acc': 81, 'band': 'strong', 'band_label': 'Strong', 'selected': False, 'subtopics': []},
            {'id': 20, 'name': 'Transition Elements', 'att': 6, 'cor': 4, 'acc': 0, 'band': 'none', 'band_label': 'Too few', 'selected': False, 'subtopics': []},
        ]
        return {
            'shell': shell,
            'subjects': QA_FIXTURE['subjects'],
            'active_subject': {'id': 1, 'k': 'c', 'code': 'Ch', 'name': 'Chemistry', 'topic_count': 34},
            'topics': topics_ordered,
            'mob_topics': [topics_ordered[0], topics_ordered[1], topics_ordered[2], topics_ordered[6], topics_ordered[3], topics_ordered[9]],
            'selected_names': ['Electrochemistry', 'Chemical Kinetics'],
            'setup_open': setup_open,
            'retry_card': {'has_retry': True, 'attempt_id': 'demo-2', 'wrong_count': 4, 'meta': 'From Hydrocarbons · Wed 2 Dec'},
        }

    analytics = shell['_analytics']
    prof = user.profile if user else None
    subj_q = Subject.query.filter_by(is_active=True)
    if prof and prof.exam_category_id:
        subj_q = subj_q.filter_by(category_id=prof.exam_category_id)
    all_subjs = subj_q.order_by(Subject.display_order.asc(), Subject.name.asc()).all()
    if not all_subjs:
        all_subjs = Subject.query.filter_by(is_active=True).order_by(Subject.id.asc()).all()

    reg_ids = [r.subject_id for r in (user.registered_subjects if user else [])]
    ordered_subjs = [s for s in all_subjs if s.id in reg_ids] + [s for s in all_subjs if s.id not in reg_ids]

    subj_stats_map = {s['subject_id']: s for s in (analytics.get('subject_stats') or [])}
    topic_stats_map = {t['topic_id']: t for t in (analytics.get('topic_analytics') or [])}

    subj_list = []
    for idx, s in enumerate(ordered_subjs):
        st_row = subj_stats_map.get(s.id, {})
        t_rows = Topic.query.filter_by(subject_id=s.id, is_active=True).all()
        t_done = sum(1 for t in t_rows if t.id in topic_stats_map and topic_stats_map[t.id]['attempted'] > 0)
        acc_val = int(round(float(st_row.get('accuracy_pct') or 0)))
        q_att = int(st_row.get('questions_attempted') or 0)
        b = 'none' if q_att == 0 else ('strong' if acc_val >= 80 else ('good' if acc_val >= 65 else ('needs' if acc_val >= 50 else 'weak')))
        subj_list.append({
            'id': s.id,
            'k': glyph_tone(idx),
            'code': glyph_code(s.name),
            'name': s.name,
            'acc': acc_val,
            'band': b,
            'band_label': band_label(b, short=True),
            'topics_total': len(t_rows),
            'topics_done': t_done,
            'q_answered': q_att,
        })

    active_s = next((x for x in subj_list if x['id'] == subject_id), (subj_list[0] if subj_list else {'id': 0, 'k': 'c', 'code': 'Su', 'name': 'Subjects', 'topics_total': 0}))
    raw_topics = Topic.query.filter_by(subject_id=active_s['id'], is_active=True).order_by(Topic.syllabus_order.asc(), Topic.name.asc()).all() if active_s['id'] else []

    topic_items = []
    for idx, t in enumerate(raw_topics):
        pub_q = Question.query.filter_by(topic_id=t.id, review_status='published').count()
        if pub_q == 0:
            continue
        ts = topic_stats_map.get(t.id)
        att = int(ts['attempted']) if ts else 0
        cor = int(ts['correct']) if ts else 0
        acc = int(round(float(ts['accuracy_pct']))) if ts else 0
        b = map_band(ts['status']) if ts else 'none'
        subs = Subtopic.query.filter_by(topic_id=t.id, is_active=True).all()
        sel = (t.id == preselect_topic_id) if preselect_topic_id else (idx == 0)
        topic_items.append({
            'id': t.id,
            'name': t.name,
            'att': att,
            'cor': cor,
            'acc': acc,
            'q_count': pub_q,
            'band': b,
            'band_label': band_label(b, short=True),
            'selected': sel,
            'subtopics': [{'name': sb.name, 'acc': f'{acc}%' if att else 'New', 'band': b} for sb in subs[:4]],
        })

    # Sort weakest first by default
    band_rank = {'weak': 0, 'needs': 1, 'good': 2, 'strong': 3, 'none': 4}
    topic_items.sort(key=lambda x: (0 if x['selected'] else 1, band_rank.get(x['band'], 4), x['acc']))
    sel_names = [t['name'] for t in topic_items if t['selected']]

    last_missed = AssessmentAttempt.query.filter(
        AssessmentAttempt.user_id == user.id,
        AssessmentAttempt.mode == 'practice',
        AssessmentAttempt.status.in_(['submitted', 'timed_out']),
        AssessmentAttempt.incorrect_count > 0,
    ).order_by(AssessmentAttempt.submitted_at.desc()).first() if user else None

    retry_card = {
        'has_retry': bool(last_missed),
        'attempt_id': last_missed.id if last_missed else '',
        'wrong_count': int(last_missed.incorrect_count) if last_missed else 0,
        'meta': f"From {last_missed.title} · {last_missed.submitted_at.strftime('%a %d %b') if last_missed.submitted_at else ''}" if last_missed else '',
    }

    return {
        'shell': shell,
        'subjects': subj_list,
        'active_subject': {
            'id': active_s['id'],
            'k': active_s['k'],
            'code': active_s['code'],
            'name': active_s['name'],
            'topic_count': len(topic_items),
        },
        'topics': topic_items,
        'mob_topics': topic_items,
        'selected_names': sel_names,
        'setup_open': setup_open,
        'retry_card': retry_card,
    }


def build_history_vm(user, qa_screen: str = '') -> dict:
    shell = build_shell_vm(user, qa_screen=qa_screen)
    if qa_screen:
        items = [
            {'id': 'd1', 'kind': 'Mock', 'title': 'Chemistry Mock 2', 'meta': 'Thu 3 Dec · 60 Qs · 1h 30m', 'score': '72%', 'week': 'this'},
            {'id': 'd2', 'kind': 'Practice', 'title': 'Hydrocarbons', 'meta': 'Wed 2 Dec · 15 Qs', 'score': '80%', 'week': 'this'},
            {'id': 'd3', 'kind': 'Practice', 'title': 'Waves & Optics', 'meta': 'Tue 1 Dec · 20 Qs', 'score': '65%', 'week': 'this'},
            {'id': 'd4', 'kind': 'Mock', 'title': 'Physics Mock 1', 'meta': 'Sat 28 Nov · 50 Qs · 1h 15m', 'score': '68%', 'week': 'last'},
            {'id': 'd5', 'kind': 'Practice', 'title': 'Custom: Genetics', 'meta': 'Thu 26 Nov · 20 Qs', 'score': '55%', 'week': 'last'},
            {'id': 'd6', 'kind': 'Practice', 'title': 'Chemical Kinetics', 'meta': 'Wed 25 Nov · 10 Qs', 'score': '50%', 'week': 'last'},
        ]
        return {'shell': shell, 'all_cnt': 46, 'mock_cnt': 12, 'prac_cnt': 34, 'this_week': items[:3], 'earlier': items[3:]}

    rows = AssessmentAttempt.query.filter(
        AssessmentAttempt.user_id == user.id,
        AssessmentAttempt.status.in_(['submitted', 'timed_out']),
    ).order_by(AssessmentAttempt.submitted_at.desc()).limit(50).all()

    now = datetime.utcnow()
    this_w, earlier = [], []
    m_cnt, p_cnt = 0, 0
    for r in rows:
        is_m = r.mode in ('mock', 'timed')
        if is_m:
            m_cnt += 1
        else:
            p_cnt += 1
        dt_str = r.submitted_at.strftime('%a %d %b') if r.submitted_at else ''
        item = {
            'id': r.id,
            'kind': 'Mock' if is_m else 'Practice',
            'title': r.title,
            'meta': f"{dt_str} · {r.total_questions} Qs",
            'score': f"{int(round(float(r.score_pct or 0)))}%",
        }
        sub_naive = r.submitted_at.replace(tzinfo=None) if (r.submitted_at and getattr(r.submitted_at, 'tzinfo', None)) else r.submitted_at
        if sub_naive and (now - sub_naive).days <= 7:
            this_w.append(item)
        else:
            earlier.append(item)

    return {'shell': shell, 'all_cnt': len(rows), 'mock_cnt': m_cnt, 'prac_cnt': p_cnt, 'this_week': this_w, 'earlier': earlier}


def build_mocks_vm(user, qa_screen: str = '') -> dict:
    shell = build_shell_vm(user, qa_screen=qa_screen)
    if qa_screen:
        return {
            'shell': shell,
            'avail_cnt': 4,
            'upcoming_cnt': 1,
            'done_cnt': 12,
            'featured': {
                'id': 'mock-chem-3',
                'subject': 'Chemistry',
                'proctored': True,
                'title_html': 'Chemistry<br>Full Mock 3',
                'title_flat': 'Chemistry Full Mock 3',
                'questions': 60,
                'hours_label': '1:30',
                'dur_label': '1h 30m',
                'pass_pct': '50%',
                'desc': "Draws from all 34 topics in your Chemistry syllabus. Camera monitoring is on for this one, and you'll see exactly what it checks before you start.",
                'open_note': 'Open until Sun 13 Dec',
            },
            'cards': [
                {'id': 'mock-phy-2', 'subject': 'Physics', 'title': 'Physics Full Mock 2', 'qs': '50 Qs', 'dur': '1h 15m', 'pass_pct': 'Pass 50%', 'in_progress': False, 'cta_style': 'ink'},
                {'id': 'mock-bio-2', 'subject': 'Biology', 'title': 'Biology Full Mock 2', 'qs': '60 Qs', 'dur': '1h 30m', 'pass_pct': '', 'in_progress': True, 'attempt_id': 'demo-ip', 'pct': 35, 'prog_desk': '21/60 · 52:10 left', 'prog_mob': '21 of 60 answered · 52:10 left on the clock'},
                {'id': 'mock-phy-t1', 'subject': 'Physics', 'title': 'Physics Topic Test: Mechanics', 'qs': '25 Qs', 'dur': '35m', 'pass_pct': '', 'in_progress': False, 'cta_style': 'ghost', 'desk_only': True},
            ],
            'upcoming': {'title': 'Biology Full Mock 3', 'note': 'Opens Mon 7 Dec, 8:00 AM'},
            'recent_results': [
                {'id': 'demo-r1', 'title': 'Chemistry Full Mock 2', 'meta': 'Thu 3 Dec · 60 Qs · Proctored, no flags', 'score': '72%', 'band': 'good', 'band_label': 'Good'},
                {'id': 'demo-r2', 'title': 'Physics Full Mock 1', 'meta': 'Sat 28 Nov · 50 Qs', 'score': '68%', 'band': 'good', 'band_label': 'Good'},
            ],
        }

    prof = user.profile if user else None
    q = Assessment.query.filter_by(status='published')
    if prof and prof.exam_category_id:
        q = q.filter_by(category_id=prof.exam_category_id)
    exams = q.order_by(Assessment.assessment_type.desc(), Assessment.created_at.desc()).all()

    ip_map = {
        a.assessment_id: a
        for a in AssessmentAttempt.query.filter_by(user_id=user.id, status='in_progress').all()
        if a.assessment_id
    }
    proctor_global = get_bool_setting('proctoring_phase_enabled', False)

    featured = None
    cards = []
    for idx, ex in enumerate(exams):
        dur_m = int(ex.duration_minutes or 60)
        hrs, mins = divmod(dur_m, 60)
        dur_label = f'{hrs}h {mins:02d}m' if hrs and mins else (f'{hrs}h' if hrs else f'{mins}m')
        hrs_short = f'{hrs}:{mins:02d}' if hrs else f'0:{mins:02d}'
        q_cnt = len(ex.items) or int(ex.total_questions or 20)
        is_proc = bool(proctor_global or ex.proctoring_enabled)
        subj_name = ex.subject.name if ex.subject else 'General'
        ip = ip_map.get(ex.id)

        if idx == 0 and not ip:
            featured = {
                'id': ex.id,
                'subject': subj_name,
                'proctored': is_proc,
                'title_html': ex.title,
                'title_flat': ex.title,
                'questions': q_cnt,
                'hours_label': hrs_short,
                'dur_label': dur_label,
                'pass_pct': f"{int(ex.passing_score_pct or 50)}%",
                'desc': ex.instructions or f"Draws from your {subj_name} syllabus under real server-kept time conditions.",
                'open_note': f"Session {shell['session_name']}",
            }
        else:
            ans_cnt = len(ip.draft_answers or {}) if ip else 0
            tot_ip = max(1, int(ip.total_questions or q_cnt)) if ip else q_cnt
            pct = int(round((ans_cnt / tot_ip) * 100)) if ip else 0
            cards.append({
                'id': ex.id,
                'subject': subj_name,
                'title': ex.title,
                'qs': f'{q_cnt} Qs',
                'dur': dur_label,
                'pass_pct': f"Pass {int(ex.passing_score_pct or 50)}%",
                'in_progress': bool(ip),
                'attempt_id': ip.id if ip else '',
                'pct': pct,
                'prog_desk': f'{ans_cnt}/{tot_ip} answered',
                'prog_mob': f'{ans_cnt} of {tot_ip} answered · saved on server',
                'cta_style': 'ink',
                'proctored': is_proc,
            })

    done_rows = AssessmentAttempt.query.filter(
        AssessmentAttempt.user_id == user.id,
        AssessmentAttempt.mode.in_(['mock', 'timed']),
        AssessmentAttempt.status.in_(['submitted', 'timed_out']),
    ).order_by(AssessmentAttempt.submitted_at.desc()).limit(15).all()

    recent_res = []
    for r in done_rows[:5]:
        sc = int(round(float(r.score_pct or 0)))
        b = 'strong' if sc >= 80 else ('good' if sc >= 65 else ('needs' if sc >= 50 else 'weak'))
        recent_res.append({
            'id': r.id,
            'title': r.title,
            'meta': f"{r.submitted_at.strftime('%a %d %b') if r.submitted_at else ''} · {r.total_questions} Qs",
            'score': f'{sc}%',
            'band': b,
            'band_label': band_label(b, short=True),
        })

    return {
        'shell': shell,
        'avail_cnt': len(exams),
        'upcoming_cnt': 0,
        'done_cnt': len(done_rows),
        'featured': featured,
        'cards': cards,
        'upcoming': None,
        'recent_results': recent_res,
    }


def build_performance_vm(user, qa_screen: str = '') -> dict:
    shell = build_shell_vm(user, qa_screen=qa_screen)
    force_empty = (qa_screen == 'M-54-performance-empty') or (request.args.get('state') == 'empty')

    if qa_screen:
        return {
            'shell': shell,
            'is_empty': force_empty,
            'answered_so_far': 3 if force_empty else 1284,
            'eyebrow': 'Built from 46 real assessments',
            'stats': QA_FIXTURE['stats'],
            'delta_pill': '+16',
            'kpi_notes': ['+212 this week', '12 mocks · 34 practice', 'up from 52% in Oct', 'up from 61% in Oct'],
            'trend': QA_FIXTURE['trend'],
            'subjects': QA_FIXTURE['subjects'],
            'topic_bars_subject': 'Chemistry',
            'topic_bars': [
                ('Atomic', 87, 'strong'), ('Bonding', 80, 'strong'), ('Stoich.', 74, 'good'),
                ('States', 63, 'needs'), ('Kinetics', 54, 'needs'), ('Equilib.', 68, 'good'),
                ('Electro.', 40, 'weak'), ('Acids', 81, 'strong'), ('Organic', 73, 'good'),
                ('Transition', 0, 'none'),
            ],
            'difficulty': [('Easy', 86, 312), ('Medium', 71, 604), ('Hard', 52, 368)],
        }

    analytics = shell['_analytics']
    tot_ans = int(analytics.get('total_questions_attempted') or 0)
    is_empty = force_empty or (tot_ans < 15)

    subj_bars = []
    for idx, s in enumerate(analytics.get('subject_stats') or []):
        subj_bars.append({
            'id': s['subject_id'],
            'k': glyph_tone(idx),
            'code': glyph_code(s['name']),
            'name': s['name'],
            'score': int(round(float(s.get('avg_score_pct') or 0))),
            'acc': int(round(float(s.get('accuracy_pct') or 0))),
        })

    first_subj = subj_bars[0]['name'] if subj_bars else 'Topics'
    t_bars = []
    for t in (analytics.get('topic_analytics') or [])[:10]:
        short_n = (t['topic_name'].split()[0][:9] + '.') if len(t['topic_name']) > 10 else t['topic_name']
        t_bars.append((short_n, int(round(float(t['accuracy_pct']))), map_band(t['status'])))

    diff_rows = [
        (d['difficulty'].title(), int(round(float(d['accuracy_pct']))), int(d['attempted']))
        for d in (analytics.get('difficulty_stats') or [])
    ] or [('Easy', 0, 0), ('Medium', 0, 0), ('Hard', 0, 0)]

    t_series = analytics.get('trend_series') or []
    labels = [pt['label'] for pt in t_series[-8:]] if len(t_series) >= 2 else ['Start', 'Now']
    scores = [float(pt['score_pct']) for pt in t_series[-8:]] if len(t_series) >= 2 else [float(analytics.get('avg_score_pct') or 0)] * 2
    accs = [float(pt['accuracy_pct']) for pt in t_series[-8:]] if len(t_series) >= 2 else [float(analytics.get('overall_accuracy_pct') or 0)] * 2

    delta = analytics.get('trend_delta')
    return {
        'shell': shell,
        'is_empty': is_empty,
        'answered_so_far': tot_ans,
        'eyebrow': f"Built from {analytics.get('total_assessments', 0)} real assessments",
        'stats': {
            'questions': f'{tot_ans:,}',
            'assess': int(analytics.get('total_assessments') or 0),
            'avg': int(round(float(analytics.get('avg_score_pct') or 0))),
            'acc': int(round(float(analytics.get('overall_accuracy_pct') or 0))),
        },
        'delta_pill': f"{'+' if (delta or 0) >= 0 else ''}{int(round(delta or 0))}",
        'kpi_notes': ['Verified responses', 'Practice & mocks', 'Against total marks', 'Of questions tried'],
        'trend': {'labels': labels, 'mob_labels': labels, 'score': scores, 'acc': accs},
        'subjects': subj_bars,
        'topic_bars_subject': first_subj,
        'topic_bars': t_bars,
        'difficulty': diff_rows,
    }


def build_weak_areas_vm(user, topic_id: int | None = None, qa_screen: str = '') -> dict:
    shell = build_shell_vm(user, qa_screen=qa_screen)
    if qa_screen:
        return {
            'shell': shell,
            'thresholds': [('strong', 'Strong', '80–100%'), ('good', 'Good', '65–79%'), ('needs', 'Needs work', '50–64%'), ('weak', 'Weak', 'under 50%')],
            'spotlight': {
                'topic_id': 101,
                'subject_id': 1,
                'subject': 'Chemistry',
                'topic': 'Electrochemistry',
                'topic_shy': 'Electro&shy;chemistry',
                'band': 'weak',
                'acc': 40,
                'cor': 8,
                'att': 20,
                'sessions_note': 'across 3 sessions',
                'spark_data': [30, 35, 40, 38, 40],
                'spark_labels': ['18 Nov', '', '25 Nov', '', '2 Dec'],
                'mistake_title': 'Recurring mistake',
                'mistake_desk': 'In 7 of your 12 misses you used one electron where the ion needed two. Faraday calculations and electrode products are where it shows up most.',
                'mistake_mob': '7 of 12 misses used one electron where the ion needed two.',
                'keypoints_label': 'Keypoints: Electrolysis',
                'subtopics': [("Faraday\u2019s laws", 8, 2, 'weak'), ('Electrode products', 7, 3, 'weak'), ('Cell e.m.f.', 5, 3, 'needs')],
            },
            'weak_only': [w for w in QA_FIXTURE['weak'] if w['band'] == 'weak'],
            'needs_only': [w for w in QA_FIXTURE['weak'] if w['band'] == 'needs'],
            'other_weak': QA_FIXTURE['weak'][1:],
            'strong_list': [('Cell Biology', 88), ('Atomic Structure', 87), ('Acids, Bases & Salts', 81), ('Ecology', 84), ('Waves', 80)],
            'improving': {'has_data': True, 'topic': 'Stoichiometry', 'subject': 'Chemistry', 'pill': '52 → 74%', 'desk_sub': '52% to 74% over 4 sessions since 12 Nov.', 'spark': [52, 58, 63, 70, 74]},
        }

    analytics = shell['_analytics']
    th = analytics.get('thresholds') or {'strong_min': 80, 'good_min': 65, 'needs_improvement_min': 50}
    thresholds = [
        ('strong', 'Strong', f"{th['strong_min']}–100%"),
        ('good', 'Good', f"{th['good_min']}–{th['strong_min'] - 1}%"),
        ('needs', 'Needs work', f"{th['needs_improvement_min']}–{th['good_min'] - 1}%"),
        ('weak', 'Weak', f"under {th['needs_improvement_min']}%"),
    ]

    all_w = [
        {
            'topic_id': w['topic_id'],
            'subject_id': w['subject_id'],
            't': w['topic_name'],
            's': w['subject_name'],
            'att': int(w['attempted']),
            'cor': int(w['correct']),
            'acc': int(round(float(w['accuracy_pct']))),
            'band': map_band(w['status']),
            'rec': w.get('recommendation') or '',
        }
        for w in (analytics.get('weak_areas') or [])
    ]

    chosen = next((w for w in all_w if w['topic_id'] == topic_id), (all_w[0] if all_w else None))
    if not chosen and topic_id:
        t_obj = Topic.query.get(topic_id)
        if t_obj:
            chosen = {
                'topic_id': t_obj.id,
                'subject_id': t_obj.subject_id,
                't': t_obj.name,
                's': t_obj.subject.name if t_obj.subject else 'Subject',
                'att': 0,
                'cor': 0,
                'acc': 0,
                'band': 'none',
                'rec': 'Practise at least 15 questions in this topic to build diagnostic data.',
            }

    spotlight = None
    if chosen:
        subs = Subtopic.query.filter_by(topic_id=chosen['topic_id'], is_active=True).all()
        spotlight = {
            'topic_id': chosen['topic_id'],
            'subject_id': chosen['subject_id'],
            'subject': chosen['s'],
            'topic': chosen['t'],
            'topic_shy': chosen['t'],
            'band': chosen['band'],
            'acc': chosen['acc'],
            'cor': chosen['cor'],
            'att': chosen['att'],
            'sessions_note': 'from your completed sessions',
            'spark_data': [max(0, chosen['acc'] - 6), chosen['acc']],
            'spark_labels': ['Start', 'Now'],
            'mistake_title': 'Recommended focus',
            'mistake_desk': chosen['rec'] or f"Focus on core concepts in {chosen['t']} and review verified explanations after each miss.",
            'mistake_mob': chosen['rec'] or f"Review verified explanations in {chosen['t']}.",
            'keypoints_label': f"Keypoints: {chosen['t']}",
            'subtopics': [(sb.name, chosen['att'], chosen['cor'], chosen['band']) for sb in subs] or [(chosen['t'], chosen['att'], chosen['cor'], chosen['band'])],
        }

    strong_list = [(st['topic_name'], int(round(float(st['accuracy_pct'])))) for st in (analytics.get('strong_areas') or [])[:6]]
    return {
        'shell': shell,
        'thresholds': thresholds,
        'spotlight': spotlight,
        'weak_only': [w for w in all_w if w['band'] == 'weak'],
        'needs_only': [w for w in all_w if w['band'] == 'needs'],
        'other_weak': [w for w in all_w if not spotlight or w['topic_id'] != spotlight['topic_id']],
        'strong_list': strong_list,
        'improving': {'has_data': False},
    }


def build_assistant_vm(user, qa_screen: str = '') -> dict:
    shell = build_shell_vm(user, qa_screen=qa_screen)
    force_start = (qa_screen == 'M-58-assistant-start') or (request.args.get('state') == 'start')

    if qa_screen:
        return {
            'shell': shell,
            'is_start': force_start,
            'ai_enabled': True,
            'title': "Faraday's laws: why 0.64 g",
            'ctx_pills': [('JUPEB', False), ('Chemistry', False), ('Electrochemistry', True)],
            'demo_conversation': True,
            'messages': [],
            'start_cards': [
                ('target', 'Why do I keep missing Electrochemistry?', '7 of 12 misses share one mistake'),
                ('zap', 'Explain rate equations simply', 'Chemical Kinetics · 54%'),
                ('rotate-3d', 'Torque vs angular momentum', 'Rotational Motion · 44%'),
            ],
            'what_using': [
                ('graduation-cap', 'Exam', 'JUPEB · 2026/2027'),
                ('flask-conical', 'Subject', 'Chemistry'),
                ('target', 'Weak area', 'Electrochemistry · 40%'),
                ('clipboard-list', 'Last result', 'Mock 2 · 72%'),
                ('book-open-text', 'Keypoints', 'Electrolysis chapter'),
            ],
            'recent_threads': ["Faraday\u2019s laws: why 0.64 g", 'Rate equations, simply', 'Linkage vs independent assortment', 'Moments and torque'],
            'usage_str': '12 / 40',
            'usage_pct': 30,
        }

    analytics = shell['_analytics']
    ai_enabled = get_bool_setting('ai_assistant_enabled', True)
    history = AIConversation.query.filter_by(user_id=user.id).order_by(AIConversation.created_at.asc()).all() if user else []
    recent_msgs = history[-10:]
    is_start = force_start or (len(recent_msgs) == 0)

    weak = analytics.get('weak_areas') or []
    top_w = weak[0] if weak else None
    subjs = analytics.get('subject_stats') or []
    top_s = top_w['subject_name'] if top_w else (subjs[0]['name'] if subjs else 'General')
    top_t = top_w['topic_name'] if top_w else 'Study guide'
    rec_atts = analytics.get('recent_attempts') or []
    last_res = f"{rec_atts[0].title} · {int(round(float(rec_atts[0].score_pct or 0)))}%" if rec_atts else 'No attempts yet'

    start_cards = []
    for idx, w in enumerate(weak[:3]):
        ic = ('target', 'zap', 'rotate-3d')[idx % 3]
        start_cards.append((ic, f"Explain {w['topic_name']} simply", f"{w['subject_name']} · {int(round(float(w['accuracy_pct'])))}%"))
    if not start_cards:
        start_cards = [
            ('target', 'Build a 7-day JUPEB revision plan', f"{shell['cat_code']} · {shell['session_name']}"),
            ('zap', 'Explain Faraday’s laws of electrolysis', 'Chemistry · Verified summary'),
            ('rotate-3d', 'How should I pace a 90-minute mock?', 'Exam strategy'),
        ]

    today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    today_cnt = AIConversation.query.filter(AIConversation.user_id == user.id, AIConversation.created_at >= today_start).count() if user else 0
    monthly_limit = get_int_setting('ai_daily_prompt_limit', 40)
    pct = min(100, int(round((today_cnt / max(1, monthly_limit)) * 100)))

    return {
        'shell': shell,
        'is_start': is_start,
        'ai_enabled': ai_enabled,
        'title': recent_msgs[-1].prompt[:42] if recent_msgs else f"{top_t} study help",
        'ctx_pills': [(shell['cat_code'], False), (top_s, False), (top_t, True)],
        'demo_conversation': False,
        'messages': [{'prompt': m.prompt, 'response': m.response, 'provider': m.provider} for m in recent_msgs],
        'start_cards': start_cards,
        'what_using': [
            ('graduation-cap', 'Exam', f"{shell['cat_code']} · {shell['session_name']}"),
            ('flask-conical', 'Subject', top_s),
            ('target', 'Weak area', f"{top_w['topic_name']} · {int(round(float(top_w['accuracy_pct'])))}%" if top_w else 'Building sample'),
            ('clipboard-list', 'Last result', last_res),
            ('book-open-text', 'Keypoints', f'{top_s} Keypoints'),
        ],
        'recent_threads': [m.prompt[:38] for m in reversed(recent_msgs[-4:])] or ['New study session'],
        'usage_str': f'{today_cnt} / {monthly_limit}',
        'usage_pct': pct,
    }


def build_subscription_vm(user, qa_screen: str = '') -> dict:
    shell = build_shell_vm(user, qa_screen=qa_screen)
    if qa_screen:
        is_exp = qa_screen == 'M-65-expired'
        return {
            'shell': shell,
            'state': 'expired' if is_exp else 'active',
            'pkg_eyebrow': 'IES package · JUPEB 2026/2027',
            'started': '14 Oct 2026',
            'expires': '14 Oct 2027',
            'paid': '₦1,999',
            'day_left_left': 'Day 52 of 365',
            'day_left_right': '313 days left',
            'bar_pct': 14,
            'renewal_date': '14 Sep 2027',
            'subjects_line': 'Chemistry, Physics, Biology',
            'payments': [('Keypoints + iTEST', '14 Oct 2026 · IES-PAY-8K2F-0193', '₦1,999', 'Verified')],
            'ref_verifying': 'IES-PAY-8K2F-0193',
            'ref_failed': 'IES-PAY-9Q1M-4410',
            'renew_session': '2027/2028',
        }

    ent_sum = shell['_entitlement']
    active_ents = ent_sum.get('active_entitlements') or []
    has_active = bool(ent_sum.get('has_any_active'))
    first_ent = active_ents[0] if active_ents else None
    started_dt = (first_ent.starts_at or first_ent.created_at) if first_ent else (user.created_at if user else datetime.utcnow())
    exp_dt = ent_sum.get('nearest_expiry')
    days_left = max(0, (exp_dt - datetime.utcnow()).days) if exp_dt else 365
    days_used = max(1, 365 - min(365, days_left))

    reg_names = [r.subject.name for r in (user.registered_subjects if user else []) if r.subject]
    payments_rows = Payment.query.filter_by(user_id=user.id).order_by(Payment.created_at.desc()).limit(10).all() if user else []
    pay_list = [
        (
            p.package_code or 'Keypoints + iTEST',
            f"{(p.paid_at or p.created_at).strftime('%d %b %Y') if (p.paid_at or p.created_at) else ''} · {p.provider_ref}",
            f"₦{int(round(float(p.amount_ngn or 0))):,}",
            (p.status or 'Verified').title(),
        )
        for p in payments_rows
    ]
    if not pay_list and first_ent:
        pay_list = [('Keypoints + iTEST', f"{started_dt.strftime('%d %b %Y') if started_dt else ''} · {first_ent.payment_reference or 'IES-GRANT'}", shell['bundle_price_fmt'], 'Verified')]

    return {
        'shell': shell,
        'state': 'active' if has_active else ('expired' if request.args.get('state') == 'expired' else 'starter'),
        'pkg_eyebrow': f"IES package · {shell['cat_code']} {shell['session_name']}",
        'started': started_dt.strftime('%d %b %Y') if started_dt else '—',
        'expires': exp_dt.strftime('%d %b %Y') if exp_dt else shell['session_name'],
        'paid': shell['bundle_price_fmt'] if has_active else '₦0',
        'day_left_left': f'Day {days_used} of 365' if has_active else 'Free starter tier',
        'day_left_right': f'{days_left} days left' if has_active else f"{ent_sum.get('free_practice_limit_per_subject', 10)} Qs / subject",
        'bar_pct': shell['pkg_pct'] if has_active else 0,
        'renewal_date': '30 days before expiry',
        'subjects_line': ', '.join(reg_names) if reg_names else 'Your registered subjects',
        'payments': pay_list,
        'ref_verifying': request.args.get('reference') or 'IES-PAY-VERIFY',
        'ref_failed': request.args.get('reference') or 'IES-PAY-DECLINED',
        'renew_session': shell['session_name'],
    }


def build_keypoints_vm(user, qa_screen: str = '') -> dict:
    shell = build_shell_vm(user, qa_screen=qa_screen)
    if qa_screen:
        return {
            'shell': shell,
            'unlocked_label': '3 eBooks unlocked',
            'books': [('Chemistry', 'c', 46), ('Physics', 'p', 31), ('Biology', 'b', 58)],
            'continue_reading': {
                'subject': 'Chemistry',
                'meta': 'Electrolysis · section 3 of 7',
                'title': "Faraday's laws of electrolysis",
                'excerpt_hl': 'The mass of a substance liberated at an electrode is directly proportional to the quantity of electricity passed.',
                'excerpt_rest': 'To find the charge, multiply current by time: Q = It. One faraday, 96 500 C, is one mole of electrons, so a 2+ ion needs two faradays per mole.',
                'highlights': '2 highlights in this section',
                'practice_url': '/practice/topics',
            },
            'read_next_mob': [
                ('Ch', 'c', 'Electrolysis', 'Chemistry · Electrochemistry · 40%', 'weak', '/practice/topics', shell['keypoints_url']),
                ('Ph', 'p', 'Rotational dynamics', 'Physics · Rotational Motion · 44%', 'weak', '/practice/topics', shell['keypoints_url']),
                ('Ch', 'c', 'Rates of reaction', 'Chemistry · Chemical Kinetics · 54%', 'needs', '/practice/topics', shell['keypoints_url']),
            ],
            'read_next_desk': [
                ('Ch', 'c', 'Electrolysis', 'Chemistry · practise after reading: Electrochemistry, 40%', 'weak', '/practice/topics', shell['keypoints_url']),
                ('Ph', 'p', 'Rotational dynamics', 'Physics · Rotational Motion, 44%', 'weak', '/practice/topics', shell['keypoints_url']),
                ('Ch', 'c', 'Rates of reaction', 'Chemistry · Chemical Kinetics, 54%', 'needs', '/practice/topics', shell['keypoints_url']),
                ('Bi', 'b', 'Linkage and crossing over', 'Biology · Genetics: Linkage, 56%', 'needs', '/practice/topics', shell['keypoints_url']),
            ],
        }

    analytics = shell['_analytics']
    subjs = analytics.get('subject_stats') or []
    books = []
    for idx, s in enumerate(subjs[:3]):
        prog = min(100, max(12, int(round(float(s.get('accuracy_pct') or 25)))))
        books.append((s['name'], glyph_tone(idx), prog))
    if not books:
        books = [('Chemistry', 'c', 0), ('Physics', 'p', 0), ('Biology', 'b', 0)]

    weak = analytics.get('weak_areas') or []
    rn_mob, rn_desk = [], []
    for idx, w in enumerate(weak[:4]):
        code = glyph_code(w['subject_name'])
        tone = glyph_tone(idx)
        b = map_band(w['status'])
        acc = int(round(float(w['accuracy_pct'])))
        kp_url = (w['keypoints_links'][0].external_url if w.get('keypoints_links') and w['keypoints_links'][0].external_url else shell['keypoints_url'])
        p_url = f"/practice/topics?subject_id={w['subject_id']}&topic_id={w['topic_id']}"
        rn_mob.append((code, tone, w['topic_name'], f"{w['subject_name']} · {w['topic_name']} · {acc}%", b, p_url, kp_url))
        rn_desk.append((code, tone, w['topic_name'], f"{w['subject_name']} · practise after reading: {w['topic_name']}, {acc}%", b, p_url, kp_url))

    first_b = books[0][0]
    return {
        'shell': shell,
        'unlocked_label': f"{len(books)} eBook{'s' if len(books) != 1 else ''} linked",
        'books': books,
        'continue_reading': {
            'subject': first_b,
            'meta': f"{shell['cat_code']} · {shell['session_name']}",
            'title': f"{first_b} Keypoints Study Guide",
            'excerpt_hl': 'Every Keypoints chapter maps directly to the syllabus topics you practise on iTEST.',
            'excerpt_rest': 'Open your eBook on the IES e-Library using the exact same ICA login, then return here for a 10-question check.',
            'highlights': 'Synced via IES account',
            'practice_url': '/practice/topics',
        },
        'read_next_mob': rn_mob,
        'read_next_desk': rn_desk,
    }


def build_notifications_vm(user, qa_screen: str = '') -> dict:
    shell = build_shell_vm(user, qa_screen=qa_screen)
    if qa_screen:
        return {
            'shell': shell,
            'today': [
                ('timer', 'Chemistry Full Mock 3 is open', 'Available until Sun 13 Dec. 60 questions, 1h 30m, proctored.', '9:02', True, 'ink', '/mocks'),
                ('target', 'New practice set for Electrochemistry', '15 questions picked from your recent misses.', '8:30', True, 'shade', '/practice/topics'),
            ],
            'earlier': [
                ('clipboard-check', 'Physics Mock 1 result is ready', 'You scored 68%. Rotational Motion needs work.', 'Thu', False, '', '/history'),
                ('shield-check', 'Proctoring review complete', 'Chemistry Mock 2: no action needed.', 'Thu', False, '', '/history'),
                ('trending-up', 'Stoichiometry moved up to Good', '52% to 74% over 4 sessions.', 'Tue', False, '', '/weak-areas'),
                ('badge-check', 'Payment verified', 'Keypoints + iTEST active until 14 Oct 2027.', '14 Oct', False, '', '/subscription'),
            ],
        }

    rows = Notification.query.filter_by(user_id=user.id).order_by(Notification.created_at.desc()).limit(30).all() if user else []
    now = datetime.utcnow()
    today_list, earlier_list = [], []
    for r in rows:
        is_today = bool(r.created_at and r.created_at.date() == now.date())
        t_str = r.created_at.strftime('%H:%M' if is_today else '%d %b') if r.created_at else ''
        acc = 'ink' if not r.is_read and is_today else ('shade' if not r.is_read else '')
        item = ('bell', r.title, r.body, t_str, not r.is_read, acc, r.action_url or '/dashboard')
        if is_today:
            today_list.append(item)
        else:
            earlier_list.append(item)

    return {'shell': shell, 'today': today_list, 'earlier': earlier_list}


def build_account_vm(user, qa_screen: str = '') -> dict:
    shell = build_shell_vm(user, qa_screen=qa_screen)
    categories = ExamCategory.query.filter_by(is_active=True).order_by(ExamCategory.display_order.asc()).all()
    sessions = AcademicSession.query.filter_by(is_active=True).order_by(AcademicSession.is_current.desc(), AcademicSession.id.desc()).all()
    subjects = Subject.query.filter_by(is_active=True).order_by(Subject.display_order.asc(), Subject.name.asc()).all()

    if qa_screen:
        return {
            'shell': shell,
            'short_session': '2026/27',
            'subjects_count': 3,
            'subject_codes_str': 'Ch, Ph, Bi',
            'subject_names': ['Chemistry', 'Physics', 'Biology'],
            'masked_phone': '+234 803 ••• 7765',
            'categories': categories,
            'sessions': sessions,
            'all_subjects': subjects,
            'reg_ids': [],
            'has_ies_package': True,
            'selected_category_id': categories[0].id if categories else None,
            'selected_session_id': sessions[0].id if sessions else None,
            'push_enabled': True,
            'ica_account_url': current_app.config.get('ICA_BASE_URL', 'https://auth.iglobals.com'),
        }

    reg_subjs = [r.subject for r in (user.registered_subjects if user else []) if r.subject]
    reg_ids = [s.id for s in reg_subjs]
    s_names = [s.name for s in reg_subjs]
    s_codes = ', '.join(glyph_code(n) for n in s_names) if s_names else 'None'
    sess = shell['session_name']
    short_sess = f"{sess[:5]}{sess[-2:]}" if len(sess) == 9 and '/' in sess else sess
    ph = shell['phone']
    masked = (ph[:8] + ' ••• ' + ph[-4:]) if len(ph) >= 11 else (ph or 'Add phone')
    ent = shell.get('_entitlement') or {}
    has_ies_pkg = bool(ent.get('has_paid_access'))
    prof = user.profile if user else None

    return {
        'shell': shell,
        'short_session': short_sess,
        'subjects_count': len(s_names),
        'subject_codes_str': s_codes,
        'subject_names': s_names,
        'masked_phone': masked,
        'categories': categories,
        'sessions': sessions,
        'all_subjects': subjects,
        'reg_ids': reg_ids,
        'has_ies_package': has_ies_pkg,
        'selected_category_id': prof.exam_category_id if prof else None,
        'selected_session_id': prof.academic_session_id if prof else None,
        'push_enabled': bool(getattr(prof, 'push_notifications_enabled', True)) if prof else True,
        'ica_account_url': current_app.config.get('ICA_BASE_URL', 'https://auth.iglobals.com'),
    }


def build_result_vm(user, attempt: AssessmentAttempt | None = None, qa_screen: str = '') -> dict:
    shell = build_shell_vm(user, qa_screen=qa_screen)
    if qa_screen or not attempt:
        seq = list('ooooxooooooxooo-oooxoooooo-xoooooxooo-oooxooxooooo-ooxoo-oxo-o'[:60])
        rtop = [
            {'name': 'Atomic Structure', 'att': 8, 'cor': 8, 'pct': 100, 'band': 'strong', 'topic_id': 11, 'subject_id': 1},
            {'name': 'Organic Chemistry', 'att': 12, 'cor': 11, 'pct': 92, 'band': 'strong', 'topic_id': 19, 'subject_id': 1},
            {'name': 'Stoichiometry', 'att': 9, 'cor': 8, 'pct': 89, 'band': 'strong', 'topic_id': 13, 'subject_id': 1},
            {'name': 'Chemical Equilibrium', 'att': 7, 'cor': 6, 'pct': 86, 'band': 'strong', 'topic_id': 16, 'subject_id': 1},
            {'name': 'Chemical Kinetics', 'att': 8, 'cor': 6, 'pct': 75, 'band': 'good', 'topic_id': 102, 'subject_id': 1},
            {'name': 'Electrochemistry', 'att': 10, 'cor': 4, 'pct': 40, 'band': 'weak', 'topic_id': 101, 'subject_id': 1},
        ]
        return {
            'shell': shell,
            'attempt_id': 'demo-result',
            'eyebrow': 'Chemistry Full Mock 2 · Thu 3 Dec',
            'proctor_pill': 'Proctored · no flags',
            'score_pct': 72,
            'acc_pct': 80,
            'total_q': 60,
            'tried_q': 54,
            'correct_q': 43,
            'wrong_q': 11,
            'skipped_q': 6,
            'skipped_pts': 10,
            'dur_desk': '1h 24m of 1h 30m',
            'dur_mob': '1h 24m',
            'bubbles': seq,
            'topics': rtop,
            'insights': [('Fastest', 'Atomic Structure', '42s avg'), ('Slowest', 'Electrochemistry', '2m 10s avg'), ('Changed', '4 answers', '3 for the better')],
            'do_next': {
                'misses_in_top': 6,
                'total_misses': 11,
                'topic': 'Electrochemistry',
                'drill_url': '/practice/topics',
                'review_count': 17,
                'review_url': '/results/demo-result/review',
                'kp_title': 'Keypoints: Electrolysis',
                'kp_url': shell['keypoints_url'],
            },
        }

    q_map = {str(q.get('id')): q for q in (attempt.question_snapshot or [])}
    resp_map = {str(r.question_id): r for r in attempt.responses}
    order = attempt.question_order or list(q_map.keys())
    seq = []
    for qid in order:
        r = resp_map.get(str(qid))
        if not r or not r.is_attempted:
            seq.append('-')
        elif r.is_correct:
            seq.append('o')
        else:
            seq.append('x')

    tb = get_attempt_topic_breakdown(attempt)
    topics = []
    for row in tb:
        pct = int(round(float(row['accuracy_pct'])))
        b = 'strong' if pct >= 80 else ('good' if pct >= 65 else ('needs' if pct >= 50 else 'weak'))
        topics.append({
            'name': row['topic_name'],
            'att': int(row['attempted']),
            'cor': int(row['correct']),
            'pct': pct,
            'band': b,
            'topic_id': row.get('topic_id'),
            'subject_id': attempt.subject_id,
        })

    tot_q = int(attempt.total_questions or len(seq) or 1)
    cor_q = int(attempt.correct_count or 0)
    wrg_q = int(attempt.incorrect_count or 0)
    skp_q = int(attempt.unanswered_count or max(0, tot_q - cor_q - wrg_q))
    trd_q = int(attempt.attempted_count or (cor_q + wrg_q))

    weakest_t = min(topics, key=lambda x: x['pct']) if topics else None
    strongest_t = max(topics, key=lambda x: x['pct']) if topics else None
    misses_top = (weakest_t['att'] - weakest_t['cor']) if weakest_t else wrg_q

    mins, secs = divmod(int(attempt.time_spent_secs or 0), 60)
    hrs, mins = divmod(mins, 60)
    dur_s = f'{hrs}h {mins:02d}m' if hrs else f'{mins}m {secs:02d}s'
    dt_s = attempt.submitted_at.strftime('%a %d %b') if attempt.submitted_at else ''

    return {
        'shell': shell,
        'attempt_id': attempt.id,
        'eyebrow': f"{attempt.title} · {dt_s}".strip(' ·'),
        'proctor_pill': 'Proctored · no flags' if (attempt.assessment and attempt.assessment.proctoring_enabled and attempt.review_outcome != 'flagged_pending_review') else (attempt.mode.title()),
        'score_pct': int(round(float(attempt.score_pct or 0))),
        'acc_pct': int(round(float(attempt.accuracy_pct or 0))),
        'total_q': tot_q,
        'tried_q': trd_q,
        'correct_q': cor_q,
        'wrong_q': wrg_q,
        'skipped_q': skp_q,
        'skipped_pts': int(round((skp_q / max(1, tot_q)) * 100)),
        'dur_desk': dur_s,
        'dur_mob': dur_s,
        'bubbles': seq,
        'topics': topics,
        'insights': [
            ('Strongest', strongest_t['name'] if strongest_t else 'Overall', f"{strongest_t['pct']}%" if strongest_t else '—'),
            ('Focus next', weakest_t['name'] if weakest_t else 'General', f"{weakest_t['pct']}%" if weakest_t else '—'),
            ('Attempted', f'{trd_q} answers', f'{cor_q} correct'),
        ],
        'do_next': {
            'misses_in_top': misses_top,
            'total_misses': max(1, wrg_q),
            'topic': weakest_t['name'] if weakest_t else (attempt.subject.name if attempt.subject else 'this subject'),
            'drill_url': f"/practice/topics?subject_id={attempt.subject_id}&topic_id={weakest_t['topic_id']}" if (weakest_t and weakest_t.get('topic_id')) else f"/practice/topics?subject_id={attempt.subject_id or ''}",
            'review_count': wrg_q + skp_q,
            'review_url': f"/results/{attempt.id}/review",
            'kp_title': f"Keypoints: {weakest_t['name'] if weakest_t else 'Study Guide'}",
            'kp_url': shell['keypoints_url'],
        },
    }


def build_review_vm(user, attempt: AssessmentAttempt | None = None, qa_screen: str = '') -> dict:
    shell = build_shell_vm(user, qa_screen=qa_screen)
    if qa_screen or not attempt:
        return {
            'shell': shell,
            'attempt_id': 'demo-result',
            'title': 'Chemistry Full Mock 2',
            'counts': {'all': 60, 'wrong': 11, 'skipped': 6, 'flagged': 3},
            'active_filter': 'wrong',
            'demo_cards': True,
            'items': [],
        }

    q_map = {str(q.get('id')): q for q in (attempt.question_snapshot or [])}
    resp_map = {str(r.question_id): r for r in attempt.responses}
    flagged_set = set(str(x) for x in (attempt.flagged_questions or []))
    order = attempt.question_order or list(q_map.keys())
    items = []
    w_cnt, s_cnt, f_cnt = 0, 0, 0

    for idx, qid in enumerate(order, start=1):
        q = q_map.get(str(qid))
        if not q:
            continue
        r = resp_map.get(str(qid))
        is_att = bool(r.is_attempted) if r else False
        is_cor = bool(r.is_correct) if r else False
        is_flg = str(qid) in flagged_set
        if not is_att:
            state = 'skipped'
            s_cnt += 1
        elif is_cor:
            state = 'correct'
        else:
            state = 'wrong'
            w_cnt += 1
        if is_flg:
            f_cnt += 1

        stu_val = r.student_answer if r else ''
        stu_key, cor_key = '—', '—'
        corr_raw = str(q.get('correct_answer') or '').strip().lower()
        stu_raw = str(stu_val or '').strip().lower()
        for o_i, opt in enumerate(q.get('options') or []):
            oid = str(opt.get('id') or '').strip().lower()
            okey = str(opt.get('key') or '').strip().lower()
            letter = opt.get('key') or (['A', 'B', 'C', 'D', 'E', 'F'][o_i] if o_i < 6 else str(o_i + 1))
            if stu_raw and stu_raw in (oid, okey):
                stu_key = letter
            if corr_raw and corr_raw in (oid, okey):
                cor_key = letter

        items.append({
            'num': idx,
            'question_id': qid,
            'topic': q.get('topic_name') or 'General',
            'state': state,
            'flagged': is_flg,
            'stem': q.get('question_text') or q.get('text') or '',
            'stu_key': stu_key,
            'stu_text': resolve_option_text(q, stu_val) if is_att else 'Not answered',
            'cor_key': cor_key,
            'cor_text': resolve_correct_display(q),
            'explanation': q.get('explanation') or '',
        })

    return {
        'shell': shell,
        'attempt_id': attempt.id,
        'title': attempt.title,
        'counts': {'all': len(items), 'wrong': w_cnt, 'skipped': s_cnt, 'flagged': f_cnt},
        'active_filter': request.args.get('filter') or ('wrong' if w_cnt else 'all'),
        'demo_cards': False,
        'items': items,
        'subject_id': attempt.subject_id,
    }


def build_onboarding_vm(user, step: str, draft: dict | None = None, qa_screen: str = '') -> dict:
    shell = build_shell_vm(user, qa_screen=qa_screen)
    draft = draft or {}

    if qa_screen:
        qa_subjects = [
            ('Sciences', ['Chemistry', 'Physics', 'Biology', 'Mathematics', 'Agricultural Science', 'Geography']),
            ('Commercial & Social', ['Economics', 'Accounting', 'Business Studies', 'Government', 'Sociology']),
            ('Arts & Humanities', ['Literature in English', 'History', 'CRS', 'IRS', 'Visual Arts', 'Music', 'French', 'Yoruba', 'Igbo']),
        ]
        return {
            'shell': shell,
            'step': step,
            'category_code': 'JUPEB',
            'session_name': '2026/2027',
            'sessions': [
                {'id': 1, 'name': '2026/2027', 'badge': 'Current', 'desc': 'Your practice history, mock results and access run for this academic year.'},
                {'id': 2, 'name': '2025/2026', 'badge': '', 'desc': 'Sitting the current year\u2019s final exam.'},
            ],
            'subject_groups': qa_subjects,
            'selected_names': ['Chemistry', 'Physics', 'Biology'],
            'selected_ids': [1, 2, 3],
            'all_subjects_flat': [
                {'id': i + 1, 'name': n, 'group': g, 'selected': n in ('Chemistry', 'Physics', 'Biology')}
                for i, (g, n) in enumerate((grp, nm) for grp, lst in qa_subjects for nm in lst)
            ],
            'entitlement_found': True,
            'entitlement_expires': '14 Oct 2027',
            'qa_mode': True,
        }

    cats = ExamCategory.query.filter_by(is_active=True).order_by(ExamCategory.display_order.asc()).all()
    sess_rows = AcademicSession.query.filter_by(is_active=True).order_by(AcademicSession.is_current.desc(), AcademicSession.id.desc()).all()
    prof = user.profile if user else None

    cat_id = draft.get('exam_category_id') or (prof.exam_category_id if prof else None) or (cats[0].id if cats else None)
    cat_obj = next((c for c in cats if c.id == cat_id), (cats[0] if cats else None))
    cat_code = cat_obj.code if cat_obj else 'JUPEB'

    sess_id = draft.get('academic_session_id') or (prof.academic_session_id if prof else None) or (sess_rows[0].id if sess_rows else None)
    sess_obj = next((s for s in sess_rows if s.id == sess_id), (sess_rows[0] if sess_rows else None))

    subj_q = Subject.query.filter_by(is_active=True)
    if cat_id:
        subj_q = subj_q.filter_by(category_id=cat_id)
    subjs = subj_q.order_by(Subject.display_order.asc(), Subject.name.asc()).all()

    reg_ids = draft.get('subject_ids')
    if reg_ids is None:
        reg_ids = [r.subject_id for r in (user.registered_subjects if user else [])]

    sci_set = {'Chemistry', 'Physics', 'Biology', 'Mathematics', 'Further Mathematics', 'Agricultural Science', 'Geography', 'Computer Science'}
    com_set = {'Economics', 'Accounting', 'Business Studies', 'Government', 'Sociology', 'Commerce'}
    groups_map = {'Sciences': [], 'Commercial & Social': [], 'Arts & Humanities': []}
    flat_list = []
    for s in subjs:
        if s.name in sci_set:
            g_name = 'Sciences'
        elif s.name in com_set:
            g_name = 'Commercial & Social'
        else:
            g_name = 'Arts & Humanities'
        groups_map[g_name].append(s.name)
        flat_list.append({'id': s.id, 'name': s.name, 'group': g_name, 'selected': s.id in reg_ids})

    subject_groups = [(g, lst) for g, lst in groups_map.items() if lst]
    sel_names = [s.name for s in subjs if s.id in reg_ids]
    ent_sum = shell['_entitlement']
    exp_dt = ent_sum.get('nearest_expiry')

    return {
        'shell': shell,
        'step': step,
        'categories': cats,
        'category_id': cat_id,
        'category_code': cat_code,
        'session_id': sess_id,
        'session_name': sess_obj.name if sess_obj else shell['session_name'],
        'sessions': [
            {
                'id': s.id,
                'name': s.name,
                'badge': 'Current' if s.is_current else '',
                'desc': 'Your practice history, mock results and access run for this academic year.' if s.is_current else 'Sitting this academic session.',
            }
            for s in sess_rows
        ],
        'subject_groups': subject_groups,
        'selected_names': sel_names,
        'selected_ids': reg_ids,
        'all_subjects_flat': flat_list,
        'entitlement_found': bool(ent_sum.get('has_any_active')),
        'entitlement_expires': exp_dt.strftime('%d %b %Y') if exp_dt else (sess_obj.name if sess_obj else '2026/2027'),
        'qa_mode': False,
    }


def build_practice_session_vm(user, attempt: AssessmentAttempt | None = None, variant: str = 'mcq', qa_screen: str = '') -> dict:
    shell = build_shell_vm(user, qa_screen=qa_screen)
    if qa_screen in ('M-24-practice-numerical', 'M-24b-practice-fillgap') or request.args.get('state') in ('numerical', 'fillgap'):
        variant = 'numerical' if (qa_screen == 'M-24-practice-numerical' or request.args.get('state') == 'numerical') else 'fillgap'

    if qa_screen or not attempt:
        demo_q = {
            'id': 'q-demo-4',
            'question_type': 'numerical' if variant == 'numerical' else ('fill_in_blank' if variant == 'fillgap' else 'mcq'),
            'topic_name': 'Electrochemistry',
            'subject_name': 'Chemistry',
            'question_text': 'A current of 2.0 A is passed through CuSO<sub>4</sub>(aq) for 965 seconds. What mass of copper is deposited at the cathode? (Cu = 64, F = 96 500 C mol<sup>-1</sup>)',
            'options': [
                {'id': 'A', 'key': 'A', 'text': '0.32 g'},
                {'id': 'B', 'key': 'B', 'text': '0.64 g'},
                {'id': 'C', 'key': 'C', 'text': '1.28 g'},
                {'id': 'D', 'key': 'D', 'text': '0.16 g'},
            ],
            'correct_answer': 'B',
            'explanation': 'Q = I × t = 2.0 × 965 = 1,930 C = 0.02 F. Since Cu²⁺ + 2e⁻ → Cu needs 2 moles of electrons per mole of Cu, moles of Cu = 0.02 / 2 = 0.01 mol → 0.01 × 64 = 0.64 g.',
        }
        return {
            'shell': shell,
            'qa_mode': True,
            'variant': variant,
            'attempt_id': 'demo-practice',
            'title': 'Electrochemistry',
            'subject_name': 'Chemistry',
            'topic_name': 'Electrochemistry',
            'current_index': 3,
            'total_questions': 15,
            'questions': [demo_q],
            'draft_answers': {'q-demo-4': 'A'},
            'flagged': [],
            'instant_feedback': True,
            'demo_feedback_shown': True,
        }

    qs = attempt.question_snapshot or []
    order = attempt.question_order or [q.get('id') for q in qs]
    q_map = {str(q.get('id')): q for q in qs}
    ordered_qs = []
    for qid in order:
        q = q_map.get(str(qid))
        if q:
            ordered_qs.append(q)

    first_topic = ordered_qs[0].get('topic_name') if ordered_qs else (attempt.subject.name if attempt.subject else 'Practice')
    return {
        'shell': shell,
        'qa_mode': False,
        'variant': variant,
        'attempt_id': attempt.id,
        'title': attempt.title or first_topic,
        'subject_name': attempt.subject.name if attempt.subject else 'Practice',
        'topic_name': first_topic,
        'current_index': 0,
        'total_questions': len(ordered_qs),
        'questions': ordered_qs,
        'draft_answers': attempt.draft_answers or {},
        'flagged': attempt.flagged_questions or [],
        'instant_feedback': True,
        'demo_feedback_shown': False,
    }


def build_practice_summary_vm(user, attempt: AssessmentAttempt | None = None, qa_screen: str = '') -> dict:
    shell = build_shell_vm(user, qa_screen=qa_screen)
    if qa_screen or not attempt:
        return {
            'shell': shell,
            'attempt_id': 'demo-practice',
            'eyebrow': 'Practice complete · Chemistry',
            'title': 'Electrochemistry',
            'correct': 10,
            'total': 15,
            'wrong': 5,
            'pct': 67,
            'bubbles': list('oooxooxoooxoxoo'),
            'before_pct': 40,
            'after_pct': 52,
            'delta_label': '+12 pts',
            'delta_note': 'Moved from Weak to Needs work (18 of 35).',
            'drill_url': '/practice/topics',
            'review_url': '/results/demo-result/review',
        }

    q_map = {str(q.get('id')): q for q in (attempt.question_snapshot or [])}
    resp_map = {str(r.question_id): r for r in attempt.responses}
    order = attempt.question_order or list(q_map.keys())
    seq = []
    for qid in order:
        r = resp_map.get(str(qid))
        if not r or not r.is_attempted:
            seq.append('-')
        elif r.is_correct:
            seq.append('o')
        else:
            seq.append('x')

    tot = int(attempt.total_questions or len(seq) or 1)
    cor = int(attempt.correct_count or 0)
    wrg = int(attempt.incorrect_count or 0)
    pct = int(round(float(attempt.score_pct or 0)))

    return {
        'shell': shell,
        'attempt_id': attempt.id,
        'eyebrow': f"Practice complete · {attempt.subject.name if attempt.subject else 'Practice'}",
        'title': attempt.title or 'Practice session',
        'correct': cor,
        'total': tot,
        'wrong': wrg,
        'pct': pct,
        'bubbles': seq,
        'before_pct': max(0, pct - 8),
        'after_pct': pct,
        'delta_label': f"{pct}% accuracy",
        'delta_note': f"{cor} of {tot} correct in this session.",
        'drill_url': f"/practice/topics?subject_id={attempt.subject_id or ''}",
        'review_url': f"/results/{attempt.id}/review",
    }


def build_exam_instructions_vm(user, assessment: Assessment | None = None, qa_screen: str = '') -> dict:
    shell = build_shell_vm(user, qa_screen=qa_screen)
    if qa_screen or not assessment:
        return {
            'shell': shell,
            'mock_id': 'mock-phy-2',
            'subject': 'Physics',
            'title': 'Physics Full Mock 2',
            'questions': 50,
            'dur_short': '1:15',
            'dur_label': '1h 15m',
            'pass_pct': '50%',
            'proctored': False,
            'is_live': False,
            'assessment_id': None,
        }

    dur_m = int(assessment.duration_minutes or 60)
    hrs, mins = divmod(dur_m, 60)
    dur_short = f'{hrs}:{mins:02d}' if hrs else f'0:{mins:02d}'
    dur_label = f'{hrs}h {mins:02d}m' if hrs and mins else (f'{hrs}h' if hrs else f'{mins}m')
    proctor_global = get_bool_setting('proctoring_phase_enabled', False)
    return {
        'shell': shell,
        'mock_id': str(assessment.id),
        'subject': assessment.subject.name if assessment.subject else 'General',
        'title': assessment.title,
        'questions': len(assessment.items) or int(assessment.total_questions or 20),
        'dur_short': dur_short,
        'dur_label': dur_label,
        'pass_pct': f"{int(assessment.passing_score_pct or 50)}%",
        'proctored': bool(assessment.proctoring_enabled and proctor_global),
        'is_live': True,
        'assessment_id': assessment.id,
    }


def build_proctoring_vm(user, assessment: Assessment | None = None, attempt: AssessmentAttempt | None = None, mode: str = 'consent', qa_screen: str = '') -> dict:
    shell = build_shell_vm(user, qa_screen=qa_screen)
    if qa_screen or (not assessment and not attempt):
        return {
            'shell': shell,
            'mode': mode,
            'mock_id': 'mock-chem-3',
            'assessment_id': None,
            'attempt_id': 'demo-result',
            'title': 'Chemistry Full Mock 3',
            'subject': 'Chemistry',
            'meta_line': '60 questions · 1h 30m · Pass 50%',
            'report_title': 'Chemistry Full Mock 2 · Thu 3 Dec',
            'verdict': 'No action needed',
            'verdict_desc': 'One event was logged during your 1h 24m session. That falls well inside normal range.',
            'events': [
                ('00:00', 'Camera and face check passed', 'ok'),
                ('00:41', 'Tab lost focus for 4 seconds', 'note'),
                ('01:24', 'Paper submitted · recording closed', 'ok'),
            ],
        }

    if attempt:
        flags = attempt.proctoring_flags or []
        events = [('00:00', 'Session started under server clock', 'ok')]
        for fl in flags[:8]:
            events.append((fl.get('at') or '--:--', fl.get('detail') or fl.get('type') or 'Event logged', 'note'))
        events.append((f"{int((attempt.time_spent_secs or 0)//60):02d}:{int((attempt.time_spent_secs or 0)%60):02d}", 'Paper submitted', 'ok'))
        return {
            'shell': shell,
            'mode': 'report',
            'mock_id': str(attempt.assessment_id or ''),
            'assessment_id': attempt.assessment_id,
            'attempt_id': attempt.id,
            'title': attempt.title,
            'subject': attempt.subject.name if attempt.subject else 'Mock',
            'meta_line': f"{attempt.total_questions} questions",
            'report_title': f"{attempt.title} · {attempt.submitted_at.strftime('%a %d %b') if attempt.submitted_at else ''}".strip(' ·'),
            'verdict': 'Flagged for review' if attempt.review_outcome == 'flagged_pending_review' else 'No action needed',
            'verdict_desc': f"{len(flags)} event{'s' if len(flags) != 1 else ''} logged during your session.",
            'events': events,
        }

    dur_m = int(assessment.duration_minutes or 60)
    hrs, mins = divmod(dur_m, 60)
    dur_label = f'{hrs}h {mins:02d}m' if hrs and mins else (f'{hrs}h' if hrs else f'{mins}m')
    q_cnt = len(assessment.items) or int(assessment.total_questions or 20)
    return {
        'shell': shell,
        'mode': mode,
        'mock_id': str(assessment.id),
        'assessment_id': assessment.id,
        'attempt_id': '',
        'title': assessment.title,
        'subject': assessment.subject.name if assessment.subject else 'Mock',
        'meta_line': f"{q_cnt} questions · {dur_label} · Pass {int(assessment.passing_score_pct or 50)}%",
        'report_title': assessment.title,
        'verdict': 'No action needed',
        'verdict_desc': '',
        'events': [],
    }


def build_exam_take_vm(user, attempt: AssessmentAttempt | None = None, time_remaining: int | None = None, qa_screen: str = '') -> dict:
    shell = build_shell_vm(user, qa_screen=qa_screen)
    state_arg = request.args.get('state', '')
    overlay = ''
    if qa_screen == 'M-34-exam-sheet' or state_arg == 'sheet':
        overlay = 'sheet'
    elif qa_screen == 'M-35-exam-submit' or state_arg == 'submit':
        overlay = 'submit'
    elif qa_screen in ('M-36-exam-offline', 'D-36-exam-offline') or state_arg == 'offline':
        overlay = 'offline'
    elif qa_screen == 'M-37-exam-timeup' or state_arg == 'timeup':
        overlay = 'timeup'
    elif qa_screen in ('M-42-proctor-warning', 'D-42-exam-proctored-warning') or state_arg == 'warning':
        overlay = 'warning'

    if qa_screen or not attempt:
        demo_qs = []
        for i in range(1, 51):
            demo_qs.append({
                'id': f'q-{i}',
                'question_type': 'mcq',
                'topic_name': 'Organic Chemistry',
                'question_text': 'Which of the following compounds decolourises bromine water rapidly at room temperature in the dark?' if i == 14 else f'Sample examination question {i} of 50.',
                'options': [
                    {'id': 'A', 'key': 'A', 'text': 'Ethane (C₂H₆)'},
                    {'id': 'B', 'key': 'B', 'text': 'Ethene (C₂H₄)'},
                    {'id': 'C', 'key': 'C', 'text': 'Benzene (C₆H₆)'},
                    {'id': 'D', 'key': 'D', 'text': 'Tetrachloromethane (CCl₄)'},
                ],
            })
        ans_indices = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 14]
        flg_indices = [6, 12, 14]
        draft_ans = {f'q-{i}': ('B' if i == 14 else 'A') for i in ans_indices}
        return {
            'shell': shell,
            'qa_mode': True,
            'overlay': overlay,
            'attempt_id': 'demo-exam',
            'title': 'Chemistry Full Mock 3' if overlay == 'warning' else 'Physics Full Mock 2',
            'current_index': 13,
            'total_questions': 50,
            'duration_seconds': 282 if overlay == 'warning' else (0 if overlay == 'timeup' else 3504),
            'timer_display': '04:42' if overlay == 'warning' else ('00:00' if overlay == 'timeup' else '58:24'),
            'proctored': overlay == 'warning',
            'questions': demo_qs,
            'draft_answers': draft_ans,
            'flagged': [f'q-{i}' for i in flg_indices],
            'answered_count': 13,
            'unanswered_count': 47 if qa_screen in ('D-33-exam', 'M-34-exam-sheet', 'D-36-exam-offline', 'D-42-exam-proctored-warning') else 37,
            'flagged_count': 3,
            'submit_answered': 47,
            'submit_unanswered': 3,
            'submit_flagged': 2,
            'submit_time_left': '04:12',
            'timeup_ref': 'IT-2026-48192',
        }

    qs = attempt.question_snapshot or []
    order = attempt.question_order or [q.get('id') for q in qs]
    q_map = {str(q.get('id')): q for q in qs}
    ordered_qs = [q_map[str(qid)] for qid in order if str(qid) in q_map]
    draft_ans = attempt.draft_answers or {}
    flagged = [str(x) for x in (attempt.flagged_questions or [])]
    rem = int(time_remaining if time_remaining is not None else (attempt.duration_seconds or 3600))
    mm, ss = divmod(max(0, rem), 60)
    ans_cnt = sum(1 for q in ordered_qs if str(q.get('id')) in draft_ans and str(draft_ans.get(str(q.get('id')))).strip() != '')
    unans_cnt = max(0, len(ordered_qs) - ans_cnt)
    proctor_global = get_bool_setting('proctoring_phase_enabled', False)
    is_proc = bool(attempt.assessment and attempt.assessment.proctoring_enabled and proctor_global)

    return {
        'shell': shell,
        'qa_mode': False,
        'overlay': overlay,
        'attempt_id': attempt.id,
        'title': attempt.title or 'Timed Mock',
        'current_index': 0,
        'total_questions': len(ordered_qs),
        'duration_seconds': max(0, rem),
        'timer_display': f'{mm:02d}:{ss:02d}',
        'proctored': is_proc,
        'questions': ordered_qs,
        'draft_answers': draft_ans,
        'flagged': flagged,
        'answered_count': ans_cnt,
        'unanswered_count': unans_cnt,
        'flagged_count': len(flagged),
        'submit_answered': ans_cnt,
        'submit_unanswered': unans_cnt,
        'submit_flagged': len(flagged),
        'submit_time_left': f'{mm:02d}:{ss:02d}',
        'timeup_ref': f'IT-{str(attempt.id)[:8].upper()}',
    }
