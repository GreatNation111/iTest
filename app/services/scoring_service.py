"""Objective scoring engine and attempt finalization service (PRD 4.8)."""
import re
from datetime import datetime, date, timedelta
from typing import Any

from app.extensions import db
from app.models import AssessmentAttempt, ExamScore, StudentProfile, StudentResponse


def _normalize_text(val: Any) -> str:
    if val is None:
        return ''
    return re.sub(r'\s+', ' ', str(val)).strip().lower()


def _parse_float(val: Any) -> float | None:
    if val is None:
        return None
    cleaned = str(val).strip().replace(',', '')
    # Extract leading/trailing numeric value if unit text is attached, e.g. "9.8 m/s2" -> 9.8
    m = re.match(r'^([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)', cleaned)
    if not m:
        return None
    try:
        return float(m.group(1))
    except (TypeError, ValueError):
        return None


def resolve_option_text(question: dict, raw_answer: Any) -> str:
    if raw_answer is None or str(raw_answer).strip() == '':
        return ''
    qtype = (question.get('question_type') or 'mcq').lower()
    if qtype == 'true_false':
        norm = _normalize_text(raw_answer)
        if norm in ('true', 't', 'yes', '1'):
            return 'True'
        if norm in ('false', 'f', 'no', '0'):
            return 'False'
    if qtype in ('fill_gap', 'numerical'):
        return str(raw_answer).strip()

    target = _normalize_text(raw_answer)
    for opt in (question.get('options') or []):
        opt_id = _normalize_text(opt.get('id'))
        opt_key = _normalize_text(opt.get('key'))
        if target in (opt_id, opt_key) and target != '':
            return str(opt.get('text') or raw_answer).strip()
    return str(raw_answer).strip()


def resolve_correct_display(question: dict) -> str:
    qtype = (question.get('question_type') or 'mcq').lower()
    correct = question.get('correct_answer') or ''
    if qtype == 'fill_gap':
        parts = [p.strip() for p in str(correct).split('|') if p.strip()]
        return ' / '.join(parts) if parts else str(correct)
    if qtype == 'numerical':
        return str(correct).strip()
    if qtype == 'true_false':
        return 'True' if _normalize_text(correct) in ('true', 't', '1') else 'False'
    return resolve_option_text(question, correct)


def grade_response(question: dict, raw_answer: Any) -> tuple[bool, bool]:
    """Evaluate one objective question.

    Returns (is_attempted, is_correct).
    """
    if raw_answer is None or str(raw_answer).strip() == '':
        return False, False

    qtype = (question.get('question_type') or 'mcq').lower()
    correct_raw = question.get('correct_answer')

    if qtype == 'mcq':
        ans_norm = _normalize_text(raw_answer)
        corr_norm = _normalize_text(correct_raw)
        if ans_norm == corr_norm and corr_norm != '':
            return True, True
        # Also allow matching by option key ('A') if correct_answer is option id or vice versa
        for opt in (question.get('options') or []):
            oid = _normalize_text(opt.get('id'))
            okey = _normalize_text(opt.get('key'))
            if ans_norm in (oid, okey) and corr_norm in (oid, okey) and corr_norm != '':
                return True, True
        return True, False

    if qtype == 'true_false':
        def _tf(v):
            n = _normalize_text(v)
            if n in ('true', 't', 'yes', '1', 'opt_true'):
                return 'true'
            if n in ('false', 'f', 'no', '0', 'opt_false'):
                return 'false'
            return n
        return True, _tf(raw_answer) == _tf(correct_raw)

    if qtype == 'fill_gap':
        student_norm = _normalize_text(raw_answer)
        accepted = [_normalize_text(p) for p in str(correct_raw or '').split('|') if _normalize_text(p)]
        return True, student_norm in accepted

    if qtype == 'numerical':
        student_num = _parse_float(raw_answer)
        target_num = _parse_float(correct_raw)
        if student_num is None or target_num is None:
            return True, _normalize_text(raw_answer) == _normalize_text(correct_raw)
        tol = float(question.get('numeric_tolerance') or 0.001)
        return True, abs(student_num - target_num) <= tol

    # Unsupported fallback
    return True, _normalize_text(raw_answer) == _normalize_text(correct_raw)


def compute_attempt_metrics(questions_snapshot: list, question_order: list, answers_map: dict) -> dict:
    """Compute dual PRD 4.8 metrics:
    - score_pct: (score_earned / total_marks) * 100
    - accuracy_pct: (correct_count / attempted_count) * 100 (or 0.0 if 0 attempted)
    """
    by_id = {str(q.get('id') or q.get('_id')): q for q in (questions_snapshot or [])}
    order = [str(qid) for qid in (question_order or [])] or list(by_id.keys())

    total_questions = 0
    attempted_count = 0
    correct_count = 0
    incorrect_count = 0
    unanswered_count = 0
    score_earned = 0.0
    total_marks = 0.0
    item_results = []

    for qid in order:
        q = by_id.get(qid)
        if not q:
            continue
        total_questions += 1
        marks = float(q.get('marks', 1) or 1)
        total_marks += marks

        ans_entry = answers_map.get(qid)
        raw_val = ans_entry.get('value') if isinstance(ans_entry, dict) else ans_entry
        if raw_val is None and isinstance(ans_entry, dict):
            raw_val = ans_entry.get('selected_option')

        is_attempted, is_correct = grade_response(q, raw_val)
        if not is_attempted:
            unanswered_count += 1
            marks_awarded = 0.0
        elif is_correct:
            attempted_count += 1
            correct_count += 1
            marks_awarded = marks
            score_earned += marks
        else:
            attempted_count += 1
            incorrect_count += 1
            marks_awarded = 0.0

        item_results.append({
            'question_id': qid,
            'subject_id': q.get('subject_id'),
            'topic_id': q.get('topic_id'),
            'difficulty': q.get('difficulty') or 'medium',
            'student_answer': '' if raw_val is None else str(raw_val),
            'is_attempted': is_attempted,
            'is_correct': is_correct,
            'marks_awarded': marks_awarded,
            'marks_possible': marks,
        })

    score_pct = round((score_earned / total_marks) * 100, 2) if total_marks > 0 else 0.0
    accuracy_pct = round((correct_count / attempted_count) * 100, 2) if attempted_count > 0 else 0.0

    return {
        'total_questions': total_questions,
        'attempted_count': attempted_count,
        'correct_count': correct_count,
        'incorrect_count': incorrect_count,
        'unanswered_count': unanswered_count,
        'score_earned': round(score_earned, 2),
        'total_marks': round(total_marks, 2),
        'score_pct': score_pct,
        'accuracy_pct': accuracy_pct,
        'items': item_results,
    }


def _update_study_streak(user_id: str):
    profile = StudentProfile.query.filter_by(user_id=user_id).first()
    if not profile:
        return
    today = date.today()
    if profile.last_practice_date == today:
        return
    if profile.last_practice_date == today - timedelta(days=1):
        profile.study_streak_days = (profile.study_streak_days or 0) + 1
    else:
        profile.study_streak_days = 1
    profile.last_practice_date = today


def finalize_attempt(attempt: AssessmentAttempt, draft_answers: dict | None = None,
                     flagged_questions: list | None = None, reason: str = 'submitted') -> AssessmentAttempt:
    """Grade and finalize an AssessmentAttempt atomically in PostgreSQL."""
    if attempt.status in ('submitted', 'timed_out'):
        return attempt

    if draft_answers is not None:
        attempt.draft_answers = draft_answers
    if flagged_questions is not None:
        attempt.flagged_questions = list(dict.fromkeys(str(q) for q in flagged_questions))

    metrics = compute_attempt_metrics(
        attempt.question_snapshot or [],
        attempt.question_order or [],
        attempt.draft_answers or {},
    )

    now = datetime.utcnow()
    started = attempt.started_at
    if started and started.tzinfo is not None:
        started = started.replace(tzinfo=None)
    elapsed = int(max(0, (now - started).total_seconds())) if started else 0
    if attempt.deadline:
        deadline = attempt.deadline.replace(tzinfo=None) if attempt.deadline.tzinfo else attempt.deadline
        max_secs = int(max(0, (deadline - started).total_seconds())) if started else elapsed
        elapsed = min(elapsed, max_secs)

    pass_mark = 50.0
    if attempt.assessment and attempt.assessment.passing_score_pct is not None:
        pass_mark = float(attempt.assessment.passing_score_pct)

    attempt.status = 'timed_out' if reason == 'timeout' else 'submitted'
    attempt.submitted_at = now
    attempt.time_spent_secs = elapsed
    attempt.total_questions = metrics['total_questions']
    attempt.attempted_count = metrics['attempted_count']
    attempt.correct_count = metrics['correct_count']
    attempt.incorrect_count = metrics['incorrect_count']
    attempt.unanswered_count = metrics['unanswered_count']
    attempt.score_earned = metrics['score_earned']
    attempt.total_marks = metrics['total_marks']
    attempt.score_pct = metrics['score_pct']
    attempt.accuracy_pct = metrics['accuracy_pct']
    attempt.passed = (metrics['score_pct'] >= pass_mark) if attempt.mode in ('timed', 'mock') else None

    # Replace any existing response rows idempotently
    StudentResponse.query.filter_by(attempt_id=attempt.id).delete()
    for item in metrics['items']:
        db.session.add(StudentResponse(
            attempt_id=attempt.id,
            user_id=attempt.user_id,
            question_id=item['question_id'],
            subject_id=item['subject_id'] or attempt.subject_id,
            topic_id=item['topic_id'],
            difficulty=item['difficulty'],
            mode=attempt.mode,
            student_answer=item['student_answer'],
            is_attempted=item['is_attempted'],
            is_correct=item['is_correct'],
            marks_awarded=item['marks_awarded'],
            marks_possible=item['marks_possible'],
            answered_at=now,
        ))

    # Compatibility mirror to legacy exam_scores for timed/mock attempts
    if attempt.mode in ('timed', 'mock'):
        existing_score = ExamScore.query.filter_by(session_id=attempt.id).first()
        if not existing_score:
            subj_name = attempt.subject.name if attempt.subject else 'General'
            db.session.add(ExamScore(
                session_id=attempt.id,
                exam_id=attempt.assessment_id or attempt.id,
                student_id=attempt.user_id,
                subject_tag_id=str(attempt.subject_id) if attempt.subject_id else None,
                subject_tag_name=subj_name,
                exam_title=attempt.title,
                attempt_number=attempt.attempt_number,
                score=metrics['score_earned'],
                total_marks=metrics['total_marks'],
                score_percent=metrics['score_pct'],
                passed=bool(attempt.passed),
                time_spent_secs=elapsed,
                total_questions=metrics['total_questions'],
                correct_count=metrics['correct_count'],
                incorrect_count=metrics['incorrect_count'],
                unanswered_count=metrics['unanswered_count'],
                is_graded=True,
                results_published=True,
                submitted_at=now,
            ))

    _update_study_streak(attempt.user_id)
    db.session.commit()
    return attempt
