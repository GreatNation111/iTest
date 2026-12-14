# iTEST 2.0 API Reference

## Authentication & User Profile
- `GET /auth/login` — Redirects to ICA OAuth 2.0 + PKCE login.
- `GET /auth/callback` — Exchanges authorization code, creates/claims `User`, links pending `Entitlement`s.
- `GET|POST /auth/logout` — Clears session cookie.
- `GET /api/users/me` — Returns authenticated user profile, category, session, and registered subjects.
- `PUT /api/users/me/academic` — Updates student category, academic session, registered subjects, phone, target score.
- `GET /api/users/me/notifications` / `POST /api/users/me/notifications/read-all`

## Taxonomy, Practice & CBT Sessions
- `GET /api/taxonomy/overview` — Public active categories, academic sessions, subjects, and published topic counts.
- `POST /api/practice/start` — Launches Practice Mode (`topic`, `subject`, `custom`, or `retry_attempt_id`). Enforces published-only questions and free-tier quotas.
- `GET /api/assessments` — Lists published timed & mock assessments with unlock flags.
- `POST /api/sessions/start` — Starts/resumes a Timed or Mock assessment. **Never returns `correct_answer` or `explanation` in payload.**
- `PUT /api/sessions/<attempt_id>/sync` — Auto-saves `answers` & `flagged_questions`; returns `time_remaining_seconds`.
- `POST /api/sessions/<attempt_id>/flag-question` — Toggles flag-for-review state on a question.
- `POST /api/sessions/<attempt_id>/submit` — Finalizes and grades atomically (computes `score_pct`, `accuracy_pct`, `StudentResponse` rows).
- `POST /api/sessions/<attempt_id>/proctor/event` — Logs Phase 3 reviewable proctoring events (when enabled).

## Analytics, AI Tutor & Webhooks
- `GET /api/analytics/me` — Overall, subject, weak-area, and difficulty analytics.
- `POST /api/ai/ask` / `GET /api/ai/history` — Grounded AI Academic Assistant.
- `POST /api/webhooks/igs/exam-access` — HMAC-SHA256 IES e-library entitlement sync.
- `POST /billing/webhook` — HMAC-SHA512 ICA Paystack relay webhook.
