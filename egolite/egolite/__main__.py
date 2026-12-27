"""python -m egolite <명령>

  categories               내 블로그 카테고리·최근 글 확인 (공개 데이터)
  login                    네이버 로그인 창 열기 (최초 1회, 세션 저장)
      --reset              저장된 로그인을 지우고 다시 로그인 (세션이 만료됐을 때)
  run --slot ID            슬롯 1개 실행 (원고·이미지 생성 → 업로드)
      --no-upload          생성만 (output/날짜/슬롯/preview.html 로 확인)
      --dry-run            본문·카테고리·태그 입력까지만, 최종 발행 버튼은 누르지 않음
      --force              오늘 이미 발행했어도 다시 생성·발행
      --jitter             0~7분 무작위 지연 후 시작 (스케줄러용)
  run-all                  config 의 모든 슬롯 순서대로 실행
  schedule install|uninstall|status   매일 자동 실행 등록 (macOS launchd)
  resolve --slot ID --published | --not-published
                           발행 여부를 확인하지 못한 글을 직접 확인한 뒤 정리
  history                  발행 기록
"""
from __future__ import annotations

import argparse
import json
import logging
import random
import sys
import time

from .config import LOG_DIR, load_config


def _setup_logging() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s | %(message)s",
        handlers=[logging.StreamHandler(sys.stdout), logging.FileHandler(LOG_DIR / "egolite.log", encoding="utf-8")],
    )
    for noisy in ("httpx", "openai", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="egolite", description="에고라이트 — 네이버 블로그 자동 발행")
    ap.add_argument("--config")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("categories")
    sub.add_parser("login").add_argument("--reset", action="store_true")
    r = sub.add_parser("run")
    r.add_argument("--slot", required=True)
    for f in ("--no-upload", "--dry-run", "--force", "--jitter"):
        r.add_argument(f, action="store_true")
    ra = sub.add_parser("run-all")
    for f in ("--no-upload", "--dry-run", "--force"):
        ra.add_argument(f, action="store_true")
    s = sub.add_parser("schedule")
    s.add_argument("action", choices=["install", "uninstall", "status"])
    rs = sub.add_parser("resolve")
    rs.add_argument("--slot", required=True)
    g = rs.add_mutually_exclusive_group(required=True)
    g.add_argument("--published", action="store_true")
    g.add_argument("--not-published", action="store_true")
    sub.add_parser("history")
    a = ap.parse_args(argv)

    _setup_logging()
    cfg = load_config(a.config)
    log = logging.getLogger("egolite")

    if a.cmd == "categories":
        from . import naver_reader as nr
        info = nr.blog_info(cfg.blog_id)
        print(f"{info['blogName']}  (이웃 {info.get('subscriberCount')}명)")
        for c in nr.categories(cfg.blog_id):
            print(f"  [{c['no']}] {c['name']}  글 {c['posts']}개")
            for p in nr.recent_posts(cfg.blog_id, c["no"], 3):
                print(f"       {p.added:%Y-%m-%d}  {p.title[:60]}")
        return 0

    if a.cmd == "login":
        from . import uploader
        uploader.login(cfg, reset=a.reset)
        return 0

    if a.cmd in ("run", "run-all"):
        from . import pipeline
        slots = [a.slot] if a.cmd == "run" else [x["id"] for x in cfg.slots]
        if getattr(a, "jitter", False):
            d = random.randint(0, 420)
            log.info("시작 전 %d초 대기 (jitter)", d)
            time.sleep(d)
        code = 0
        for sid in slots:
            try:
                res = pipeline.run_slot(cfg, sid, dry_run=a.dry_run, no_upload=a.no_upload, force=a.force)
                if res:
                    print(json.dumps(res, ensure_ascii=False, indent=2))
            except pipeline.UnconfirmedPublish as e:
                log.error("[%s] %s", sid, e)
                _notify(f"[{sid}] 발행 여부 확인 필요: 블로그를 보고 resolve 명령을 실행하세요")
                code = 1
            except Exception as e:
                log.exception("[%s] 실패", sid)
                _notify(f"[{sid}] 발행하지 않음: {str(e)[:120]}")
                code = 1
        return code

    if a.cmd == "resolve":
        from . import pipeline
        rec = pipeline.resolve(cfg, a.slot, a.published)
        print(f"{'발행됨으로 기록' if a.published else '기록 삭제 (다시 실행하면 발행)'}: {rec['title']}")
        return 0

    if a.cmd == "schedule":
        from . import scheduler
        getattr(scheduler, a.action)(cfg)
        return 0

    if a.cmd == "history":
        from . import history
        for h in history.load()[-30:]:
            print(f"{h['date']} {h['time']} {h['slot']:<7} {h['status']:<11} {h['title'][:50]}  {h.get('url') or '-'}")
        return 0
    return 1


def _notify(msg: str) -> None:
    """맥 알림센터 알림 (실패 시 조용히 무시)."""
    if sys.platform == "darwin":
        import subprocess
        subprocess.run(["osascript", "-e", f'display notification {json.dumps(msg, ensure_ascii=False)} with title "EgoLite"'], capture_output=True)


if __name__ == "__main__":
    sys.exit(main())
