"""Public, non-personal product information shown in the existing OMR design."""
from flask import render_template

PAGES = {
    'about': (
        'About iTEST', 'JUPEB and IJMB exam preparation',
        'iTEST is an independent A-Level preparation platform from IGLOBALS Educational Services (IES), part of IGLOBALS Technology Inc.',
        [
            ('01', 'Who iTEST is for', 'iTEST is built for students preparing for the Joint Universities Preliminary Examinations Board (JUPEB) and Interim Joint Matriculation Board (IJMB) in Nigeria. Select your exam category, academic session and subjects to start practising.', []),
            ('02', 'How study works', 'Practise by subject, topic or custom question set. Timed computer-based mock examinations rehearse real exam pressure, and the results distinguish score across the entire paper from accuracy on attempted questions. Syllabus-topic feedback helps students decide what to revise next.', []),
            ('03', 'IES Keypoints and your account', 'The platform works with IES Keypoints eBooks through your IGLOBALS Central Account. Eligible package holders can use the same account for iTEST and Keypoints. The current price and access conditions are published on our homepage.', []),
            ('04', 'What iTEST is not', 'iTEST is a preparation tool, not the official JUPEB or IJMB examination board. It does not issue qualifications or certify examination results. Mock scores are study indicators, not official results.', []),
        ],
    ),
    'contact': (
        'Contact iTEST', 'Student support',
        'Contact IGLOBALS Educational Services for help with iTEST practice, mock exams, access to your IES Keypoints package, account data and payment questions.',
        [
            ('01', 'Student and account support', 'Email support@iglobalseducationalservices.org. Include the exam category, academic session and a description of the problem. For account or package issues, use the email associated with your IGLOBALS Central Account so the team can identify the correct account.', []),
            ('02', 'Payments and Keypoints access', 'If you have an eligible IES Keypoints purchase but iTEST access has not appeared, sign in with the same account you used for the purchase, then visit Link IES account. If you need assistance, email support with your payment reference; do not send card numbers, passwords, banking PINs or one-time codes.', []),
            ('03', 'Exam and practice questions', 'If an answer or explanation seems wrong, describe the question and subject so the team can review it. For data access, corrections or deletion, contact the same support address or use the controls in My Account. See our Privacy Notice and Help Centre for further information.', []),
        ],
    ),
    'link-ies': (
        'Link your IES Keypoints account', 'IES Keypoints + iTEST',
        'Already bought an eligible IES Keypoints package? Use the same IGLOBALS Central Account to check your iTEST access, without creating a second account or paying again.',
        [
            ('01', 'Sign in with your existing account', 'Continue to IGLOBALS sign-in using the email or phone number associated with your Keypoints purchase. After authentication, iTEST checks your linked entitlement and shows your available package. Personal account and purchase details never appear on this public information page.', []),
            ('02', 'Check your package', 'Once signed in, confirm the account is yours and review the package status. If you used a different email when buying Keypoints, switch to that account. Eligible access is tied to the academic session stated on the purchase receipt.', []),
            ('03', 'Need help?', 'If your package does not appear, contact support@iglobalseducationalservices.org with your account email and payment reference. Never send your password, one-time code, bank PIN or full card details. You can also read the Help Centre for common questions about IES access and iTEST account setup.', []),
        ],
    ),
    'api-docs': (
        'iTEST API Docs', 'Developer reference · read-only public taxonomy',
        'The public iTEST taxonomy endpoint provides reference data for JUPEB and IJMB exam preparation. It does not provide exam question text, answer keys, credentials, student profiles or personal assessment results.',
        [
            ('01', 'Get the current exam taxonomy', 'Send GET https://itest.ng/api/taxonomy/overview with Accept: application/json. This existing public read-only endpoint returns JSON with categories, sessions, subjects and nested topics. Authentication is not required for this one reference endpoint; no writes are supported.', []),
            ('02', 'Response fields', 'categories: active entries with id, code, name and description. sessions: active academic session id, name and is_current flag. subjects: active id, category_id, code, name, catalog_key, description, accent_color and topics. Each topic includes id, name, slug and published_questions (count only). The catalog changes, so use current values rather than assuming an ID or count is permanent.', []),
            ('03', 'Authentication and methods', 'The GET operation is public: no bearer token, cookie, client credential or API key is needed. No request body or query parameter is required. The response carries application/json; successful reads return HTTP 200. A request to an unknown API route returns HTTP 404, and an unsupported request method on the taxonomy operation returns HTTP 405 with an Allow header.', []),
            ('04', 'Errors and retry behavior', 'API route misses, unsupported taxonomy methods and temporary catalog database failures return RFC 9457 application/problem+json with stable code, title, HTTP status, detail and resolution. The taxonomy may return HTTP 503 with Retry-After; avoid retry loops and wait at least the stated seconds before trying again.', []),
            ('05', 'Boundaries', 'Practice, exam sessions, results, student analytics, protected IES books and account actions are authenticated application features, not public developer APIs. Use the student interface for those tasks. The public contract is limited to the documented read-only operation. Contact student support about integration questions rather than attempting to bypass authorization.', []),
        ],
    ),
}


def render_public_info(slug):
    title, eyebrow, subtitle, sections = PAGES[slug]
    context = {}
    if slug == 'api-docs':
        import json
        from app.landing.public_api import CURL_EXAMPLE, EXAMPLE, ERRORS, problem_payload
        context = {
            'curl_example': CURL_EXAMPLE,
            'json_example': json.dumps(EXAMPLE, indent=2, ensure_ascii=False),
            'error_example': json.dumps(problem_payload(404, *ERRORS[404]), indent=2),
        }
    return render_template('omr/info_page.html', slug=slug, page_title=title, eyebrow=eyebrow,
                           subtitle=subtitle, updated='December 2026', sections=sections, **context)
