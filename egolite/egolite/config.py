from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent          # egolite/
FONTS_DIR = ROOT / "fonts"
STATE_DIR = ROOT / "state"
OUTPUT_DIR = ROOT / "output"
PROFILE_DIR = STATE_DIR / "browser-profile"           # 네이버 로그인 세션이 저장되는 곳
LOG_DIR = STATE_DIR / "logs"


@dataclass
class Config:
    raw: dict

    @property
    def blog_id(self) -> str:
        return self.raw["blog_id"]

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.raw.get("timezone", "Asia/Seoul"))

    def now(self) -> datetime:
        return datetime.now(self.tz)

    @property
    def slots(self) -> list[dict]:
        return self.raw["slots"]

    def slot(self, slot_id: str) -> dict:
        for s in self.slots:
            if s["id"] == slot_id:
                return s
        ids = ", ".join(s["id"] for s in self.slots)
        raise SystemExit(f"슬롯 '{slot_id}' 이 config.yaml 에 없습니다. 사용 가능: {ids}")

    @property
    def models(self) -> dict:
        return self.raw["models"]

    @property
    def post(self) -> dict:
        return self.raw["post"]

    @property
    def browser(self) -> dict:
        return self.raw.get("browser", {})


def _restrict(path: Path, mode: int) -> None:
    if path.exists() and path.stat().st_mode & 0o077:
        path.chmod(mode)


def load_config(path: str | os.PathLike | None = None) -> Config:
    load_dotenv(ROOT / ".env")
    p = Path(path) if path else ROOT / "config.yaml"
    with open(p, encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    for d in (STATE_DIR, OUTPUT_DIR, LOG_DIR):
        d.mkdir(parents=True, exist_ok=True)
    _restrict(STATE_DIR, 0o700)      # 네이버 로그인 쿠키: 이 맥의 다른 사용자가 읽지 못하게
    _restrict(ROOT / ".env", 0o600)  # API 키
    return Config(raw)
