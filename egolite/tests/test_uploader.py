"""목업 에디터에 실제 Chromium 으로 입력해 본다. 모든 요청을 가로채므로 네이버에는 접속하지 않는다."""
import os
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from conftest import make_post
from egolite import composer, uploader

HTML = (Path(__file__).parent / "mock_editor.html").read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def chromium():
    path = os.environ.get("EGOLITE_TEST_CHROMIUM")
    with sync_playwright() as pw:
        try:
            pw.chromium.launch(executable_path=path).close()
        except Exception:
            pytest.skip("Chromium 없음: python -m playwright install chromium")


@pytest.fixture
def run(chromium, cfg, tmp_path, monkeypatch):
    clicks, events = [], []
    real = uploader._launch

    def launch(mode):
        def f(pw, cfg, headless=None):
            ctx = real(pw, cfg, headless)
            ctx.route("**/*", lambda r: r.fulfill(body=HTML if "Redirect=Write" in r.request.url else "ok",
                                                 content_type="text/html; charset=utf-8"))
            ctx.add_init_script(f"window.MODE = '{mode}'")
            ctx.expose_function("clicked", lambda d: (events.append("click"), clicks.append(d)))
            return ctx
        return f

    monkeypatch.setattr(uploader, "PROFILE_DIR", tmp_path / "profile")
    monkeypatch.setattr(uploader, "_logged_in", lambda ctx: True)
    img = tmp_path / "a.png"
    img.write_bytes(b"x")
    post = make_post()
    blocks = composer.build_blocks(post, {"thumbnail": img, "section-0": img})

    def go(mode="ok", body_input="paste", slot="policy", **kw):
        monkeypatch.setattr(uploader, "_launch", launch(mode))
        cfg.raw["post"]["body_input"] = body_input
        url = uploader.publish(cfg, cfg.slot(slot), post, blocks, tmp_path,
                               before_confirm=lambda: events.append("before"), **kw)
        return url
    go.clicks, go.events, go.post = clicks, events, post
    return go


@pytest.mark.parametrize("mode,body_input", [("ok", "paste"), ("slow", "paste"), ("nopaste", "paste"), ("ok", "type")])
def test_publish(run, mode, body_input):
    assert run(mode, body_input) == "https://blog.naver.com/umbis_/224000000009"
    assert run.events == ["before", "click"]                 # 기록이 클릭보다 먼저
    d = run.clicks[0]
    assert d["title"].strip() == run.post["title"]
    assert d["category"] == "[2026 정부지원 정책]"
    for once in ("월세 때문에 고민이", "참고 자료", "움비가 응원합니다"):   # 내용이 두 번 들어가지 않음
        assert d["body"].count(once) == 1


def test_partial_paste_is_not_published(run):
    with pytest.raises(uploader.UploadError, match="일부만"):
        run("partial")
    assert run.events == []


def test_missing_category_is_not_published(run):
    with pytest.raises(Exception):
        run(slot="diary")                                    # 목업에 없는 카테고리
    assert run.events == []


def test_no_url_returns_none(run):
    assert run("nourl") is None
    assert run.events == ["before", "click"]


def test_dry_run_does_not_click(run, monkeypatch, tmp_path):
    real = uploader._wait
    monkeypatch.setattr(uploader, "_wait", lambda s, sec: real(s, min(sec, 1)))
    assert run(do_publish=False) is None
    assert run.events == []
    assert (tmp_path / "publish-layer.png").exists()          # 카테고리·태그 단계까지는 진행


def test_url_of_other_blog_ignored():
    class P:
        frames = []
        url = "https://blog.naver.com/PostView.naver?blogId=other&logNo=123"
    assert uploader._post_url(P, "umbis_") is None
    P.url = "https://blog.naver.com/PostView.naver?blogId=umbis_&logNo=123"
    assert uploader._post_url(P, "umbis_").endswith("/umbis_/123")
