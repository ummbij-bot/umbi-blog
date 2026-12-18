"""원고(JSON) → 에디터 입력 블록 목록 + 미리보기 HTML.

블록 순서대로 에디터에 넣는다: 텍스트(HTML 붙여넣기 또는 타이핑) ↔ 이미지(파일 업로드).
"""
from __future__ import annotations

import html
from pathlib import Path


def _p(text: str, bold: bool = False, size: str | None = None) -> str:
    t = html.escape(text)
    if bold:
        t = f"<b>{t}</b>"
    if size:
        t = f'<span style="font-size:{size}">{t}</span>'
    return f"<p>{t}</p>"


def _table(tbl: dict) -> str:
    head = "".join(f"<th><b>{html.escape(h)}</b></th>" for h in tbl["headers"])
    rows = "".join("<tr>" + "".join(f"<td>{html.escape(c)}</td>" for c in r) + "</tr>" for r in tbl["rows"])
    return f'<table border="1"><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table>'


def build_blocks(post: dict, images: dict[str, Path]) -> list[dict]:
    """images: {'thumbnail': path, 'section-0': path, ...}"""
    blocks: list[dict] = []

    def text(html_parts: list[str], plain_parts: list[str]):
        if html_parts:
            blocks.append({"type": "text", "html": "".join(html_parts), "plain": "\n".join(plain_parts)})

    if "thumbnail" in images:
        blocks.append({"type": "image", "path": str(images["thumbnail"])})

    text([_p(x) for x in post["intro"]] + ["<p><br></p>"], post["intro"] + [""])

    for i, s in enumerate(post["sections"]):
        h, pl = [_p(s["heading"], bold=True, size="19px")], [s["heading"]]
        for para in s["paragraphs"]:
            h.append(_p(para)); pl.append(para)
        if s.get("table"):
            h.append(_table(s["table"]))
            pl.append(" | ".join(s["table"]["headers"]))
            pl += [" | ".join(r) for r in s["table"]["rows"]]
        for b in s["bullets"]:
            h.append(_p(f"✔ {b}")); pl.append(f"✔ {b}")
        h.append("<p><br></p>"); pl.append("")
        text(h, pl)
        key = f"section-{i}"
        if key in images:
            blocks.append({"type": "image", "path": str(images[key])})

    h, pl = [_p("📝 마무리하며", bold=True, size="19px")], ["📝 마무리하며"]
    for c in post["closing"]:
        h.append(_p(c)); pl.append(c)
    h.append("<p><br></p>"); pl.append("")
    if post.get("sources"):
        h.append(_p("🔗 참고 자료 (공식 출처)", bold=True)); pl.append("🔗 참고 자료 (공식 출처)")
        for s in post["sources"][:8]:
            h.append(f'<p>· <a href="{html.escape(s["url"])}">{html.escape(s["title"])}</a></p>')
            pl.append(f"· {s['title']} {s['url']}")
        h.append(_p("※ 정책·금액은 변경될 수 있으니 신청 전 공고문을 꼭 확인하세요.")); pl.append(
            "※ 정책·금액은 변경될 수 있으니 신청 전 공고문을 꼭 확인하세요.")
        h.append("<p><br></p>"); pl.append("")
    tags = " ".join("#" + t.lstrip("#").replace(" ", "") for t in post["hashtags"])
    h += [_p("🏷️ 태그"), _p(tags)]; pl += ["🏷️ 태그", tags]
    text(h, pl)
    return blocks


def body_char_count(post: dict) -> int:
    parts = list(post["intro"]) + list(post["closing"])
    for s in post["sections"]:
        parts += [s["heading"], *s["paragraphs"], *s["bullets"]]
        if s.get("table"):
            parts += s["table"]["headers"] + [c for r in s["table"]["rows"] for c in r]
    return sum(len(p) for p in parts)


def preview_html(post: dict, blocks: list[dict], category: str) -> str:
    body = []
    for b in blocks:
        if b["type"] == "image":
            body.append(f'<img src="{Path(b["path"]).name}" style="max-width:100%;border-radius:8px;margin:12px 0">')
        else:
            body.append(b["html"])
    return f"""<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8">
<title>{html.escape(post['title'])}</title>
<style>body{{max-width:720px;margin:40px auto;font-family:-apple-system,'Pretendard',sans-serif;line-height:1.8;color:#222;padding:0 16px}}
table{{border-collapse:collapse;width:100%;margin:12px 0}}td,th{{border:1px solid #ccc;padding:8px;font-size:14px}}th{{background:#f4f4f4}}
.cat{{color:#03c75a;font-weight:700}}</style></head><body>
<div class="cat">{html.escape(category)}</div><h1>{html.escape(post['title'])}</h1>
{''.join(body)}</body></html>"""
