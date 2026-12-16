"""Exact Obaishim Studios OMR SVG icons, logo, rotating badge, and SVG line charts."""
import json
import os
from markupsafe import Markup

_ICONS_PATH = os.path.join(os.path.dirname(__file__), 'omr_icons.json')
with open(_ICONS_PATH, encoding='utf-8') as _f:
    ICONS: dict[str, str] = json.load(_f)

ICONS.setdefault('play', '<polygon points="6 3 20 12 6 21 6 3" />')


def omr_icon(name: str, cls: str = '', style: str = '') -> Markup:
    inner = ICONS.get(name) or ICONS.get('circle-help', '')
    if cls and ':' in cls and not style:
        style, cls = cls, ''
    c = f'ico {cls}'.strip()
    st = f' style="{style}"' if style else ''
    return Markup(
        f'<svg class="{c}"{st} xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
        f'fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">{inner}</svg>'
    )


def omr_logo(size: int = 24, night: bool = False) -> Markup:
    n_cls = ' night' if night else ''
    filename = 'itest-2-tick-reverse.svg' if night else 'itest-2-tick-color.svg'
    height_px = max(18, round(size * 1.18))
    return Markup(
        f'<span class="logo{n_cls}" style="display:inline-flex;align-items:center;line-height:1">'
        f'<img src="/static/brand/{filename}" alt="iTEST" style="height:{height_px}px;width:auto;display:block" />'
        f'</span>'
    )


def omr_badge_rot(sz: int = 150, uid: str = 'bc', spin: bool = True) -> Markup:
    bub_s = round(sz * 0.3, 2)
    sp = ' spin' if spin else ''
    return Markup(
        f'<div class="badge-rot{sp}" style="width:{sz}px;height:{sz}px">'
        f'<svg viewBox="0 0 150 150"><defs><path id="{uid}" d="M75,75 m-56,0 a56,56 0 1,1 112,0 a56,56 0 1,1 -112,0"/></defs>'
        f'<text><textPath href="#{uid}">JUPEB \u2726 IJMB \u2726 JUPEB \u2726 IJMB \u2726 </textPath></text></svg>'
        f'<span class="bub on" style="--s:{bub_s:g}px"></span></div>'
    )


def omr_arrow_svg(w: int = 110, rot: int = 0) -> Markup:
    h = round(w * 0.6, 1)
    return Markup(
        f'<svg width="{w}" height="{h:g}" viewBox="0 0 110 66" fill="none" style="transform:rotate({rot}deg)">'
        f'<path d="M4 8c22 2 52 6 72 22 9 7 15 15 18 26" stroke="var(--ink)" stroke-width="2" stroke-linecap="round"/>'
        f'<path d="M84 50l10 7 3-12" stroke="var(--ink)" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>'
    )


def omr_squig_svg() -> Markup:
    return Markup(
        '<svg width="160" height="14" viewBox="0 0 160 14" fill="none">'
        '<path d="M2 8c10-8 18 6 28 0s18-8 28 0 18 6 28 0 18-8 28 0 18 6 28 0 10-4 14-2" '
        'stroke="var(--ink)" stroke-width="2.2" stroke-linecap="round"/></svg>'
    )


def omr_sparkle_svg(s: int = 26, c: str = 'var(--ink)') -> Markup:
    return Markup(
        f'<svg width="{s}" height="{s}" viewBox="0 0 24 24">'
        f'<path d="M12 1c.6 5.6 2.4 8.9 11 11-8.6 2.1-10.4 5.4-11 11-.6-5.6-2.4-8.9-11-11 8.6-2.1 10.4-5.4 11-11Z" fill="{c}"/></svg>'
    )


def omr_line_chart(
    w: int = 600,
    h: int = 200,
    series: list[dict] | None = None,
    labels: list[str] | None = None,
    y_ticks: list[int] | tuple[int, ...] = (0, 25, 50, 75, 100),
    pad: tuple[int, int, int, int] = (12, 18, 26, 34),
    area: bool = True,
    dots: bool = True,
) -> Markup:
    series = series or [{'data': [50, 50]}]
    labels = labels if labels is not None else []
    pt, pr, pb, pl = pad
    iw = w - pl - pr
    ih = h - pt - pb
    first_data = list(series[0].get('data') or [0, 0])
    if len(first_data) < 2:
        first_data = (first_data * 2) if first_data else [0, 0]
    n = len(first_data)

    def x_fn(i: int) -> float:
        return pl + iw * i / max(1, (n - 1))

    def y_fn(v: float) -> float:
        return pt + ih * (1.0 - float(v) / 100.0)

    parts = []
    for t in y_ticks:
        dash = 'stroke-dasharray="2 4"' if t else ''
        parts.append(
            f'<line x1="{pl}" x2="{w - pr}" y1="{y_fn(t):g}" y2="{y_fn(t):g}" stroke="rgba(20,21,18,.07)" {dash}/>'
            f'<text x="{pl - 10}" y="{y_fn(t) + 3.5:g}" text-anchor="end">{t}</text>'
        )
    for i, lbl in enumerate(labels):
        if i < n and lbl != '':
            parts.append(f'<text x="{x_fn(i):g}" y="{h - 6}" text-anchor="middle">{lbl}</text>')

    for si, s in enumerate(series):
        s_data = list(s.get('data') or [0, 0])
        if len(s_data) == 1:
            s_data = s_data * 2
        pts = [(x_fn(i), y_fn(v)) for i, v in enumerate(s_data)]
        d_segs = []
        for i, p in enumerate(pts):
            if i == 0:
                d_segs.append(f'M{p[0]:g},{p[1]:g}')
            else:
                q = pts[i - 1]
                cx = (q[0] + p[0]) / 2.0
                d_segs.append(f'C{cx:g},{q[1]:g} {cx:g},{p[1]:g} {p[0]:g},{p[1]:g}')
        d = ''.join(d_segs)
        if area and si == 0:
            fill = s.get('fill') or 'rgba(200,240,60,.35)'
            parts.append(f'<path d="{d}L{x_fn(len(pts) - 1):g},{y_fn(0):g}L{x_fn(0):g},{y_fn(0):g}Z" fill="{fill}"/>')
        color = s.get('color') or 'var(--ink)'
        width = s.get('width') or 2.25
        dash_attr = f'stroke-dasharray="{s["dash"]}"' if s.get('dash') else ''
        parts.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{width}" {dash_attr} stroke-linecap="round"/>')
        if dots and si == 0 and pts:
            lx, ly = pts[-1]
            parts.append(f'<circle cx="{lx:g}" cy="{ly:g}" r="5.5" fill="var(--shade)" stroke="var(--ink)" stroke-width="2"/>')

    return Markup(f'<svg class="chart" width="{w}" height="{h}" viewBox="0 0 {w} {h}" style="max-width:100%;height:auto">{"".join(parts)}</svg>')
