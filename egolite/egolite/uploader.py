"""네이버 블로그 스마트에디터 ONE 자동 입력·발행 (Playwright, 맥 로컬 실행).

- 네이버는 블로그 글쓰기 오픈API를 2020년에 폐지 → 로그인된 실제 브라우저를 조작하는 방식.
- 로그인은 최초 1회 사용자가 직접 (`python -m egolite login`). 세션은 state/browser-profile 에 저장.
  아이디·비밀번호를 코드나 파일에 저장하지 않는다.
- 셀렉터는 selectors.yaml 에 분리. 실패하면 스크린샷을 남기고 중단(어설프게 발행하지 않음).
"""
from __future__ import annotations

import logging
import re
import time
from pathlib import Path

import yaml
from playwright.sync_api import BrowserContext, Frame, Locator, Page, sync_playwright
from playwright.sync_api import TimeoutError as PWTimeout

from .config import PROFILE_DIR, ROOT

log = logging.getLogger("egolite.upload")
SEL = yaml.safe_load((ROOT / "selectors.yaml").read_text(encoding="utf-8"))


class UploadError(RuntimeError):
    pass


# ───────────────────────── 브라우저 ─────────────────────────

def _launch(pw, cfg, headless: bool | None = None) -> BrowserContext:
    b = cfg.browser
    kwargs = dict(
        user_data_dir=str(PROFILE_DIR),
        headless=b.get("headless", False) if headless is None else headless,
        slow_mo=b.get("slow_mo_ms", 40),
        locale="ko-KR",
        timezone_id=cfg.raw.get("timezone", "Asia/Seoul"),
        viewport={"width": 1440, "height": 960},
        args=["--disable-blink-features=AutomationControlled"],
    )
    if b.get("executable_path"):
        kwargs["executable_path"] = b["executable_path"]
    elif b.get("channel"):
        kwargs["channel"] = b["channel"]
    try:
        return pw.chromium.launch_persistent_context(**kwargs)
    except Exception as e:  # Chrome 미설치 시 내장 Chromium
        if "channel" in kwargs:
            log.warning("Chrome 실행 실패(%s) → 내장 Chromium 으로 재시도", e)
            kwargs.pop("channel")
            return pw.chromium.launch_persistent_context(**kwargs)
        raise


def _logged_in(ctx: BrowserContext) -> bool:
    names = {c["name"] for c in ctx.cookies("https://www.naver.com")}
    return {"NID_AUT", "NID_SES"} <= names


def login(cfg, wait_sec: int = 300) -> None:
    """창을 띄워 사용자가 직접 로그인(2단계 인증·캡차 포함). '로그인 상태 유지' 체크 권장."""
    with sync_playwright() as pw:
        ctx = _launch(pw, cfg, headless=False)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        if _logged_in(ctx):
            print("✅ 이미 로그인되어 있습니다.")
            ctx.close()
            return
        page.goto("https://nid.naver.com/nidlogin.login?url=https%3A%2F%2Fblog.naver.com%2F")
        print(f"🔐 열린 창에서 네이버에 로그인하세요 ('로그인 상태 유지' 체크). {wait_sec}초 대기...")
        end = time.time() + wait_sec
        while time.time() < end:
            if _logged_in(ctx):
                print("✅ 로그인 세션 저장 완료:", PROFILE_DIR)
                _wait(page, 2)
                ctx.close()
                return
            _wait(page, 2)
        ctx.close()
        raise UploadError("로그인 대기 시간 초과")


# ───────────────────────── 헬퍼 ─────────────────────────

def _wait(scope, sec: float) -> None:
    """time.sleep 금지: sync Playwright 는 대기 중에도 이벤트를 처리해야 frame.url 등이 갱신된다."""
    scope.wait_for_timeout(int(sec * 1000))


def _first(scope: Page | Frame, candidates, timeout: float = 8000, visible: bool = True) -> Locator:
    if isinstance(candidates, str):
        candidates = [candidates]
    deadline = time.time() + timeout / 1000
    while time.time() < deadline:
        for c in candidates:
            loc = scope.locator(c)
            try:
                n = loc.count()
            except Exception:
                n = 0
            for i in range(n):
                el = loc.nth(i)
                if not visible or el.is_visible():
                    return el
        _wait(scope, 0.25)
    raise UploadError(f"요소를 찾지 못함: {candidates}")


def _try_click(scope, candidates, timeout=2500) -> bool:
    try:
        _first(scope, candidates, timeout).click()
        return True
    except (UploadError, PWTimeout):
        return False


def _editor(page: Page) -> Frame | Page:
    for _ in range(60):
        f = page.frame(name=SEL["editor_frame_name"])
        scope = f or page
        try:
            if scope.locator(",".join(SEL["editor_ready"])).first.is_visible():
                return scope
        except Exception:
            pass
        _wait(page, 0.5)
    raise UploadError("에디터를 열지 못했습니다 (로그인 만료일 수 있음 → `python -m egolite login`)")


def _body_len(ed) -> int:
    return ed.evaluate("() => (document.querySelector('.se-main-container')?.innerText || '').length")


_PASTE_JS = """([html, plain]) => {
  const t = document.activeElement || document.body;
  const dt = new DataTransfer();
  dt.setData('text/html', html);
  dt.setData('text/plain', plain);
  const ev = new ClipboardEvent('paste', {clipboardData: dt, bubbles: true, cancelable: true});
  t.dispatchEvent(ev);
  return t.tagName + '.' + (t.className || '');
}"""


def _insert_text(page: Page, ed, block: dict, mode: str, delay: int) -> None:
    before = _body_len(ed)
    if mode == "paste":
        ed.evaluate(_PASTE_JS, [block["html"], block["plain"]])
        _wait(page, 1.2)
        grown = _body_len(ed) - before
        if grown >= len(block["plain"].replace("\n", "")) * 0.5:
            return
        log.warning("붙여넣기 반영 부족(+%d자) → 타이핑으로 전환", grown)
    for line in block["plain"].split("\n"):
        if line:
            page.keyboard.type(line, delay=delay)
        page.keyboard.press("Enter")
        _wait(page, 0.05)


def _insert_image(page: Page, ed, path: str) -> None:
    before = ed.locator(SEL["image_component"]).count()
    try:
        with page.expect_file_chooser(timeout=6000) as fc:
            _first(ed, SEL["image_button"]).click()
        fc.value.set_files(path)
    except (PWTimeout, UploadError):
        log.warning("파일 선택창 방식 실패 → 숨은 input 직접 지정")
        _first(ed, SEL["image_file_input"], visible=False).set_input_files(path)
    deadline = time.time() + 90
    while time.time() < deadline:
        if ed.locator(SEL["image_component"]).count() > before:
            _wait(page, 1.5)  # 업로드 완료·커서 이동 대기
            _ensure_cursor_after_last(page, ed)
            return
        _wait(page, 0.5)
    raise UploadError(f"이미지 업로드 확인 실패: {Path(path).name}")


def _ensure_cursor_after_last(page: Page, ed) -> None:
    """이미지 뒤에 커서가 없으면 문서 맨 끝 빈 영역을 클릭해 새 문단으로 이동."""
    in_text = ed.evaluate("() => !!document.activeElement?.closest?.('.se-component.se-text, .se-text-paragraph')")
    last_is_text = ed.evaluate(
        "() => { const c=[...document.querySelectorAll('.se-main-container > .se-component, .se-main-container .se-component')];"
        " const l=c[c.length-1]; return !!l && l.classList.contains('se-text'); }")
    if in_text and not last_is_text:
        return  # 에디터가 이미지 아래 새 문단에 커서를 둔 상태
    if last_is_text:
        ed.locator(",".join(SEL["body_paragraph"])).last.click()
        page.keyboard.press("End")
        return
    box = ed.locator(".se-main-container").bounding_box()
    if box:
        page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] - 4)


def _post_url(page: Page, blog_id: str) -> str | None:
    pats = [rf"blog\.naver\.com/{re.escape(blog_id)}/(\d+)", r"logNo=(\d+)"]
    for f in [page, *page.frames]:
        for p in pats:
            m = re.search(p, f.url)
            if m:
                return f"https://blog.naver.com/{blog_id}/{m.group(1)}"
    return None


# ───────────────────────── 발행 ─────────────────────────

def publish(cfg, slot: dict, post: dict, blocks: list[dict], out_dir: Path, do_publish: bool = True) -> str | None:
    mode = cfg.post.get("body_input", "paste")
    delay = cfg.browser.get("typing_delay_ms", 35)
    with sync_playwright() as pw:
        ctx = _launch(pw, cfg)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        try:
            if not _logged_in(ctx):
                raise UploadError("네이버 로그인 세션 없음 → 먼저 `python -m egolite login` 실행")
            page.goto(SEL["write_url"].format(blog_id=cfg.blog_id), wait_until="domcontentloaded")
            ed = _editor(page)
            _wait(page, 2)
            _try_click(ed, SEL["popup_cancel"])     # '작성 중인 글이 있습니다' → 취소(새 글)
            _try_click(ed, SEL["help_close"])       # 도움말 패널 닫기

            # 제목: 사람처럼 직접 타이핑
            _first(ed, SEL["title"]).click()
            page.keyboard.type(post["title"], delay=delay)
            _wait(page, 0.5)

            # 본문: 블록 순서대로 (텍스트 ↔ 이미지)
            _first(ed, SEL["body_paragraph"]).click()
            for i, b in enumerate(blocks):
                log.info("블록 %d/%d %s", i + 1, len(blocks), b["type"])
                if b["type"] == "image":
                    _insert_image(page, ed, b["path"])
                else:
                    _insert_text(page, ed, b, mode, delay)
                _wait(page, 0.4)

            page.screenshot(path=str(out_dir / "editor-filled.png"), full_page=True)
            if not do_publish:
                print("📝 드라이런: 에디터에 입력만 했습니다. 창에서 확인 후 직접 닫으세요 (120초 후 자동 종료).")
                _wait(page, 120)
                return None

            # 발행 레이어
            _first(ed, SEL["publish_open"]).click()
            _wait(page, 1.5)
            _first(ed, SEL["category_toggle"]).click()
            _wait(page, 0.6)
            ed.locator(SEL["category_option"].format(name=slot["category_name"])).first.click()
            _wait(page, 0.6)
            try:
                tag = _first(ed, SEL["tag_input"], 3000)
                for t in post["hashtags"][:10]:
                    tag.click()
                    page.keyboard.type(t.lstrip("#").replace(" ", ""), delay=20)
                    page.keyboard.press("Enter")
            except UploadError:
                log.warning("태그 입력칸을 찾지 못해 본문 해시태그만 사용")
            if cfg.post.get("open_public", True):
                _try_click(ed, SEL["visibility_public"])
            page.screenshot(path=str(out_dir / "publish-layer.png"))
            _first(ed, SEL["publish_confirm"]).click()

            for _ in range(40):
                _wait(page, 0.75)
                url = _post_url(page, cfg.blog_id)
                if url:
                    return url
            return None  # 발행은 됐지만 URL 못 얻음 → pipeline 에서 공개 API 로 재확인
        except Exception:
            try:
                page.screenshot(path=str(out_dir / "error.png"), full_page=True)
            except Exception:
                pass
            raise
        finally:
            ctx.close()
