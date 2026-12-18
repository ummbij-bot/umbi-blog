"""macOS launchd 로 '매일 정해진 시각' 실행 등록.

- 슬롯마다 LaunchAgent 1개 (~/Library/LaunchAgents/com.umbi.egolite.<slot>.plist)
- launchd 는 맥이 잠자기 중이라 놓친 실행을 깨어난 직후 1회 실행해 준다.
- 정시에 확실히 돌리려면 잠자기 해제 예약: sudo pmset repeat wakeorpoweron MTWRFSU 07:35:00
"""
from __future__ import annotations

import plistlib
import subprocess
import sys
from pathlib import Path

from .config import LOG_DIR, ROOT

AGENTS = Path.home() / "Library" / "LaunchAgents"


def _label(slot_id: str) -> str:
    return f"com.umbi.egolite.{slot_id}"


def install(cfg) -> None:
    if sys.platform != "darwin":
        raise SystemExit("launchd 등록은 macOS 에서만 가능합니다.")
    AGENTS.mkdir(parents=True, exist_ok=True)
    for s in cfg.slots:
        hh, mm = (int(x) for x in s["time"].split(":"))
        plist = {
            "Label": _label(s["id"]),
            "ProgramArguments": [sys.executable, "-m", "egolite", "run", "--slot", s["id"], "--jitter"],
            "WorkingDirectory": str(ROOT),
            "StartCalendarInterval": {"Hour": hh, "Minute": mm},
            "StandardOutPath": str(LOG_DIR / f"{s['id']}.out.log"),
            "StandardErrorPath": str(LOG_DIR / f"{s['id']}.err.log"),
            "EnvironmentVariables": {"PATH": "/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin", "TZ": cfg.raw.get("timezone", "Asia/Seoul")},
            "ProcessType": "Interactive",   # 브라우저 창을 띄우므로 로그인 세션에서 실행
        }
        path = AGENTS / f"{_label(s['id'])}.plist"
        subprocess.run(["launchctl", "unload", str(path)], capture_output=True)
        with open(path, "wb") as f:
            plistlib.dump(plist, f)
        subprocess.run(["launchctl", "load", "-w", str(path)], check=True)
        print(f"✅ {s['time']}  {s['category_name']:<18} → {path.name}")
    print("\n맥 시스템 시간대가 한국(서울)인지 확인하세요: 시스템 설정 → 일반 → 날짜 및 시간")
    first = min(s["time"] for s in cfg.slots)
    hh, mm = (int(x) for x in first.split(":"))
    mm -= 5
    if mm < 0:
        hh, mm = (hh - 1) % 24, mm + 60
    print(f"잠자기 중에도 정시 실행하려면:  sudo pmset repeat wakeorpoweron MTWRFSU {hh:02d}:{mm:02d}:00")


def uninstall(cfg) -> None:
    for s in cfg.slots:
        path = AGENTS / f"{_label(s['id'])}.plist"
        if path.exists():
            subprocess.run(["launchctl", "unload", "-w", str(path)], capture_output=True)
            path.unlink()
            print("🗑️ 제거:", path.name)


def status(cfg) -> None:
    out = subprocess.run(["launchctl", "list"], capture_output=True, text=True).stdout if sys.platform == "darwin" else ""
    for s in cfg.slots:
        loaded = _label(s["id"]) in out
        print(f"{'🟢' if loaded else '⚪'} {s['time']}  {s['id']:<8} {s['category_name']}")
