"""HTML sanitization and active-exam payload scrubbing helpers."""
from html import escape
from html.parser import HTMLParser
from urllib.parse import urlparse

ALLOWED_TAGS = {
    'p', 'br', 'strong', 'b', 'em', 'i', 'u', 's', 'sub', 'sup',
    'ul', 'ol', 'li', 'blockquote', 'code', 'pre', 'span', 'img',
    'table', 'thead', 'tbody', 'tr', 'th', 'td', 'div', 'h3', 'h4',
}
VOID_TAGS = {'br', 'img'}
STRIP_CONTENT_TAGS = {'script', 'style', 'iframe', 'object', 'embed', 'svg', 'math'}


def _is_safe_url(url: str) -> bool:
    url = (url or '').strip()
    if not url:
        return False
    if url.startswith('/') and not url.startswith('//'):
        return True
    parsed = urlparse(url)
    return parsed.scheme in ('http', 'https')


class _SafeHTMLParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.out = []
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in STRIP_CONTENT_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth > 0 or tag not in ALLOWED_TAGS:
            return

        safe_attrs = []
        attr_map = {k.lower(): (v or '') for k, v in attrs}

        if tag == 'span':
            classes = [c for c in attr_map.get('class', '').split() if c == 'ql-formula']
            if classes:
                safe_attrs.append(('class', ' '.join(classes)))
            if 'data-value' in attr_map:
                safe_attrs.append(('data-value', attr_map['data-value']))
        elif tag == 'img':
            src = attr_map.get('src', '')
            if not _is_safe_url(src):
                return
            safe_attrs.append(('src', src))
            if attr_map.get('alt'):
                safe_attrs.append(('alt', attr_map['alt']))
        elif tag in ('td', 'th'):
            for span_attr in ('colspan', 'rowspan'):
                val = attr_map.get(span_attr, '')
                if val.isdigit():
                    safe_attrs.append((span_attr, val))

        attr_str = ''.join(f' {k}="{escape(v, quote=True)}"' for k, v in safe_attrs)
        if tag in VOID_TAGS:
            self.out.append(f'<{tag}{attr_str}>')
        else:
            self.out.append(f'<{tag}{attr_str}>')

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in STRIP_CONTENT_TAGS:
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return
        if self._skip_depth > 0 or tag not in ALLOWED_TAGS or tag in VOID_TAGS:
            return
        self.out.append(f'</{tag}>')

    def handle_data(self, data):
        if self._skip_depth == 0:
            self.out.append(escape(data))

    def handle_entityref(self, name):
        if self._skip_depth == 0:
            self.out.append(f'&{name};')

    def handle_charref(self, name):
        if self._skip_depth == 0:
            self.out.append(f'&#{name};')


def sanitize_rich_html(raw_html: str) -> str:
    """Strip unsafe tags, scripts, event handlers, and javascript: URIs while
    preserving Quill rich-text formatting and KaTeX .ql-formula spans."""
    if not raw_html:
        return ''
    parser = _SafeHTMLParser()
    parser.feed(str(raw_html))
    parser.close()
    return ''.join(parser.out)


def sanitize_questions_for_client(question_snapshot: list) -> list:
    """Remove correct_answer, explanation, numeric_tolerance, and option
    is_correct flags before returning active CBT/practice payloads to the client."""
    clean = []
    for q in (question_snapshot or []):
        opts = []
        for opt in (q.get('options') or []):
            opts.append({
                'id': opt.get('id') or opt.get('key'),
                'key': opt.get('key') or opt.get('id'),
                'text': opt.get('text', ''),
                'image_url': opt.get('image_url') or '',
            })
        clean.append({
            '_id': str(q.get('_id') or q.get('id') or ''),
            'id': str(q.get('id') or q.get('_id') or ''),
            'text': q.get('text') or q.get('question_text') or '',
            'question_type': q.get('question_type', 'mcq'),
            'options': opts,
            'marks': float(q.get('marks', 1) or 1),
            'image_url': q.get('image_url') or '',
            'topic_name': q.get('topic_name') or '',
            'difficulty': q.get('difficulty') or 'medium',
        })
    return clean
