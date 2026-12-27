"""네이버 블로그 공개 데이터 조회 (로그인 불필요).

모바일 블로그가 쓰는 공개 JSON 엔드포인트를 사용합니다.
- 카테고리 목록: /api/blogs/{id}/category-list
- 카테고리별 글 목록: /api/blogs/{id}/post-list?categoryNo=N
비공식 엔드포인트라 응답 구조가 바뀌면 이 파일만 고치면 됩니다.
"""
from __future__ import annotations

import html
import json
import re
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone

_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
       "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")


@dataclass
class Post:
    log_no: str
    title: str
    category_no: int
    added: datetime


def _get(blog_id: str, path: str) -> dict:
    req = urllib.request.Request(
        f"https://m.blog.naver.com/api/blogs/{blog_id}{path}",
        headers={"User-Agent": _UA, "Referer": f"https://m.blog.naver.com/{blog_id}"},
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        data = json.loads(r.read().decode("utf-8"))
    if not data.get("isSuccess"):
        raise RuntimeError(f"네이버 응답 실패: {path} → {str(data)[:200]}")
    return data["result"]


def blog_info(blog_id: str) -> dict:
    return _get(blog_id, "")


def categories(blog_id: str) -> list[dict]:
    res = _get(blog_id, "/category-list")
    return [
        {"no": c["categoryNo"], "name": c["categoryName"], "posts": c["postCnt"], "open": c["openYN"]}
        for c in res["mylogCategoryList"]
        if c.get("categoryType") != "D" and not c.get("divisionLine")
    ]


def recent_posts(blog_id: str, category_no: int | None = None, count: int = 30) -> list[Post]:
    # categoryNo=0 이 전체 글. itemCount 는 최대 30 (그 이상은 400 응답).
    q = f"/post-list?categoryNo={category_no or 0}&itemCount={min(count, 30)}&page=1"
    items = _get(blog_id, q).get("items", [])
    out = []
    for p in items:
        title = re.sub(r"<[^>]+>", "", p.get("titleWithInspectMessage") or p.get("title") or "")
        out.append(Post(
            log_no=str(p["logNo"]),
            title=html.unescape(title).strip(),
            category_no=int(p.get("categoryNo") or category_no or 0),
            added=datetime.fromtimestamp(p["addDate"] / 1000, tz=timezone.utc),
        ))
    return out


def next_series_day(titles: list[str], day_regex: str) -> int:
    """'Day 43' 같은 연재 번호의 최댓값 + 1. 없으면 1."""
    days = [int(m.group(1)) for t in titles for m in [re.search(day_regex, t)] if m]
    return max(days) + 1 if days else 1
