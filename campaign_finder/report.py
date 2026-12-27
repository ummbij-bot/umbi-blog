"""브라우저로 여는 목록 페이지."""
from __future__ import annotations

from datetime import date
from html import escape

from .rank import SECTIONS

STYLE = """
:root{color-scheme:light dark;--ink:#1d2733;--sub:#5b6775;--line:#dde3ea;--bg:#f6f8fa;--card:#fff;--link:#0b5cad;--warn:#9a4b00}
@media(prefers-color-scheme:dark){:root{--ink:#e8edf2;--sub:#a3afbc;--line:#33404d;--bg:#141a21;--card:#1c242d;--link:#7db8f5;--warn:#f0a860}}
*{box-sizing:border-box}body{margin:0 auto;max-width:860px;padding:24px 16px 64px;background:var(--bg);color:var(--ink);font:16px/1.6 system-ui,"Apple SD Gothic Neo",sans-serif}
h1{font-size:1.5rem;margin:0}h2{font-size:1.2rem;margin:40px 0 4px}p{margin:4px 0;color:var(--sub)}
ol{list-style:none;margin:12px 0;padding:0}li{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px;margin:8px 0;overflow-wrap:anywhere}
a{color:var(--link);font-weight:600}li p{font-size:.92rem}li .key{color:var(--ink)}.warn{color:var(--warn)}
"""


def _due(deadline: str, today: date) -> str:
    end = date.fromisoformat(deadline)
    left = (end - today).days
    return f"{end.month}월 {end.day}일 마감 ({'오늘' if left == 0 else f'{left}일 남음'})"


def _card(item: dict, today: date) -> str:
    lines = [
        f'<a href="{escape(item["url"])}" target="_blank" rel="noopener noreferrer">{escape(item["title"])}</a>',
        f'<p class="key">{_due(item["deadline"], today)} · 신청 {item["applicants"]:,}명 / 모집 {item["quota"]:,}명'
        f' · 경쟁률 {item["rate"]:.1f}대 1</p>',
    ]
    facts = [item["site"], item["kind"], item.get("category"), item["region"], item["reward"]]
    if item["topic"]:
        facts.insert(0, f"주제: {item['topic']}")
    lines.append(f"<p>{escape(' · '.join(f for f in facts if f))}</p>")
    lines.append(f"<p>제공: {escape(item['offer'] or '원문에서 확인')}</p>")
    conditions = " · ".join(item.get("conditions") or []) or "원문에서 확인"
    lines.append(f"<p>조건: {escape(conditions)}</p>")
    lines += [f'<p class="warn">주의: {escape(note)}</p>' for note in item["notes"]]
    return "<li>" + "".join(lines) + "</li>"


def render(groups: dict[str, list[dict]], today: date, updated: str) -> str:
    body = []
    for key, name, description in SECTIONS:
        cards = "".join(_card(item, today) for item in groups[key])
        body.append(f"<h2>{name} {len(groups[key])}건</h2><p>{description}</p><ol>{cards}</ol>")
    return (
        '<!doctype html><html lang="ko"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">'
        f"<title>체험단 모집 정리</title><style>{STYLE}</style><h1>체험단 모집 정리</h1>"
        f"<p>{escape(updated)} 수집. 블로그 주제에 맞는 것부터, 그 안에서는 경쟁률이 낮은 순서입니다. "
        "제목을 누르면 원문이 열리고, 신청은 원문에서 직접 합니다.</p>" + "".join(body) + "</html>"
    )
