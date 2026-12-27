"""링블(ringble.co.kr) 목록과 상세 페이지 해석."""
from __future__ import annotations

import html
import re
from datetime import date, timedelta

BASE = "https://www.ringble.co.kr"
SITE = "링블"
MAX_PAGES = 20


class LayoutChanged(Exception):
    """페이지 구조가 바뀌어 읽을 수 없는 경우."""


def assemble(page: str) -> str:
    """늦게 도착한 조각(`S:x`)을 원래 자리(`P:x`, `B:x`)에 끼워 넣는다.

    링블은 React 스트리밍을 써서 일부 카드의 내용이 문서 뒤쪽에 따로 들어 있다.
    """
    parts = dict(re.findall(r'<div hidden id="S:([^"]+)">(.*?)</div><script>', page, re.S))

    def fill(text: str, depth: int = 0) -> str:
        if depth > 20:
            return text
        return re.sub(
            r'<template id="[PB]:([^"]+)"></template>',
            lambda m: fill(parts.get(m[1], ""), depth + 1),
            text,
        )

    return fill(re.sub(r'<div hidden id="S:[^"]+">.*?</div><script>', "<script>", page, flags=re.S))


def _text(fragment: str) -> str:
    fragment = re.sub(r"<!--.*?-->", "", fragment, flags=re.S)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def _find(pattern: str, text: str) -> str:
    match = re.search(pattern, text, re.S)
    return _text(match[1]) if match else ""


def parse_list(page: str, today: date) -> list[dict]:
    cards = re.findall(r'<a class="rn-k" href="(/campaign/\d+)">(.*?)</a>', assemble(page), re.S)
    items = []
    for path, card in cards:
        title = _find(r"<h3[^>]*>(.*?)</h3>", card)
        kind = _find(r'class="rn-kind"[^>]*>(.*?)</span>', card)
        due = _find(r'class="rn-due[^"]*"[^>]*>(.*?)</b>', card)
        counts = re.search(r"신청 ([\d,]+) ?/ ?([\d,]+) ?명", _find(r'class="rn-got"[^>]*>(.*?)</span>', card))
        days = 0 if due == "오늘 마감" else None
        if match := re.fullmatch(r"(\d+)일 남음", due):
            days = int(match[1])
        if not (title and kind and counts) or days is None:
            raise LayoutChanged(f"카드를 읽지 못함: {path} (제목={title!r}, 마감={due!r})")
        region = re.search(r"\[([가-힣]+/[^\]]+)\]", title)
        items.append(
            {
                "url": BASE + path,
                "site": SITE,
                "title": title,
                "kind": kind,
                "media": _find(r'class="rn-media[^"]*"[^>]*>(.*?)</span>', card),
                "region": region[1] if region else ("" if kind == "방문" else "전국(온라인·배송)"),
                "offer": _find(r'<p class="rn-o"[^>]*>(.*?)</p>', card),
                "reward": " · ".join(
                    f"{name} {_text(value)}"
                    for name, value in re.findall(
                        r'<span title="([^"]+)">\s*<i[^>]*>.*?</i>(.*?)</span>', card, re.S
                    )
                ),
                "deadline": (today + timedelta(days=days)).isoformat(),
                "applicants": int(counts[1].replace(",", "")),
                "quota": int(counts[2].replace(",", "")),
            }
        )
    return items


def parse_detail(page: str) -> dict:
    page = re.sub(r"<script.*?</script>", "<script>", page, flags=re.S)
    page = re.sub(r"<svg.*?</svg>", "", assemble(page), flags=re.S)
    head, sep, body = page.partition("<h1")
    if not sep:
        raise LayoutChanged("상세 페이지에서 제목을 찾지 못함")
    # 제목 바로 위 배지: 블로그 | 제품 | 디지털·가전 | 20차
    badges = [_text(b) for b in re.findall(r'<span class="inline-flex h-\[22px\][^"]*">(.*?)</span>', head, re.S)]
    extra = [b for b in badges[2:] if b and not re.fullmatch(r"\d+차", b)]
    body = body.split("비슷한 캠페인")[0]

    conditions = []
    for label in ("리뷰어 발표", "리뷰 등록 기간"):
        if value := _find(rf"<dt[^>]*>{label}</dt><dd[^>]*>(.*?)</dd>", body):
            conditions.append(f"{label} {value}")
    for label in ("제목 키워드", "본문 키워드", "사진", "동영상", "글자 수", "별점"):
        # 구매평 모집은 쇼핑몰 후기와 블로그 글의 조건이 따로 있어 같은 항목이 두 번 나온다.
        values = re.findall(rf"<span>{label}(?:<!-- --> \([^<]*\))?</span><b[^>]*>(.*?)</b>", body, re.S)
        if values:
            conditions.append(f"{label} " + " / ".join(dict.fromkeys(_text(v) for v in values)))
    lines = (_text(part) for part in re.split(r"</?(?:p|li|div|br|dd|ol|ul)\b[^>]*>", body))
    limits = [line for line in dict.fromkeys(lines) if re.search(r"만 ?신청 ?가능", line)]
    return {"category": extra[0] if extra else "", "conditions": conditions, "limits": limits}


def collect(get, today: date) -> list[dict]:
    """모집 중인 전체 목록. `get`은 경로를 받아 HTML을 돌려주는 함수."""
    found: dict[str, dict] = {}
    for number in range(1, MAX_PAGES + 1):
        items = parse_list(get(f"/list/closing?page={number}" if number > 1 else "/list/closing"), today)
        fresh = [item for item in items if item["url"] not in found]
        if not fresh:  # 마지막 쪽을 넘으면 마지막 쪽이 다시 나온다.
            break
        found.update((item["url"], item) for item in fresh)
    if not found:
        raise LayoutChanged("목록에서 모집을 하나도 찾지 못함")
    return list(found.values())
