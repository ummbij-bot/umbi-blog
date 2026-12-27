"""발행 기록. 중복 발행 방지의 기준이 되는 파일이라 원자적으로 쓰고, 읽지 못하면 발행하지 않는다.

status
- publishing : 발행 버튼을 누르기 직전에 기록. 이 상태로 남아 있으면 누르는 도중 프로그램이 끊긴 것
- unconfirmed: 눌렀지만 블로그에서 글을 확인하지 못함
- published  : 글 주소까지 확인됨
앞의 두 상태는 '이미 올라갔을 수 있음' 이므로 자동으로 다시 발행하지 않는다.
"""
from __future__ import annotations

import json
import os
import re
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path

from .config import STATE_DIR

HISTORY = STATE_DIR / "history.json"
PENDING = ("publishing", "unconfirmed")


def write_json(path: Path, data) -> None:
    """중간에 꺼져도 반쯤 쓰인 파일이 남지 않게 한다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def load() -> list[dict]:
    if not HISTORY.exists():
        return []
    try:
        return json.loads(HISTORY.read_text(encoding="utf-8"))
    except ValueError as e:
        raise RuntimeError(f"발행 기록이 손상되어 중복 발행을 막을 수 없습니다. 확인하세요: {HISTORY}") from e


def save(hist: list[dict]) -> None:
    write_json(HISTORY, hist)


def find(hist: list[dict], slot_id: str, date: str) -> dict | None:
    return next((h for h in reversed(hist) if h["slot"] == slot_id and h["date"] == date), None)


def same_title(a: str, b: str) -> bool:
    def key(s: str) -> str:
        return re.sub(r"[\s\ufe0e\ufe0f]", "", unicodedata.normalize("NFKC", s))
    return key(a) == key(b)


def reconcile(hist: list[dict], posts, blog_id: str) -> bool:
    """미확인 기록을 공개 글 목록과 대조해, 올라간 것이 확인되면 published 로 바꾼다."""
    changed = False
    for h in hist:
        if h.get("status") not in PENDING:
            continue
        since = datetime.fromisoformat(h["started"]) - timedelta(minutes=5)
        for p in posts:
            if p.added >= since and same_title(p.title, h["title"]):
                h["status"], h["url"] = "published", f"https://blog.naver.com/{blog_id}/{p.log_no}"
                changed = True
                break
    return changed
