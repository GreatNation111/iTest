"""Bounded retrieval from the live, published iTEST question bank.

No index needs rebuilding after admin uploads. Text from the database is data,
not instructions. Keypoints resources here are metadata, not full eBook text.
"""
from __future__ import annotations

from html.parser import HTMLParser
import re
import unicodedata
from urllib.parse import urlparse

from sqlalchemy import case, or_

from app.models import ExamCategory, KeypointsResource, Question, Subject, Topic
from app.services.scoring_service import resolve_correct_display


_STOPWORDS = set("""
a an the and or but is are was were be been being as at by for of on in to
what when where which why how with from that this these those have has had
does do did explain about please help give like more into your you they them
then than will would could should make just some very much many also here
there only simple simpler question questions answer answers topic subject
itest tests test jupeb ijmb ies iglobals find study solve calculate state
choose select following correct option options can list tell show me
""".split())


class _PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'):
            self._skip += 1
        if self._skip:
            return
        values = dict(attrs)
        if tag == 'span' and 'ql-formula' in values.get('class', '').split():
            self.parts.append(values.get('data-value', ''))
        elif tag == 'img':
            self.parts.append(values.get('alt') or '[image]')
        elif tag in ('p', 'br', 'li', 'div', 'td', 'th'):
            self.parts.append(' ')
        elif tag == 'sup':
            self.parts.append('^')
        elif tag == 'sub':
            self.parts.append('_')

    def handle_endtag(self, tag):
        if tag in ('script', 'style') and self._skip:
            self._skip -= 1
        if not self._skip and tag in ('p', 'li', 'div', 'td', 'th'):
            self.parts.append(' ')

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def plain_text(value, limit=1800):
    parser = _PlainText()
    parser.feed(str(value or ''))
    parser.close()
    return ' '.join(''.join(parser.parts).split())[:limit]


def terms(value):
    # Unicode words and numbers preserve science vocabulary and formula values.
    tokens = re.findall(r"[^\W_]+", plain_text(value, 4000).casefold(), flags=re.UNICODE)
    return {w for w in tokens if w not in _STOPWORDS and (len(w) > 1 or w.isdigit())}


def _phrase(value):
    return ' '.join(re.findall(r"[^\W]+", plain_text(value, 4000).casefold(), flags=re.UNICODE))


def _canonical_question(value):
    # Unlike a keyword phrase, exact question matching must preserve math
    # operators: x+2 and x-2 are different questions, not equivalent stems.
    text = plain_text(value, 4000).casefold()
    text = text.translate(str.maketrans({'−': '-', '–': '-', '×': '*', '÷': '/', '’': "'"}))
    for old, new in (('²', '^2'), ('³', '^3')):
        text = text.replace(old, new)
    text = unicodedata.normalize('NFKC', text)
    text = re.sub(r'\s*([+*/=^<>-])\s*', r'\1', text)
    return ' '.join(text.split()).rstrip('?.!')


def _active_subjects(category_id=None):
    q = Subject.query.join(ExamCategory).filter(
        Subject.is_active.is_(True), ExamCategory.is_active.is_(True)
    )
    if category_id:
        q = q.filter(Subject.category_id == category_id)
    return q


def infer_focus(prompt, category_id=None, subject=None, topic=None):
    """Infer a single unambiguous subject/topic only from actual active taxonomy."""
    if topic:
        return topic.subject, topic
    subjects = _active_subjects(category_id)
    if subject:
        subjects = subjects.filter(Subject.id == subject.id)
    subject_rows = subjects.order_by(Subject.id).all()
    words = ' ' + _phrase(prompt) + ' '
    if not subject:
        candidates = []
        for s in subject_rows:
            names = {_phrase(s.name)}
            if 'mathematics' in names:
                names.update(('math', 'maths'))
            if any(n and ' ' + n + ' ' in words for n in names):
                candidates.append(s)
        if len(candidates) == 1:
            subject = candidates[0]
    active_ids = [s.id for s in subject_rows]
    if subject:
        active_ids = [subject.id]
    if not active_ids:
        return subject, None
    candidates = Topic.query.filter(
        Topic.subject_id.in_(active_ids), Topic.is_active.is_(True)
    ).order_by(Topic.id).all()
    scored = []
    prompt_terms = terms(prompt)
    for t in candidates:
        t_terms = terms(t.name)
        exact = bool(_phrase(t.name)) and (' ' + _phrase(t.name) + ' ') in words
        shared = t_terms & prompt_terms
        # A single common word in a multi-word topic is not enough to infer it.
        if exact or (len(shared) >= 2 and len(shared) == len(t_terms)):
            scored.append((3 * len(t_terms) + int(exact), t))
    scored.sort(key=lambda entry: (-entry[0], entry[1].id))
    if scored and (len(scored) == 1 or scored[0][0] > scored[1][0]):
        topic = scored[0][1]
        subject = topic.subject
    return subject, topic


def published_question_query(category_id=None, subject_id=None):
    q = Question.query.join(Subject, Question.subject_id == Subject.id).join(
        ExamCategory, Question.category_id == ExamCategory.id
    ).outerjoin(Topic, Question.topic_id == Topic.id).filter(
        Question.review_status == 'published',
        Question.is_placeholder.is_(False),
        Subject.is_active.is_(True), ExamCategory.is_active.is_(True),
        or_(Question.topic_id.is_(None), Topic.is_active.is_(True)),
        Question.category_id == Subject.category_id,
        or_(Question.topic_id.is_(None), Topic.subject_id == Question.subject_id),
    )
    if category_id:
        q = q.filter(Question.category_id == category_id)
    if subject_id:
        q = q.filter(Question.subject_id == subject_id)
    return q


def find_questions(prompt, category_id=None, subject_id=None, topic_id=None,
                   excluded_ids=(), limit=4):
    prompt_terms = terms(prompt)
    if not prompt_terms and not topic_id:
        return []
    q = published_question_query(category_id, subject_id)
    if excluded_ids:
        q = q.filter(~Question.id.in_(excluded_ids))
    # SQL prefilter ranks across the bank; Python re-ranks clean text, avoiding
    # arbitrary first-N matches and short HTML tag coincidences.
    keywords = sorted(prompt_terms, key=lambda s: (-len(s), s))[:12]
    matches = []
    weight = None
    for kw in keywords:
        pattern = f'%{kw}%'
        hit = or_(Question.question_text.ilike(pattern), Question.explanation.ilike(pattern),
                  Topic.name.ilike(pattern))
        matches.append(hit)
        contribution = case((hit, 1), else_=0)
        weight = contribution if weight is None else weight + contribution
    if topic_id:
        hit = Question.topic_id == topic_id
        matches.append(hit)
        contribution = case((hit, 4), else_=0)
        weight = contribution if weight is None else weight + contribution
    candidates = q.filter(or_(*matches)).order_by(weight.desc(), Question.id).limit(120).all()
    prompt_phrase = _canonical_question(prompt)
    scored = []
    for row in candidates:
        text_terms = terms(row.question_text)
        exp_terms = terms(row.explanation)
        topic_terms = terms(row.topic.name) if row.topic else set()
        exact = _canonical_question(row.question_text)
        exact_match = bool(exact and (exact == prompt_phrase or
                          (len(exact) >= 12 and exact in prompt_phrase)))
        score = (5 * len(prompt_terms & text_terms) +
                 3 * len(prompt_terms & topic_terms) +
                 2 * len(prompt_terms & exp_terms) +
                 (8 if topic_id and row.topic_id == topic_id else 0) +
                 (35 if exact_match else 0))
        if score:
            scored.append((score, row))
    scored.sort(key=lambda entry: (-entry[0], entry[1].id))
    return [row for _, row in scored[:limit]]


def is_exact_question(prompt, question):
    phrase = _canonical_question(question.question_text)
    asked = _canonical_question(prompt)
    return bool(phrase and (phrase == asked or
                (len(phrase) >= 12 and phrase in asked)))


def question_record(question):
    """Include the approved answer and explanation, preserving formulas."""
    data = {'question_type': question.question_type, 'options': question.options,
            'correct_answer': question.correct_answer}
    record = {
        'id': str(question.id),
        'subject': question.subject.name,
        'topic': question.topic.name if question.topic else None,
        'question': plain_text(question.question_text, 1600),
        'options': [{'key': str(opt.get('key') or ''), 'text': plain_text(opt.get('text'), 450)}
                    for opt in (question.options or []) if isinstance(opt, dict)],
        'answer': plain_text(resolve_correct_display(data), 500),
        'explanation': plain_text(question.explanation, 2400),
    }
    if question.exam_year:
        record['exam_year'] = question.exam_year
    if question.source_reference:
        record['source_reference'] = plain_text(question.source_reference, 300)
    if question.image_url or any(isinstance(opt, dict) and opt.get('image_url')
                                 for opt in question.options or []):
        record['image_not_provided_to_text_model'] = True
    return record


def relevant_keypoints(prompt, category_id=None, subject_id=None, topic_id=None, limit=4):
    q = KeypointsResource.query.join(Subject, KeypointsResource.subject_id == Subject.id).join(ExamCategory, KeypointsResource.category_id == ExamCategory.id).filter(
        KeypointsResource.is_active.is_(True), Subject.is_active.is_(True), ExamCategory.is_active.is_(True),
        KeypointsResource.category_id == Subject.category_id,
    )
    if category_id:
        q = q.filter(KeypointsResource.category_id == category_id)
    if subject_id:
        q = q.filter(KeypointsResource.subject_id == subject_id)
    rows = q.order_by(KeypointsResource.id).all()
    prompt_terms = terms(prompt)
    relevant = []
    for k in rows:
        if k.topic_id and (not k.topic or not k.topic.is_active or k.topic.subject_id != k.subject_id):
            continue
        if topic_id and k.topic_id not in (None, topic_id):
            continue
        overlap = len(prompt_terms & terms(f'{k.title} {k.description or ""}'))
        score = overlap + (5 if topic_id and k.topic_id == topic_id else 0)
        if subject_id and not k.topic_id:
            score += 1
        if score:
            url = k.external_url or ''
            url = url if urlparse(url).scheme in ('https', 'http') else ''
            relevant.append((score, k.id, {
                'title': plain_text(k.title, 250),
                'description': plain_text(k.description, 700),
                'url': url,
                'type': k.resource_type,
            }))
    relevant.sort(key=lambda item: (-item[0], item[1]))
    return [item[2] for item in relevant[:limit]]
