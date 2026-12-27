import json
import plistlib
import stat
from datetime import datetime, timedelta, timezone

import pytest

from conftest import FACTS, make_post
from egolite import ai, composer, config, history, naver_reader, overlay, pipeline, scheduler, uploader

URL = "https://blog.naver.com/umbis_/224000000009"


@pytest.fixture
def calls(cfg, blog, monkeypatch):
    """생성과 업로드를 대역으로 바꾸고 업로드 호출을 기록한다."""
    seen = []

    def generate(cfg, slot, out_dir):
        post = make_post(title=f"[{slot['tag']}] 글 {len(seen)}")
        history.write_json(out_dir / "post.json", post)
        history.write_json(out_dir / "blocks.json", [])
        return post, []

    def publish(cfg, slot, post, blocks, out_dir, do_publish=True, before_confirm=None):
        seen.append((slot["id"], do_publish))
        if do_publish:
            before_confirm()
            return URL

    monkeypatch.setattr(pipeline, "generate", generate)
    monkeypatch.setattr(uploader, "publish", publish)
    return seen


def test_same_slot_published_once_a_day(cfg, calls):
    assert pipeline.run_slot(cfg, "policy")["url"] == URL
    assert pipeline.run_slot(cfg, "policy") == {}
    pipeline.run_slot(cfg, "senior")
    assert calls == [("policy", True), ("senior", True)]
    assert [h["status"] for h in history.load()] == ["published"] * 2


def test_dry_run_and_publish_false_are_not_recorded(cfg, calls):
    pipeline.run_slot(cfg, "policy", dry_run=True)
    cfg.raw["post"]["publish"] = False
    pipeline.run_slot(cfg, "policy")
    assert calls == [("policy", False)] * 2
    assert history.load() == []


def test_failure_before_click_can_be_retried(cfg, calls, monkeypatch):
    ok = uploader.publish
    monkeypatch.setattr(uploader, "publish", lambda *a, **k: (_ for _ in ()).throw(uploader.UploadError("에디터")))
    with pytest.raises(uploader.UploadError):
        pipeline.run_slot(cfg, "policy")
    assert history.load() == []
    monkeypatch.setattr(uploader, "publish", ok)
    assert pipeline.run_slot(cfg, "policy")["url"] == URL


@pytest.mark.parametrize("outcome", ["no_url", "crash"])
def test_unknown_result_is_never_republished(cfg, calls, monkeypatch, outcome):
    def publish(*a, before_confirm=None, **k):
        calls.append("click")
        before_confirm()
        if outcome == "crash":
            raise uploader.UploadError("창이 닫힘")

    monkeypatch.setattr(uploader, "publish", publish)
    for _ in range(3):
        with pytest.raises(pipeline.UnconfirmedPublish):
            pipeline.run_slot(cfg, "policy")
    assert calls == ["click"]
    assert history.load()[0]["status"] == "unconfirmed"


def test_unknown_result_found_in_public_list(cfg, calls, blog, monkeypatch):
    def publish(cfg, slot, post, *a, before_confirm=None, **k):
        before_confirm()
        blog.add(post["title"])

    monkeypatch.setattr(uploader, "publish", publish)
    rec = pipeline.run_slot(cfg, "policy")
    assert rec["status"] == "published" and rec["url"].endswith("/224000000001")


def test_process_killed_while_clicking(cfg, calls, blog, monkeypatch):
    def killed(*a, before_confirm=None, **k):
        before_confirm()
        raise KeyboardInterrupt

    monkeypatch.setattr(uploader, "publish", killed)
    with pytest.raises(KeyboardInterrupt):
        pipeline.run_slot(cfg, "policy")
    assert history.load()[0]["status"] == "publishing"
    with pytest.raises(pipeline.UnconfirmedPublish):
        pipeline.run_slot(cfg, "policy")
    blog.add(history.load()[0]["title"])          # 나중에 글이 보이면 발행된 것으로 정리
    assert pipeline.run_slot(cfg, "policy") == {}
    assert history.load()[0]["status"] == "published"


def test_old_post_with_same_title_is_not_a_match():
    now = datetime.now(timezone.utc)
    h = [{"title": "a", "status": "unconfirmed", "started": now.isoformat()}]
    assert not history.reconcile(h, [naver_reader.Post("1", "a", 1, now - timedelta(days=1))], "umbis_")


def test_resolve(cfg, calls, monkeypatch):
    ok = uploader.publish
    monkeypatch.setattr(uploader, "publish", lambda *a, before_confirm=None, **k: before_confirm())
    with pytest.raises(pipeline.UnconfirmedPublish):
        pipeline.run_slot(cfg, "policy")
    pipeline.resolve(cfg, "policy", published=False)
    monkeypatch.setattr(uploader, "publish", ok)
    assert pipeline.run_slot(cfg, "policy")["url"] == URL
    with pytest.raises(SystemExit):
        pipeline.resolve(cfg, "policy", published=True)


def test_lost_history_does_not_repost_same_draft(cfg, calls, blog):
    rec = pipeline.run_slot(cfg, "policy")
    blog.add(rec["title"])
    history.HISTORY.unlink()
    assert pipeline.run_slot(cfg, "policy") == {}
    assert len(calls) == 1


def test_corrupt_history_stops(cfg, calls):
    history.save([])
    history.HISTORY.write_text("[{", encoding="utf-8")
    with pytest.raises(RuntimeError, match="손상"):
        pipeline.run_slot(cfg, "policy")
    assert calls == []


def test_history_read_after_lock(cfg, calls, monkeypatch):
    """락을 기다리는 동안 다른 실행이 발행했으면 건너뛰고, 그 기록도 지우지 않는다."""
    real = pipeline._lock

    def lock_after_other_run():
        history.save([{"slot": "policy", "date": cfg.now().strftime("%Y-%m-%d"), "status": "published",
                       "title": "t", "url": URL, "started": cfg.now().isoformat()}])
        return real()

    monkeypatch.setattr(pipeline, "_lock", lock_after_other_run)
    assert pipeline.run_slot(cfg, "policy") == {}
    assert calls == [] and len(history.load()) == 1


# ───────────── 원고 생성 (OpenAI 만 대역) ─────────────

@pytest.fixture
def writer(blog, monkeypatch, tmp_path):
    drafts, feedback = [], []

    def write(cfg, slot, research, today, day, problems=None):
        feedback.append(list(problems or []))
        return drafts.pop(0)

    monkeypatch.setattr(ai, "research", lambda *a: {"topic": "t", "facts": FACTS, "citations": []})
    monkeypatch.setattr(ai, "write_post", write)
    monkeypatch.setattr(ai, "generate_image", lambda *a, **k: b"png")
    monkeypatch.setattr(overlay, "compose_thumbnail", lambda *a: b"png")
    monkeypatch.setattr(overlay, "compose_body_image", lambda *a: b"png")
    return drafts, feedback, tmp_path


def test_unsourced_draft_is_rewritten_with_reasons(cfg, writer):
    drafts, feedback, out = writer
    cfg.raw["post"]["min_chars"] = 10
    drafts += [make_post(intro=["월 99만 원"]), make_post()]
    _, blocks = pipeline.generate(cfg, cfg.slot("policy"), out)
    assert "99만 원" in feedback[1][0]
    assert [b["type"] for b in blocks] == ["image", "text", "text", "image", "text"]
    assert json.loads((out / "blocks.json").read_text(encoding="utf-8")) == blocks


def test_unsourced_draft_never_becomes_publishable(cfg, writer):
    drafts, _, out = writer
    drafts += [make_post(intro=["월 99만 원"]) for _ in range(pipeline.MAX_DRAFTS)]
    with pytest.raises(RuntimeError, match="검사를 통과하지 못해"):
        pipeline.generate(cfg, cfg.slot("policy"), out)
    assert not (out / "blocks.json").exists()


# ───────────── 나머지 ─────────────

def test_series_day():
    assert naver_reader.next_series_day(["[절약 100일] Day 43: a", "Day 9", "b"], r"Day\s*(\d+)") == 44


def test_blocks_escape_html():
    html = "".join(b.get("html", "") for b in composer.build_blocks(make_post(intro=["<script>"]), {}))
    assert "<script>" not in html and "&lt;청년월세&gt;" in html


def test_login_files_are_private(cfg, tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("X=1")
    env.chmod(0o644)
    monkeypatch.setattr(config, "ROOT", tmp_path)
    config.load_config(pipeline.Path(__file__).parent.parent / "config.yaml")
    assert stat.S_IMODE(env.stat().st_mode) == 0o600
    assert stat.S_IMODE(config.STATE_DIR.stat().st_mode) == 0o700


def test_schedule_install(cfg, tmp_path, monkeypatch):
    monkeypatch.setattr(scheduler, "AGENTS", tmp_path)
    monkeypatch.setattr(scheduler.sys, "platform", "darwin")
    monkeypatch.setattr(scheduler.subprocess, "run", lambda *a, **k: None)
    scheduler.install(cfg)
    times = {p["Label"].rsplit(".", 1)[1]: (p["StartCalendarInterval"]["Hour"], p["StartCalendarInterval"]["Minute"])
             for p in (plistlib.loads(f.read_bytes()) for f in tmp_path.glob("*.plist"))}
    assert times == {"policy": (7, 40), "diary": (12, 20), "senior": (20, 10)}
