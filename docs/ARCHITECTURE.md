# iTEST 2.0 System Architecture & Database Design

**Product:** iTEST (A-Level Examination Preparation & Assessment Platform)  
**Parent:** IGLOBALS Technology Inc. / IGLOBALS Educational Services (IES)  
**Stack:** Python 3.12 · Flask 3.0 · Neon Serverless PostgreSQL · SQLAlchemy · ICA OAuth 2.0 + PKCE · Vercel Serverless

---

## 1. Architectural Overview

```
Browser (Desktop / Tablet / Mobile Dock)
   │  HTTPS + Signed Session Cookie + CSRF Token
   ▼
Flask Monolith (run.py -> app.create_app) [Vercel @vercel/python]
   ├── Auth & RBAC (app/auth/) ──────────► iGlobals Central Auth (ICA OAuth2 + PKCE)
   ├── Assessments & CBT (app/assessments/, app/sessions/)
   ├── Objective Scoring & Weak-Area Engine (app/services/scoring_service.py, analytics_service.py)
   ├── Dynamic Commercial & Entitlements (app/services/config_service.py, entitlement_service.py)
   ├── IES Webhook & Paystack Relay (app/api/webhooks.py, app/billing/routes.py)
   ├── Grounded AI Tutor (app/ai_assistant/)
   └── Internal Operations & Content Studio (app/admin/)
   │
   ▼
Neon PostgreSQL (Single Authoritative Database)
```

---

## 2. Consolidated PostgreSQL Schema & Relationships

### Academic & Content Hierarchy
- `exam_categories` (`JUPEB`, `IJMB`, extensible) `1 ──< subjects`
- `academic_sessions` (`2026/2027`, `is_current`)
- `subjects` (`catalog_key` links to IES e-library) `1 ──< topics` `1 ──< subtopics`
- `questions`: Belongs to `category_id`, `subject_id`, optional `topic_id`/`subtopic_id`/`academic_session_id`. Supports `mcq`, `true_false`, `fill_gap`, `numerical`. Enforces `review_status` (`draft | under_review | approved | published | archived`).
- `assessments` (`timed | mock`) `1 ──< assessment_questions >── 1 questions`
- `keypoints_resources`: Links IES eBook/chapter URLs to `subject_id` and `topic_id`.

### Student Activity & Analytics
- `users` (`student | content_admin | platform_admin`, linked via `ica_sub`)
- `student_profiles` (`1:1` with `users`, stores `exam_category_id`, `academic_session_id`, `target_score_pct`, `study_streak_days`)
- `student_subjects` (`M:N` registered subjects per academic session)
- `assessment_attempts`: Stores `mode` (`practice | timed | mock`), authoritative server `deadline`, `question_snapshot` (server-side only), `draft_answers`, `flagged_questions`, `score_pct`, `accuracy_pct`, `proctoring_summary`, and `review_outcome`.
- `student_responses`: Normalized per-question response rows (`attempt_id`, `user_id`, `question_id`, `subject_id`, `topic_id`, `is_attempted`, `is_correct`) enabling fast SQL `GROUP BY` topic analytics and weak-area detection.

### Commercial, Entitlements & Operations
- `platform_settings`: Dynamic JSON key/value configuration (free-tier limits, weak-area thresholds, AI quotas, proctoring phase flag, IES URL).
- `package_definitions`: Dynamic IES bundles and direct iTEST student plans (`is_active` controls checkout availability).
- `entitlements`: Active/expired/revoked access grants keyed by `user_id` AND lowercased `email` (allowing pre-signup IES purchases to bind automatically on first ICA login).
- `payments`, `webhook_events`, `oauth_states`, `ai_conversations`, `proctoring_events`, `notifications`, `audit_logs`.
- Legacy tables preserved non-destructively: `exam_scores`, `national_rankings`, `subscription_plans`.
