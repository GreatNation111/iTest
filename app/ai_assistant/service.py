"""Grounded AI Academic Assistant service (PRD 4.12)."""
from datetime import datetime
import requests
from flask import current_app

from app.extensions import db
from app.models import AIConversation, AssessmentAttempt, KeypointsResource, Question, Subject, Topic
from app.services.analytics_service import get_student_analytics
from app.services.config_service import get_bool_setting, get_int_setting
from app.services.entitlement_service import get_student_entitlement_summary
from app.services.scoring_service import resolve_correct_display


def _today_usage_count(user_id: str) -> int:
    start_of_day = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    return AIConversation.query.filter(
        AIConversation.user_id == user_id,
        AIConversation.created_at >= start_of_day,
    ).count()


def ask_academic_assistant(user, prompt: str, subject_id: int | None = None,
                           topic_id: int | None = None, question_id: str | None = None) -> dict:
    if not get_bool_setting('ai_assistant_enabled', True):
        raise PermissionError('The AI Academic Assistant is currently disabled by an administrator.')

    summary = get_student_entitlement_summary(user)
    daily_limit = get_int_setting(
        'ai_daily_message_limit_paid' if summary['has_any_active'] else 'ai_daily_message_limit_free',
        50 if summary['has_any_active'] else 5,
    )
    used_today = _today_usage_count(user.id)
    if user.role == 'student' and used_today >= daily_limit:
        raise PermissionError(f'Daily AI tutor limit reached ({daily_limit} questions/day). Check back tomorrow or upgrade your plan.')

    # Safety check: never reveal answer key for an active in-progress timed/mock session
    if question_id:
        active_attempt = AssessmentAttempt.query.filter_by(user_id=user.id, status='in_progress').all()
        for att in active_attempt:
            if att.mode in ('timed', 'mock') and question_id in (att.question_order or []):
                raise PermissionError('AI Tutor hints are paused for questions in an active timed or mock examination.')

    analytics = get_student_analytics(user)
    subject = db.session.get(Subject, subject_id) if subject_id else None
    topic = db.session.get(Topic, topic_id) if topic_id else None
    question = db.session.get(Question, question_id) if question_id else None

    if question and not subject:
        subject = question.subject
    if question and not topic:
        topic = question.topic

    kp_q = KeypointsResource.query.filter_by(is_active=True)
    if topic:
        kp_q = kp_q.filter((KeypointsResource.topic_id == topic.id) | (KeypointsResource.subject_id == topic.subject_id))
    elif subject:
        kp_q = kp_q.filter_by(subject_id=subject.id)
    kp_refs = kp_q.limit(3).all()

    weak_summary = ', '.join(
        f"{w['topic_name']} ({w['accuracy_pct']}%)" for w in analytics['weak_areas'][:4]
    ) or 'None identified yet'

    category_code = (
        user.profile.exam_category.code
        if (user.profile and user.profile.exam_category)
        else 'JUPEB / IJMB'
    )

    system_prompt = (
        "You are the iTEST AI Academic Assistant for Nigerian A-Level (JUPEB/IJMB) students.\n"
        "STRICT SAFEGUARDS:\n"
        "1. Ground explanations strictly in established A-Level curriculum concepts and the verified context provided.\n"
        "2. Never fabricate exam answer keys or pretend to guess an unverified answer.\n"
        "3. Explicitly state uncertainty if a question falls outside verified context.\n"
        "4. Keep explanations clear, step-by-step, and encouraging.\n\n"
        f"Student Category: {category_code}\n"
        f"Subject: {subject.name if subject else 'General'}\n"
        f"Topic: {topic.name if topic else 'General'}\n"
        f"Student Overall Accuracy: {analytics['overall_accuracy_pct']}%\n"
        f"Identified Weak Areas: {weak_summary}\n"
    )
    if question and question.review_status == 'published':
        system_prompt += (
            f"Verified Question: {question.question_text}\n"
            f"Verified Correct Answer: {resolve_correct_display({'question_type': question.question_type, 'options': question.options, 'correct_answer': question.correct_answer})}\n"
            f"Verified Explanation: {question.explanation}\n"
        )
    if kp_refs:
        system_prompt += "Relevant IES Keypoints Materials:\n" + "\n".join(
            f"- {k.title}: {k.description or k.external_url}" for k in kp_refs
        )

    gemini_key = current_app.config.get('GEMINI_API_KEY')
    openai_key = current_app.config.get('OPENAI_API_KEY')
    answer_text = None
    provider = 'grounded-study-engine'
    tokens_used = 0

    if gemini_key:
        try:
            model = current_app.config.get('AI_MODEL') or 'gemini-2.0-flash'
            resp = requests.post(
                f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gemini_key}',
                json={
                    'systemInstruction': {'parts': [{'text': system_prompt}]},
                    'contents': [{'role': 'user', 'parts': [{'text': prompt}]}],
                },
                timeout=20,
            )
            if resp.ok:
                payload = resp.json()
                cands = payload.get('candidates') or []
                if cands:
                    answer_text = cands[0]['content']['parts'][0]['text']
                    provider = 'gemini'
                    tokens_used = (payload.get('usageMetadata') or {}).get('totalTokenCount', 0)
        except Exception:
            answer_text = None

    if not answer_text and openai_key:
        try:
            model = current_app.config.get('AI_MODEL') or 'gpt-4o-mini'
            resp = requests.post(
                'https://api.openai.com/v1/chat/completions',
                headers={'Authorization': f'Bearer {openai_key}'},
                json={
                    'model': model,
                    'messages': [
                        {'role': 'system', 'content': system_prompt},
                        {'role': 'user', 'content': prompt},
                    ],
                    'temperature': 0.3,
                },
                timeout=20,
            )
            if resp.ok:
                payload = resp.json()
                answer_text = payload['choices'][0]['message']['content']
                provider = 'openai'
                tokens_used = (payload.get('usage') or {}).get('total_tokens', 0)
        except Exception:
            answer_text = None

    if not answer_text:
        # Verified deterministic study response grounded in stored explanation & analytics
        parts = []
        if question and question.explanation:
            parts.append(f"**Verified Concept Breakdown:**\n{question.explanation}")
            ans_disp = resolve_correct_display({
                'question_type': question.question_type,
                'options': question.options,
                'correct_answer': question.correct_answer,
            })
            parts.append(f"**Verified Answer:** {ans_disp}")
        elif subject and topic:
            parts.append(f"**Study Guidance for {subject.name} — {topic.name} ({category_code}):**\nBreak this topic down into core definitions, standard formulas/laws, and worked past-question patterns.")
        else:
            parts.append(f"**Personalized {category_code} Study Plan:**\nYour current overall accuracy across attempted questions is **{analytics['overall_accuracy_pct']}%**.")

        if analytics['weak_areas']:
            top_weak = analytics['weak_areas'][:3]
            bullet = '\n'.join(f"- **{w['subject_name']} — {w['topic_name']}** ({w['accuracy_pct']}%): {w['recommendation']}" for w in top_weak)
            parts.append(f"**Priority Revision Topics:**\n{bullet}")
        else:
            parts.append("**Next Step:** Complete at least 5 practice questions in a topic so iTEST can pinpoint your strongest and weakest syllabus areas.")

        if kp_refs:
            kp_lines = '\n'.join(f"- {k.title}" + (f" ({k.external_url})" if k.external_url else '') for k in kp_refs)
            parts.append(f"**Recommended IES Keypoints Reading:**\n{kp_lines}")

        answer_text = '\n\n'.join(parts)

    convo = AIConversation(
        user_id=user.id,
        subject_id=subject.id if subject else None,
        topic_id=topic.id if topic else None,
        question_id=question.id if question else None,
        prompt=prompt[:2000],
        response=answer_text,
        provider=provider,
        tokens_used=tokens_used,
    )
    db.session.add(convo)
    db.session.commit()

    return {
        'reply': answer_text,
        'provider': provider,
        'remaining_today': max(0, daily_limit - used_today - 1) if user.role == 'student' else None,
        'recommendations': analytics['recommendations'],
    }
