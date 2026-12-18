"""슬롯 1개 = 글 1편의 전체 파이프라인."""
from __future__ import annotations

import fcntl
import json
import logging
import time
from contextlib import contextmanager
from pathlib import Path

from . import ai, composer, naver_reader, overlay
from .config import OUTPUT_DIR, STATE_DIR

log = logging.getLogger("egolite")
HISTORY = STATE_DIR / "history.json"


def _history() -> list[dict]:
    return json.loads(HISTORY.read_text(encoding="utf-8")) if HISTORY.exists() else []


def _save_history(h: list[dict]) -> None:
    HISTORY.write_text(json.dumps(h, ensure_ascii=False, indent=2), encoding="utf-8")


@contextmanager
def _lock():
    """브라우저 프로필은 동시에 하나만 열 수 있으므로 실행을 직렬화."""
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with open(STATE_DIR / "run.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def generate(cfg, slot: dict, out_dir: Path) -> tuple[dict, list[dict]]:
    today = cfg.now()
    blog = cfg.blog_id

    # 1) 실제 블로그 데이터로 중복 회피·연재 번호 계산
    cat_posts = naver_reader.recent_posts(blog, slot["category_no"], 30)
    all_posts = naver_reader.recent_posts(blog, None, 30)
    hist = _history()
    titles = [p.title for p in cat_posts] + [p.title for p in all_posts] + [h["title"] for h in hist[-60:]]
    titles = list(dict.fromkeys(titles))
    series_day = None
    if slot.get("series"):
        own = [p.title for p in cat_posts] + [h["title"] for h in hist if h["slot"] == slot["id"]]
        series_day = naver_reader.next_series_day(own, slot["series"]["day_regex"])
        log.info("연재 다음 회차: Day %d", series_day)

    # 2) 웹검색 리서치 → 3) 원고
    log.info("[%s] 리서치 중...", slot["id"])
    research = ai.research(cfg, slot, titles, today, series_day)
    (out_dir / "research.json").write_text(json.dumps(research, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("주제: %s (근거 %d건)", research["topic"], len(research["facts"]))

    post = ai.write_post(cfg, slot, research, today, series_day)
    n = composer.body_char_count(post)
    if n < int(cfg.post.get("min_chars", 2500)) * 0.85:
        log.warning("본문 %d자로 짧음 → 1회 재작성", n)
        post = ai.write_post(cfg, slot, research, today, series_day)
        n = composer.body_char_count(post)
    log.info("제목: %s (%d자)", post["title"], n)

    # 4) 이미지: 글자 없이 생성 → 5) 한글은 마지막에 폰트로 합성
    images: dict[str, Path] = {}
    brand = f"움비의 독립로그 · blog.naver.com/{blog}"
    raw = ai.generate_image(
        cfg, scene=_thumb_scene(post, slot), style=slot["image_style"], size="1024x1024",
        composition="Main subject in the lower 55% of the frame. Top 40% is calm, softly blurred background "
                    "with no objects, reserved for a headline. Bottom 15% simple and darker.")
    (out_dir / "thumbnail_raw.png").write_bytes(raw)
    p = out_dir / "01_thumbnail.png"
    p.write_bytes(overlay.compose_thumbnail(raw, post["thumbnail"], brand))
    images["thumbnail"] = p

    limit = int(cfg.post.get("body_images", 2))
    for i, s in enumerate(post["sections"]):
        if not s.get("image") or limit <= 0:
            continue
        raw = ai.generate_image(
            cfg, scene=s["image"]["scene"], style=slot["image_style"], size="1536x1024",
            composition="Subject placed center-right. Lower-left corner kept simple for a small label.")
        (out_dir / f"section{i}_raw.png").write_bytes(raw)
        p = out_dir / f"{i + 2:02d}_section{i}.png"
        p.write_bytes(overlay.compose_body_image(raw, s["image"]["label"]))
        images[f"section-{i}"] = p
        limit -= 1

    blocks = composer.build_blocks(post, images)
    (out_dir / "post.json").write_text(json.dumps(post, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "blocks.json").write_text(json.dumps(blocks, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "preview.html").write_text(composer.preview_html(post, blocks, slot["category_name"]), encoding="utf-8")
    return post, blocks


def _thumb_scene(post: dict, slot: dict) -> str:
    first_img = next((s["image"]["scene"] for s in post["sections"] if s.get("image")), "")
    return (f"Blog cover photo about: {post['topic']}. Audience: {slot['audience']}. "
            f"{first_img}")


def run_slot(cfg, slot_id: str, dry_run: bool = False, no_upload: bool = False, force: bool = False) -> dict:
    from . import uploader  # playwright 는 업로드할 때만 로드

    slot = cfg.slot(slot_id)
    today = cfg.now()
    hist = _history()
    if not force and any(h["slot"] == slot_id and h["date"] == today.strftime("%Y-%m-%d") and h.get("url")
                         for h in hist):
        log.info("[%s] 오늘 이미 발행됨 → 건너뜀 (--force 로 강제)", slot_id)
        return {}

    out_dir = OUTPUT_DIR / today.strftime("%Y-%m-%d") / slot_id
    out_dir.mkdir(parents=True, exist_ok=True)

    with _lock():
        if (out_dir / "blocks.json").exists() and not force:
            log.info("이미 생성된 원고 재사용: %s", out_dir)   # 업로드만 실패했던 경우 재시도 비용 절약
            post = json.loads((out_dir / "post.json").read_text(encoding="utf-8"))
            blocks = json.loads((out_dir / "blocks.json").read_text(encoding="utf-8"))
        else:
            post, blocks = generate(cfg, slot, out_dir)

        if no_upload:
            log.info("원고만 생성 완료: %s", out_dir / "preview.html")
            return {"dir": str(out_dir), "title": post["title"]}

        url = uploader.publish(cfg, slot, post, blocks, out_dir, do_publish=cfg.post.get("publish", True) and not dry_run)
        if dry_run:
            return {"dir": str(out_dir), "title": post["title"], "dry_run": True}
        if not url:  # 공개 목록에서 제목으로 재확인
            time.sleep(10)
            for p in naver_reader.recent_posts(cfg.blog_id, slot["category_no"], 5):
                if p.title.strip() == post["title"].strip():
                    url = f"https://blog.naver.com/{cfg.blog_id}/{p.log_no}"
        rec = {"date": today.strftime("%Y-%m-%d"), "time": today.strftime("%H:%M"), "slot": slot_id,
               "category": slot["category_name"], "title": post["title"], "topic": post.get("topic"),
               "url": url, "dir": str(out_dir)}
        hist.append(rec)
        _save_history(hist)
        log.info("✅ 발행 완료: %s", url or "(URL 확인 실패 — 블로그에서 직접 확인)")
        return rec
