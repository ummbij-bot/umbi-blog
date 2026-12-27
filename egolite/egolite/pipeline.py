"""슬롯 1개 = 글 1편의 전체 파이프라인."""
from __future__ import annotations

import fcntl
import json
import logging
import time
from contextlib import contextmanager
from pathlib import Path

from . import ai, composer, history, naver_reader, overlay
from .config import OUTPUT_DIR, STATE_DIR

log = logging.getLogger("egolite")
MAX_DRAFTS = 3   # 검사에 걸리면 이유를 알려주고 다시 쓰게 하는 횟수 (첫 원고 포함)


class UnconfirmedPublish(RuntimeError):
    """발행 버튼은 눌렀지만 글이 올라갔는지 모르는 상태."""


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
    hist = history.load()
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
    history.write_json(out_dir / "research.json", research)
    log.info("주제: %s (근거 %d건)", research["topic"], len(research["facts"]))

    problems: list[str] = []
    for attempt in range(1, MAX_DRAFTS + 1):
        post = ai.write_post(cfg, slot, research, today, series_day, problems)
        problems = ai.check(slot, post, research, titles, today, series_day)
        n = composer.body_char_count(post)
        short = n < int(cfg.post.get("min_chars", 2500)) * 0.85
        if not problems and not (short and attempt < MAX_DRAFTS):
            break
        history.write_json(out_dir / f"rejected-{attempt}.json", {"problems": problems, "post": post})
        for p in problems:
            log.warning("원고 반려 %d/%d: %s", attempt, MAX_DRAFTS, p)
        if short:
            log.warning("본문 %d자로 짧음", n)
            problems = [*problems, f"본문이 {n}자로 짧음"]
    else:
        raise RuntimeError(f"원고가 검사를 통과하지 못해 발행을 중단합니다: {'; '.join(problems[:5])}")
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
    (out_dir / "preview.html").write_text(composer.preview_html(post, blocks, slot["category_name"]), encoding="utf-8")
    history.write_json(out_dir / "post.json", post)
    history.write_json(out_dir / "blocks.json", blocks)   # 마지막에 쓴다: 이 파일이 있으면 원고가 완성된 것
    return post, blocks


def _thumb_scene(post: dict, slot: dict) -> str:
    first_img = next((s["image"]["scene"] for s in post["sections"] if s.get("image")), "")
    return (f"Blog cover photo about: {post['topic']}. Audience: {slot['audience']}. "
            f"{first_img}")


def _guard(cfg, hist: list[dict], slot_id: str, date: str) -> bool:
    """오늘 이 슬롯을 이미 발행했으면 True. 발행 여부를 모르면 예외."""
    if any(h.get("status") in history.PENDING for h in hist):
        if history.reconcile(hist, naver_reader.recent_posts(cfg.blog_id, None, 30), cfg.blog_id):
            history.save(hist)
    rec = history.find(hist, slot_id, date)
    if rec and rec.get("status") in history.PENDING:
        raise UnconfirmedPublish(
            f"앞선 실행에서 '{rec['title']}' 발행 여부를 확인하지 못해 다시 발행하지 않습니다. 블로그를 확인한 뒤 "
            f"`python -m egolite resolve --slot {slot_id} --published` 또는 `--not-published` 를 실행하세요.")
    return rec is not None


def _find_url(cfg, rec: dict, tries: int = 4, wait: float = 10) -> str | None:
    """공개 글 목록에서 방금 발행한 글을 찾는다."""
    for _ in range(tries):
        time.sleep(wait)
        try:
            history.reconcile([rec], naver_reader.recent_posts(cfg.blog_id, None, 30), cfg.blog_id)
        except Exception as e:
            log.warning("공개 글 목록 확인 실패: %s", e)
        if rec["status"] == "published":
            return rec["url"]
    return None


def resolve(cfg, slot_id: str, published: bool) -> dict:
    """사용자가 블로그를 직접 보고 미확인 기록을 정리한다."""
    with _lock():
        hist = history.load()
        rec = next((h for h in reversed(hist) if h["slot"] == slot_id and h.get("status") in history.PENDING), None)
        if not rec:
            raise SystemExit(f"[{slot_id}] 확인이 필요한 기록이 없습니다.")
        if published:
            rec["status"] = "published"
        else:
            hist.remove(rec)
        history.save(hist)
        return rec


def run_slot(cfg, slot_id: str, dry_run: bool = False, no_upload: bool = False, force: bool = False) -> dict:
    slot = cfg.slot(slot_id)
    do_publish = bool(cfg.post.get("publish", True)) and not dry_run and not no_upload

    with _lock():
        # 날짜와 기록은 락을 잡은 뒤에 읽는다: 기다리는 동안 다른 실행이 발행했을 수 있다.
        today = cfg.now()
        date = today.strftime("%Y-%m-%d")
        if not force and _guard(cfg, history.load(), slot_id, date):
            log.info("[%s] 오늘 이미 발행됨 → 건너뜀 (--force 로 강제)", slot_id)
            return {}

        out_dir = OUTPUT_DIR / date / slot_id
        out_dir.mkdir(parents=True, exist_ok=True)
        if (out_dir / "blocks.json").exists() and not force:
            log.info("이미 생성된 원고 재사용: %s", out_dir)   # 업로드만 실패했던 경우 재시도 비용 절약
            post = json.loads((out_dir / "post.json").read_text(encoding="utf-8"))
            blocks = json.loads((out_dir / "blocks.json").read_text(encoding="utf-8"))
            if do_publish and any(history.same_title(p.title, post["title"])
                                  for p in naver_reader.recent_posts(cfg.blog_id, None, 30)):
                log.info("[%s] 같은 제목의 글이 이미 블로그에 있음 → 건너뜀: %s", slot_id, post["title"])
                return {}
        else:
            (out_dir / "blocks.json").unlink(missing_ok=True)
            post, blocks = generate(cfg, slot, out_dir)

        if no_upload:
            log.info("원고만 생성 완료: %s", out_dir / "preview.html")
            return {"dir": str(out_dir), "title": post["title"]}

        from . import uploader  # playwright 는 업로드할 때만 로드

        if not do_publish:
            uploader.publish(cfg, slot, post, blocks, out_dir, do_publish=False)
            return {"dir": str(out_dir), "title": post["title"], "dry_run": True}

        rec = {"date": date, "time": today.strftime("%H:%M"), "slot": slot_id, "status": "publishing",
               "category": slot["category_name"], "title": post["title"], "topic": post.get("topic"),
               "url": None, "dir": str(out_dir)}

        def before_confirm() -> None:
            """발행 버튼을 누르기 직전. 여기서 기록에 실패하면 버튼을 누르지 않는다."""
            rec["started"] = cfg.now().isoformat()
            history.save([*history.load(), rec])

        def update() -> None:
            history.save([rec if h.get("started") == rec["started"] else h for h in history.load()])

        try:
            rec["url"] = uploader.publish(cfg, slot, post, blocks, out_dir, before_confirm=before_confirm)
        except Exception:
            if "started" not in rec:
                raise                      # 버튼을 누르기 전 실패: 올라간 글이 없으므로 다시 실행해도 안전
            log.exception("[%s] 발행 버튼을 누른 뒤 오류", slot_id)
        if rec["url"]:
            rec["status"] = "published"
        elif not _find_url(cfg, rec):
            rec["status"] = "unconfirmed"
        update()
        if rec["status"] != "published":
            raise UnconfirmedPublish(
                f"발행 버튼을 눌렀지만 글을 확인하지 못했습니다: '{post['title']}'. 블로그를 확인한 뒤 "
                f"`python -m egolite resolve --slot {slot_id} --published` 또는 `--not-published` 를 실행하세요.")
        log.info("✅ 발행 완료: %s", rec["url"])
        return rec
