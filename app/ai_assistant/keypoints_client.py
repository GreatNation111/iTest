"""Private, request-scoped client for IES Keypoints excerpts.

Only the iTEST backend can sign requests. IES independently checks its
authoritative book entitlements for the authenticated ICA subject.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import time
from urllib.parse import urlsplit

import requests
from flask import current_app

from app.ai_assistant.grounding import plain_text, terms


PATH = '/api/internal/itest/keypoints/search'
REQUEST_CONTEXT = b'itest-keypoints-request-v1\nPOST\n' + PATH.encode() + b'\n'
RESPONSE_CONTEXT = b'itest-keypoints-response-v1\n'
OFFICIAL_IES = 'https://iglobalseducationalservices.org'
MAX_RESPONSE_BYTES = 16_384
MAX_PASSAGES = 3
MAX_PASSAGE_CHARS = 750
MAX_TOTAL_CHARS = 2100
MAX_EXAM_KEYS = 4
_KEY_RE = re.compile(r'^(?:jupeb|ijmb)-[a-z0-9-]{1,100}$')
_TOKEN_RE = re.compile(r'[^\W_]+', re.UNICODE)
_DIRECT_EXPORT = re.compile(
    r'\b(?:entire|whole|full|all(?: the)?)\b.{0,45}\b(?:book|chapter|pages?|text|keypoints)\b'
    r'|\b(?:verbatim|word for word|copy out|reproduce|dump|extract|export|download)\b.{0,45}\b(?:book|chapter|pages?|keypoints|text|content)\b',
    re.IGNORECASE,
)


def asks_for_book_export(prompt):
    return bool(_DIRECT_EXPORT.search(prompt or ''))


def _secret():
    cfg = current_app.config
    secret = (cfg.get('IES_KEYPOINTS_AI_SECRET') or '').strip()
    if (not cfg.get('IES_KEYPOINTS_AI_ENABLED') or len(secret) < 32
            or secret in {str(cfg.get(k) or '').strip()
                          for k in ('IGS_WEBHOOK_SECRET', 'ICA_WEBHOOK_RELAY_SECRET', 'ICA_CLIENT_SECRET')}):
        return None
    return secret


def _base_url():
    url = (current_app.config.get('IES_KEYPOINTS_AI_BASE_URL') or OFFICIAL_IES).rstrip('/')
    try:
        parts = urlsplit(url)
        if (parts.scheme != 'https' or parts.hostname not in
                ('iglobalseducationalservices.org', 'www.iglobalseducationalservices.org')
                or parts.username or parts.password or parts.port not in (None, 443)
                or parts.path or parts.query or parts.fragment):
            return None
    except ValueError:
        return None
    return url


def _sign_request(secret, timestamp, nonce, raw):
    prefix = REQUEST_CONTEXT + timestamp.encode() + b'\n' + nonce.encode() + b'\n'
    return hmac.new(secret.encode(), prefix + raw, hashlib.sha256).hexdigest()


def _sign_response(secret, nonce, raw):
    return hmac.new(secret.encode(), RESPONSE_CONTEXT + nonce.encode() + b'\n' + raw,
                    hashlib.sha256).hexdigest()


def _query(prompt):
    # Only academic search terms; never forward the student's name/email,
    # analytics, conversation replies, full chat history or auth token.
    value = re.sub(r'https?://\S+|\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b'
                   r'|\b(?:\+?\d[\d\s().-]{7,}\d)\b', ' ', prompt or '')
    keywords = sorted((x for x in terms(value) if len(x) >= 3 and not x.isdigit()),
                      key=lambda x: (-len(x), x))[:18]
    return ' '.join(keywords)[:500]


def _subject_keys(user, subject):
    if user.role != 'student' or not user.profile or not user.profile.exam_category_id:
        return []
    category_id = user.profile.exam_category_id
    session_id = user.profile.academic_session_id
    selected = [subject] if subject else [
        rs.subject for rs in user.registered_subjects
        if rs.academic_session_id == session_id and rs.subject
    ]
    keys = []
    for s in selected:
        if (not s or not s.is_active or s.category_id != category_id
                or not s.category or not s.category.is_active):
            continue
        key = s.catalog_key or ''
        if _KEY_RE.fullmatch(key) and key not in keys:
            keys.append(key)
    return keys[:MAX_EXAM_KEYS]


def _validated_passages(payload, keys):
    if not isinstance(payload, dict) or payload.get('status') not in (
            'ok', 'no_match', 'no_access', 'quota'):
        return {'status': 'unavailable', 'passages': []}
    status = payload['status']
    if status != 'ok':
        return {'status': status, 'passages': []}
    rows = payload.get('passages')
    if not isinstance(rows, list) or len(rows) > MAX_PASSAGES:
        return {'status': 'unavailable', 'passages': []}
    clean, total = [], 0
    for row in rows:
        if not isinstance(row, dict):
            continue
        book_id, chapter, page = row.get('book_id'), row.get('chapter'), row.get('page')
        if any(type(n) is not int or n <= 0 for n in (book_id, chapter, page)):
            continue
        scopes = row.get('exam_keys')
        if (not isinstance(scopes, list) or not scopes
                or any(not isinstance(k, str) or k not in keys for k in scopes)):
            continue
        if any(not isinstance(row.get(k), str) for k in ('book_title', 'chapter_title', 'excerpt')):
            continue
        excerpt = plain_text(row['excerpt'], MAX_PASSAGE_CHARS)
        excerpt = excerpt[:MAX_TOTAL_CHARS - total]
        book_title = plain_text(row['book_title'], 250)
        chapter_title = plain_text(row['chapter_title'], 250)
        if not excerpt or not book_title or not chapter_title:
            continue
        total += len(excerpt)
        clean.append({
            'book_id': book_id, 'book_title': book_title, 'chapter_title': chapter_title,
            'chapter': chapter, 'page': page, 'excerpt': excerpt,
        })
        if total >= MAX_TOTAL_CHARS:
            break
    return {'status': 'ok' if clean else 'no_match', 'passages': clean}


def retrieve_keypoints(user, prompt, subject=None):
    """Return a bounded verified excerpt result, never persist it in iTEST."""
    secret, base = _secret(), _base_url()
    if not secret or not base:
        return {'status': 'disabled', 'passages': []}
    if user.role != 'student' or not user.ica_sub:
        return {'status': 'no_access', 'passages': []}
    keys = _subject_keys(user, subject)
    query = _query(prompt)
    if not keys or not query:
        return {'status': 'no_match', 'passages': []}
    raw = json.dumps({'ica_sub': user.ica_sub, 'query': query, 'exam_keys': keys},
                     ensure_ascii=False, separators=(',', ':')).encode()
    timestamp, nonce = str(int(time.time())), secrets.token_hex(16)
    headers = {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'X-Keypoints-Timestamp': timestamp,
        'X-Keypoints-Nonce': nonce,
        'X-Keypoints-Signature': _sign_request(secret, timestamp, nonce, raw),
    }
    try:
        with requests.post(base + PATH, data=raw, headers=headers, timeout=(2, 4),
                           allow_redirects=False, stream=True) as response:
            if response.status_code != 200 or 'application/json' not in response.headers.get('Content-Type', ''):
                return {'status': 'unavailable', 'passages': []}
            body = bytearray()
            for block in response.iter_content(4096):
                body.extend(block)
                if len(body) > MAX_RESPONSE_BYTES:
                    return {'status': 'unavailable', 'passages': []}
            sig = response.headers.get('X-Keypoints-Response-Signature', '')
            if not sig or not hmac.compare_digest(sig, _sign_response(secret, nonce, bytes(body))):
                return {'status': 'unavailable', 'passages': []}
            return _validated_passages(json.loads(body), keys)
    except (requests.RequestException, TypeError, ValueError):
        # Authentication failures and private book content never enter logs.
        return {'status': 'unavailable', 'passages': []}


def contains_extended_book_quote(answer, passages):
    """Refuse obvious model regurgitation; permit short technical definitions.
    
    A contiguous sequence of 16+ words copied from a source is not returned;
    the user may open their own authenticated book to read the original.
    """
    answer_words = _TOKEN_RE.findall((answer or '').casefold())
    if len(answer_words) < 16:
        return False
    answer_windows = {tuple(answer_words[i:i + 16]) for i in range(len(answer_words) - 15)}
    for passage in passages:
        source_words = _TOKEN_RE.findall(passage['excerpt'].casefold())
        for i in range(len(source_words) - 15):
            if tuple(source_words[i:i + 16]) in answer_windows:
                return True
    return False


def source_references(passages):
    """Return actual entitled source labels, never the excerpt text."""
    if not passages:
        return ''
    seen, refs = set(), []
    for p in passages:
        key = (p['book_id'], p['chapter'], p['page'])
        if key not in seen:
            seen.add(key)
            book = p['book_title'].replace('[', '').replace(']', '')
            chapter = p['chapter_title'].replace('[', '').replace(']', '')
            refs.append(f"- {book} · {chapter}, chapter {p['chapter']}, page {p['page']} ({OFFICIAL_IES}/reading/{p['book_id']})")
    return '\n\n**Relevant IES Keypoints references:**\n' + '\n'.join(refs)
