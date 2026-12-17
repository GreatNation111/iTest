"""Idempotent seeders for PRD 2.0 reference taxonomy, settings, and verified JUPEB catalog."""
import re
import uuid
from datetime import date, datetime

from app.extensions import db
from app.models import (
    AcademicSession,
    Assessment,
    AssessmentQuestion,
    ExamCategory,
    PackageDefinition,
    PlatformSetting,
    Question,
    Subject,
    Topic,
)

# Verified 10 JUPEB subjects and starter questions from app/utils/catalog.py
# Organized under structured syllabus topics for PRD 2.0 Practice & Weak-Area workflows.
VERIFIED_JUPEB_CATALOG = [
    {
        'catalog_key': 'jupeb-mathematics',
        'code': 'MTH',
        'name': 'Mathematics',
        'accent_color': '#5521B5',
        'icon': 'sigma',
        'description': 'Pure mathematics, algebra, calculus, trigonometry, and coordinate geometry.',
        'topics': [
            ('Algebra & Logarithms', 'algebra-logarithms'),
            ('Differential Calculus', 'differential-calculus'),
            ('Geometry & Trigonometry', 'geometry-trigonometry'),
        ],
        'questions': [
            ('Algebra & Logarithms', 'If 2x + 3 = 11, what is x?', ['4', '3', '5', '7'], 0, 'Subtract 3 from both sides: 2x = 8, so x = 4.'),
            ('Differential Calculus', 'What is the derivative of x^3 with respect to x?', ['3x^2', 'x^2', '3x', 'x^4/4'], 0, 'Using the power rule d/dx(x^n) = n*x^(n-1), d/dx(x^3) = 3x^2.'),
            ('Geometry & Trigonometry', 'What is the sum of the interior angles of a triangle?', ['90°', '180°', '270°', '360°'], 1, 'In Euclidean geometry, the interior angles of any triangle sum to 180°.'),
            ('Algebra & Logarithms', 'What is log₁₀(1000)?', ['2', '3', '10', '100'], 1, '10^3 = 1000, therefore log base 10 of 1000 is 3.'),
            ('Algebra & Logarithms', 'What is the value of 5! (5 factorial)?', ['25', '60', '120', '720'], 2, '5! = 5 × 4 × 3 × 2 × 1 = 120.'),
        ],
    },
    {
        'catalog_key': 'jupeb-physics',
        'code': 'PHY',
        'name': 'Physics',
        'accent_color': '#2563EB',
        'icon': 'atom',
        'description': 'Mechanics, waves, optics, electricity, magnetism, and modern physics.',
        'topics': [
            ('Mechanics & Motion', 'mechanics-motion'),
            ('Electricity & Magnetism', 'electricity-magnetism'),
            ('Waves & Optics', 'waves-optics'),
        ],
        'questions': [
            ('Mechanics & Motion', 'What is the SI unit of force?', ['Joule', 'Watt', 'Newton', 'Pascal'], 2, 'Force is measured in Newtons (N = kg·m/s²).'),
            ('Mechanics & Motion', 'Acceleration due to gravity near the Earth’s surface is approximately:', ['9.8 m/s²', '1.6 m/s²', '98 m/s²', '0.98 m/s²'], 0, 'Standard gravitational acceleration g near Earth’s surface is ~9.8 m/s².'),
            ('Mechanics & Motion', 'Which of these is a vector quantity?', ['Speed', 'Mass', 'Velocity', 'Energy'], 2, 'Velocity has both magnitude and direction, making it a vector quantity.'),
            ('Electricity & Magnetism', 'According to Ohm’s law, V equals:', ['I/R', 'IR', 'R/I', 'I²R'], 1, 'Ohm’s law states V = I × R (potential difference = current × resistance).'),
            ('Waves & Optics', 'The speed of light in a vacuum is approximately:', ['3.0 × 10⁸ m/s', '3.0 × 10⁶ m/s', '3.4 × 10² m/s', '1.5 × 10⁸ m/s'], 0, 'Light travels in vacuum at c ≈ 3.0 × 10⁸ m/s.'),
        ],
    },
    {
        'catalog_key': 'jupeb-chemistry',
        'code': 'CHM',
        'name': 'Chemistry',
        'accent_color': '#059669',
        'icon': 'flask-conical',
        'description': 'General, physical, inorganic, and organic chemistry for A-Level candidates.',
        'topics': [
            ('Atomic Structure & Periodicity', 'atomic-structure-periodicity'),
            ('Acids, Bases & Solutions', 'acids-bases-solutions'),
            ('Chemical Reactions & Stoichiometry', 'chemical-reactions-stoichiometry'),
        ],
        'questions': [
            ('Atomic Structure & Periodicity', 'What is the atomic number of carbon?', ['4', '6', '8', '12'], 1, 'Carbon has 6 protons in its nucleus, so its atomic number is 6.'),
            ('Acids, Bases & Solutions', 'What is the chemical formula of water?', ['H₂O', 'HO₂', 'H₂O₂', 'OH'], 0, 'Each water molecule consists of two hydrogen atoms bonded to one oxygen atom (H₂O).'),
            ('Acids, Bases & Solutions', 'The pH of pure water at 25°C is:', ['0', '5', '7', '14'], 2, 'Pure neutral water has [H⁺] = 10⁻⁷ M at 25°C, giving pH = 7.'),
            ('Chemical Reactions & Stoichiometry', 'Which gas is produced when zinc reacts with dilute hydrochloric acid?', ['Oxygen', 'Chlorine', 'Carbon dioxide', 'Hydrogen'], 3, 'Zn + 2HCl → ZnCl₂ + H₂↑, releasing hydrogen gas.'),
            ('Atomic Structure & Periodicity', 'Which is the most electronegative element?', ['Oxygen', 'Fluorine', 'Chlorine', 'Nitrogen'], 1, 'Fluorine has the highest Pauling electronegativity (3.98).'),
        ],
    },
    {
        'catalog_key': 'jupeb-biology',
        'code': 'BIO',
        'name': 'Biology',
        'accent_color': '#10B981',
        'icon': 'dna',
        'description': 'Cell biology, genetics, plant physiology, and mammalian anatomy.',
        'topics': [
            ('Cell Structure & Organelles', 'cell-structure-organelles'),
            ('Plant Physiology & Photosynthesis', 'plant-physiology-photosynthesis'),
            ('Genetics & Human Physiology', 'genetics-human-physiology'),
        ],
        'questions': [
            ('Cell Structure & Organelles', 'Which organelle is known as the powerhouse of the cell?', ['Nucleus', 'Ribosome', 'Mitochondrion', 'Golgi body'], 2, 'Mitochondria generate most of the cell’s ATP through aerobic respiration.'),
            ('Plant Physiology & Photosynthesis', 'The process by which green plants make their food is called:', ['Respiration', 'Photosynthesis', 'Transpiration', 'Digestion'], 1, 'Green plants convert light energy, CO₂, and water into glucose via photosynthesis.'),
            ('Genetics & Human Physiology', 'The basic unit of heredity is the:', ['Cell', 'Gene', 'Tissue', 'Organ'], 1, 'A gene is the fundamental physical and functional unit of heredity.'),
            ('Genetics & Human Physiology', 'Which blood cells mainly fight infection?', ['Red blood cells', 'Platelets', 'White blood cells', 'Plasma'], 2, 'White blood cells (leukocytes) form the primary cellular immune defense.'),
            ('Genetics & Human Physiology', 'How many chambers does the human heart have?', ['2', '3', '4', '5'], 2, 'The human heart has four chambers: two atria and two ventricles.'),
        ],
    },
    {
        'catalog_key': 'jupeb-government',
        'code': 'GOV',
        'name': 'Government',
        'accent_color': '#D97706',
        'icon': 'landmark',
        'description': 'Political theory, constitutional development, and comparative governance.',
        'topics': [
            ('Nigerian Constitutional Development', 'nigerian-constitutional-development'),
            ('Organs & Systems of Government', 'organs-systems-government'),
        ],
        'questions': [
            ('Nigerian Constitutional Development', 'Nigeria’s current constitution came into force in:', ['1963', '1979', '1989', '1999'], 3, 'The Fourth Republic operates under the 1999 Constitution of the Federal Republic of Nigeria.'),
            ('Organs & Systems of Government', 'Which arm of government interprets the law?', ['Legislature', 'Executive', 'Judiciary', 'Civil service'], 2, 'The judiciary interprets laws and adjudicates disputes.'),
            ('Organs & Systems of Government', 'Dividing government powers among three arms is known as:', ['Federalism', 'Separation of powers', 'Rule of law', 'Delegated legislation'], 1, 'Separation of powers distributes legislative, executive, and judicial authority across distinct organs.'),
            ('Nigerian Constitutional Development', 'What is the minimum voting age in Nigeria?', ['16', '18', '21', '25'], 1, 'Universal adult suffrage in Nigeria begins at age 18.'),
            ('Organs & Systems of Government', 'A system where power is shared between a central government and component units is:', ['Unitary', 'Confederal', 'Federal', 'Monarchical'], 2, 'Federalism constitutionally divides powers between a central authority and constituent states/regions.'),
        ],
    },
    {
        'catalog_key': 'jupeb-literature-in-english',
        'code': 'LIT',
        'name': 'Literature-in-English',
        'accent_color': '#BE185D',
        'icon': 'book-open-text',
        'description': 'African and non-African prose, drama, poetry, and literary devices.',
        'topics': [
            ('African Prose & Drama', 'african-prose-drama'),
            ('Poetry & Literary Devices', 'poetry-literary-devices'),
        ],
        'questions': [
            ('African Prose & Drama', 'Who wrote “Things Fall Apart”?', ['Wole Soyinka', 'Chinua Achebe', 'Ngugi wa Thiong’o', 'Buchi Emecheta'], 1, 'Chinua Achebe published Things Fall Apart in 1958.'),
            ('Poetry & Literary Devices', 'A poem of fourteen lines is called a:', ['Haiku', 'Ode', 'Sonnet', 'Limerick'], 2, 'A sonnet traditionally consists of 14 lines following a specific rhyme scheme.'),
            ('Poetry & Literary Devices', 'A comparison using “like” or “as” is a:', ['Metaphor', 'Simile', 'Hyperbole', 'Personification'], 1, 'Similes make explicit comparisons using "like" or "as".'),
            ('African Prose & Drama', 'The main character in a story is the:', ['Antagonist', 'Narrator', 'Protagonist', 'Foil'], 2, 'The protagonist is the central character around whom the plot revolves.'),
            ('African Prose & Drama', 'Wole Soyinka won the Nobel Prize in Literature in:', ['1976', '1986', '1996', '2006'], 1, 'Wole Soyinka became the first African Nobel Laureate in Literature in 1986.'),
        ],
    },
    {
        'catalog_key': 'jupeb-economics',
        'code': 'ECN',
        'name': 'Economics',
        'accent_color': '#0F766E',
        'icon': 'trending-up',
        'description': 'Microeconomic price theory, market structures, and macroeconomic policy.',
        'topics': [
            ('Demand, Supply & Scarcity', 'demand-supply-scarcity'),
            ('Market Structures & National Income', 'market-structures-national-income'),
        ],
        'questions': [
            ('Demand, Supply & Scarcity', 'By the law of demand, when price rises (other things equal), quantity demanded:', ['Rises', 'Falls', 'Stays the same', 'Doubles'], 1, 'Price and quantity demanded move inversely ceteris paribus.'),
            ('Demand, Supply & Scarcity', 'The basic economic problem arises from:', ['Scarcity', 'Inflation', 'Taxation', 'Unemployment'], 0, 'Scarcity occurs because unlimited human wants exceed limited resources.'),
            ('Market Structures & National Income', 'A market with a single seller is a:', ['Monopoly', 'Oligopoly', 'Perfect competition', 'Duopoly'], 0, 'A monopoly consists of a single dominant seller with high barriers to entry.'),
            ('Market Structures & National Income', 'GDP stands for:', ['General Domestic Price', 'Gross Domestic Product', 'Gross Demand Projection', 'Government Development Plan'], 1, 'Gross Domestic Product measures total domestic output of final goods and services.'),
            ('Demand, Supply & Scarcity', 'Opportunity cost is:', ['The money price of a good', 'The next best alternative forgone', 'The cost of production', 'A tax on imports'], 1, 'Opportunity cost is the value of the best forgone alternative when making a choice.'),
        ],
    },
    {
        'catalog_key': 'jupeb-crs',
        'code': 'CRS',
        'name': 'Christian Religious Studies',
        'accent_color': '#7C3AED',
        'icon': 'scroll-text',
        'description': 'Old Testament history, prophetic literature, and the Synoptic Gospels.',
        'topics': [
            ('Old Testament Foundations', 'old-testament-foundations'),
            ('The Gospels & Early Church', 'gospels-early-church'),
        ],
        'questions': [
            ('Old Testament Foundations', 'What is the first book of the Bible?', ['Exodus', 'Genesis', 'Leviticus', 'Matthew'], 1, 'Genesis is the opening book of the Pentateuch and the Bible.'),
            ('Old Testament Foundations', 'Who led the Israelites out of Egypt?', ['Abraham', 'Joshua', 'Moses', 'David'], 2, 'Moses led the Exodus of Israel from Egypt.'),
            ('The Gospels & Early Church', 'How many disciples did Jesus choose?', ['7', '10', '12', '70'], 2, 'Jesus appointed twelve apostles as recorded in the Gospels.'),
            ('The Gospels & Early Church', 'Where was Jesus born?', ['Nazareth', 'Jerusalem', 'Bethlehem', 'Capernaum'], 2, 'Matthew and Luke record that Jesus was born in Bethlehem.'),
            ('The Gospels & Early Church', 'Who betrayed Jesus?', ['Peter', 'Thomas', 'Judas Iscariot', 'John'], 2, 'Judas Iscariot betrayed Jesus for thirty pieces of silver.'),
        ],
    },
    {
        'catalog_key': 'jupeb-accounting',
        'code': 'ACC',
        'name': 'Accounting',
        'accent_color': '#0369A1',
        'icon': 'calculator',
        'description': 'Double-entry bookkeeping, financial statements, and asset valuation.',
        'topics': [
            ('Bookkeeping & Ledger Principles', 'bookkeeping-ledger-principles'),
            ('Financial Statements & Depreciation', 'financial-statements-depreciation'),
        ],
        'questions': [
            ('Bookkeeping & Ledger Principles', 'The accounting equation is: Assets =', ['Liabilities − Capital', 'Liabilities + Capital', 'Capital − Liabilities', 'Revenue − Expenses'], 1, 'Total Assets equal Liabilities plus Owner’s Capital (Equity).'),
            ('Bookkeeping & Ledger Principles', 'Credit purchases of goods are first recorded in the:', ['Sales day book', 'Purchases day book', 'Cash book', 'Journal proper'], 1, 'Credit purchases of merchandise for resale are entered in the Purchases Day Book.'),
            ('Financial Statements & Depreciation', 'Depreciation is best described as:', ['An increase in asset value', 'The fall in value of a non-current asset over time', 'A cash payment', 'A type of liability'], 1, 'Depreciation allocates the depreciable cost of a non-current asset over its useful life.'),
            ('Bookkeeping & Ledger Principles', 'A trial balance is mainly prepared to:', ['Calculate profit', 'Check the arithmetical accuracy of the ledger', 'Record sales', 'Pay suppliers'], 1, 'A trial balance verifies that total debit balances equal total credit balances.'),
            ('Bookkeeping & Ledger Principles', 'Under double entry, every transaction has:', ['Only a debit entry', 'Only a credit entry', 'Equal debit and credit entries', 'Two credit entries'], 2, 'Every financial transaction produces equal and corresponding debit and credit entries.'),
        ],
    },
    {
        'catalog_key': 'jupeb-business-studies',
        'code': 'BUS',
        'name': 'Business Studies',
        'accent_color': '#B45309',
        'icon': 'briefcase',
        'description': 'Business ownership, commerce, marketing principles, and risk management.',
        'topics': [
            ('Forms of Business & Trade', 'forms-of-business-trade'),
            ('Marketing & Insurance', 'marketing-insurance'),
        ],
        'questions': [
            ('Forms of Business & Trade', 'A business owned and run by one person is a:', ['Partnership', 'Sole proprietorship', 'Cooperative', 'Public company'], 1, 'A sole proprietorship is owned and controlled by a single individual.'),
            ('Forms of Business & Trade', 'The document a buyer sends to order goods is a:', ['Invoice', 'Receipt', 'Purchase order', 'Credit note'], 2, 'A purchase order specifies items, quantities, and agreed prices requested by the buyer.'),
            ('Forms of Business & Trade', 'The main aim of most private businesses is to make:', ['Profit', 'Laws', 'Taxes', 'Loans'], 0, 'Private commercial enterprises primarily operate to generate sustainable profit.'),
            ('Marketing & Insurance', 'The “four Ps” of marketing are Product, Price, Place and:', ['People', 'Promotion', 'Profit', 'Planning'], 1, 'The classic marketing mix comprises Product, Price, Place, and Promotion.'),
            ('Marketing & Insurance', 'The insurance principle requiring full disclosure of facts is:', ['Indemnity', 'Subrogation', 'Utmost good faith', 'Contribution'], 2, 'Uberrimae fidei (utmost good faith) obligates both parties to disclose all material facts.'),
        ],
    },
]

DEFAULT_PLATFORM_SETTINGS = [
    ('free_practice_questions_per_subject', 10, 'commercial', 'Free Practice Question Limit (Per Subject)', 'Maximum questions an unsubscribed student can attempt per subject before needing an IES bundle or subscription.'),
    ('free_timed_attempts_limit', 1, 'commercial', 'Free Timed Assessment Limit', 'Maximum total timed/mock assessments allowed on the Free tier before upgrade is required.'),
    ('weak_area_strong_min', 80, 'analytics', 'Strong Mastery Threshold (%)', 'Minimum accuracy percentage classified as Strong.'),
    ('weak_area_good_min', 65, 'analytics', 'Good Mastery Threshold (%)', 'Minimum accuracy percentage classified as Good.'),
    ('weak_area_needs_improvement_min', 50, 'analytics', 'Needs Improvement Threshold (%)', 'Minimum accuracy percentage before classifying a topic as Weak.'),
    ('weak_area_min_questions', 5, 'analytics', 'Weak Area Minimum Sample Size', 'Minimum attempted questions in a topic before assigning a Weak/Strong mastery label.'),
    ('ai_assistant_enabled', True, 'ai', 'Enable AI Academic Assistant', 'Allow students to query the grounded AI Academic Assistant.'),
    ('ai_daily_message_limit_free', 5, 'ai', 'AI Daily Questions (Free Tier)', 'Maximum AI tutor messages per day for free students.'),
    ('ai_daily_message_limit_paid', 50, 'ai', 'AI Daily Questions (Paid/IES Tier)', 'Maximum AI tutor messages per day for active subscribers.'),
    ('proctoring_phase_enabled', False, 'security', 'Enable Phase 3 AI Exam Proctoring', 'When false, mock exams run without webcam/AI proctoring requirements (PRD Phase 1/2 mode).'),
    ('ies_keypoints_base_url', 'https://iglobalseducationalservices.org', 'commercial', 'IES Keypoints Portal URL', 'Base URL for linking unlocked students to IES JUPEB Keypoints materials.'),
]


def _slugify(value: str) -> str:
    return re.sub(r'[^a-z0-9]+', '-', (value or '').lower()).strip('-') or 'item'


def seed_reference_data(admin_user_id: str | None = None, create_starter_questions: bool = True) -> dict:
    """Idempotently ensure core categories, academic session, settings, packages, and verified JUPEB subjects."""
    # 1. Categories: JUPEB & IJMB (no invented IJMB subjects)
    jupeb = ExamCategory.query.filter_by(code='JUPEB').first()
    if not jupeb:
        jupeb = ExamCategory(
            code='JUPEB',
            name='JUPEB',
            description='Joint Universities Preliminary Examinations Board (A-Level)',
            is_active=True,
            display_order=1,
        )
        db.session.add(jupeb)

    ijmb = ExamCategory.query.filter_by(code='IJMB').first()
    if not ijmb:
        ijmb = ExamCategory(
            code='IJMB',
            name='IJMB',
            description='Interim Joint Matriculation Board (A-Level)',
            is_active=True,
            display_order=2,
        )
        db.session.add(ijmb)
    db.session.flush()

    # 2. Current Academic Session
    session_26 = AcademicSession.query.filter_by(name='2026/2027').first()
    if not session_26:
        session_26 = AcademicSession(
            name='2026/2027',
            start_date=date(2026, 9, 1),
            end_date=date(2027, 8, 31),
            is_current=True,
            is_active=True,
        )
        db.session.add(session_26)
        db.session.flush()

    # 3. Dynamic Platform Settings
    for key, val, cat, label, desc in DEFAULT_PLATFORM_SETTINGS:
        if not PlatformSetting.query.filter_by(key=key).first():
            db.session.add(PlatformSetting(
                key=key,
                value=val,
                category=cat,
                label=label,
                description=desc,
            ))

    # 4. Package Definitions (IES bundle references + safe draft standalone student package)
    packages_seed = [
        {
            'code': 'ies-jupeb-single',
            'name': 'JUPEB Keypoints + iTEST (Subject Bundle)',
            'source': 'ies_bundle',
            'category_id': jupeb.id,
            'price_ngn': 1999,
            'duration_days': 365,
            'academic_session_bound': True,
            'unlock_all_subjects': False,
            'includes_keypoints': True,
            'is_active': True,
            'description': 'Purchased via IES e-Library with personalized JUPEB Keypoints books. Unlocks matching JUPEB subject(s) on iTEST for the academic year.',
            'features': [
                'Topic-based & custom practice in unlocked subject(s)',
                'Timed assessments & simulated mock examinations',
                'Dual score & accuracy analytics with weak-area detection',
                'Synchronized IES JUPEB Keypoints eBook access',
            ],
        },
        {
            'code': 'ies-jupeb-combined',
            'name': 'JUPEB Keypoints Combined + iTEST Full Access',
            'source': 'ies_bundle',
            'category_id': jupeb.id,
            'price_ngn': 4999,
            'duration_days': 365,
            'academic_session_bound': True,
            'unlock_all_subjects': True,
            'includes_keypoints': True,
            'is_active': True,
            'description': 'Combined IES JUPEB Keypoints package activating all included JUPEB subjects and full iTEST assessment access for one academic year.',
            'features': [
                'Full access across all included JUPEB subjects',
                'Unlimited topic drills, timed exams, and mock simulations',
                'Weak-area diagnostics & AI study recommendations',
                'Synchronized expiry across IES Keypoints and iTEST',
            ],
        },
        {
            'code': 'itest-student-annual-draft',
            'name': 'iTEST Standalone Academic Year Pass (Draft)',
            'source': 'itest_direct',
            'category_id': jupeb.id,
            'price_ngn': 1999,
            'duration_days': 365,
            'academic_session_bound': True,
            'unlock_all_subjects': True,
            'includes_keypoints': False,
            'is_active': False,  # Draft until administrator approves & activates
            'description': 'Direct student subscription on iTEST (Draft configuration — activate in Admin > Commerce when approved for live checkout).',
            'features': [
                'Full access to category practice & mock examinations',
                'Performance trends & weak-area recommendations',
                'AI Academic Assistant access',
            ],
        },
    ]
    for pkg_data in packages_seed:
        if not PackageDefinition.query.filter_by(code=pkg_data['code']).first():
            db.session.add(PackageDefinition(**pkg_data))
    db.session.commit()

    # 5. Verified JUPEB Subjects, Topics, Starter Questions & Timed Mock Blueprints
    created_subjects = 0
    for idx, item in enumerate(VERIFIED_JUPEB_CATALOG, start=1):
        subj = Subject.query.filter_by(catalog_key=item['catalog_key']).first()
        if not subj:
            subj = Subject(
                category_id=jupeb.id,
                code=item['code'],
                name=item['name'],
                catalog_key=item['catalog_key'],
                description=item['description'],
                icon=item['icon'],
                accent_color=item['accent_color'],
                is_active=True,
                display_order=idx,
            )
            db.session.add(subj)
            db.session.flush()
            created_subjects += 1

        existing_topics = {t.slug: t for t in Topic.query.filter_by(subject_id=subj.id).all()}
        topic_map = {}
        for t_idx, (t_name, t_slug) in enumerate(item['topics'], start=1):
            topic = existing_topics.get(t_slug)
            if not topic:
                topic = Topic(
                    subject_id=subj.id,
                    academic_session_id=session_26.id,
                    name=t_name,
                    slug=t_slug,
                    syllabus_order=t_idx,
                    is_active=True,
                )
                db.session.add(topic)
                db.session.flush()
            topic_map[t_name] = topic

        if create_starter_questions and Question.query.filter_by(subject_id=subj.id).count() == 0:
            q_objs = []
            for topic_name, q_text, opts_list, correct_idx, explanation in item['questions']:
                opts_json = [
                    {'id': f'opt_{uuid.uuid4().hex[:8]}', 'key': chr(65 + i), 'text': opt_txt}
                    for i, opt_txt in enumerate(opts_list)
                ]
                q = Question(
                    category_id=jupeb.id,
                    academic_session_id=session_26.id,
                    subject_id=subj.id,
                    topic_id=topic_map[topic_name].id,
                    question_text=f'<p>{q_text}</p>',
                    question_type='mcq',
                    options=opts_json,
                    correct_answer=opts_json[correct_idx]['id'],
                    explanation=f'<p>{explanation}</p>',
                    difficulty='medium',
                    source_reference='Verified JUPEB Starter Bank',
                    marks=1,
                    review_status='published',
                    is_placeholder=True,
                    created_by_id=admin_user_id,
                )
                db.session.add(q)
                q_objs.append(q)
            db.session.flush()

            # Create a matching published Mock Assessment for this JUPEB subject
            slug = _slugify(f'jupeb-{subj.name}-mock-1')
            if not Assessment.query.filter_by(slug=slug).first():
                assm = Assessment(
                    title=f'JUPEB {subj.name} — Starter Mock Assessment',
                    slug=slug,
                    assessment_type='mock',
                    category_id=jupeb.id,
                    academic_session_id=session_26.id,
                    subject_id=subj.id,
                    instructions='Answer all questions within the allotted time. Your progress is saved continuously.',
                    duration_minutes=30,
                    total_questions=len(q_objs),
                    randomize_questions=True,
                    randomize_options=True,
                    passing_score_pct=50,
                    allow_retake=True,
                    max_attempts=None,
                    status='published',
                    catalog_key=item['catalog_key'],
                    created_by_id=admin_user_id,
                )
                db.session.add(assm)
                db.session.flush()
                for q_ord, q in enumerate(q_objs, start=1):
                    db.session.add(AssessmentQuestion(
                        assessment_id=assm.id,
                        question_id=q.id,
                        display_order=q_ord,
                    ))
        db.session.commit()

    return {'created_subjects': created_subjects}
