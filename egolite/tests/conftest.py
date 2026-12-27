"""실제 OpenAI·네이버에는 접속하지 않는다. 기록·출력은 모두 임시 폴더에 쓴다."""
from __future__ import annotations

import os
import socket
from datetime import datetime, timezone

import pytest

from egolite import config, history, naver_reader, pipeline


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    real_connect = socket.socket.connect

    def local_only(self, addr):
        if self.family != socket.AF_UNIX and addr[0] not in ("127.0.0.1", "::1", "localhost"):
            raise AssertionError(f"테스트가 외부에 접속하려 함: {addr}")
        return real_connect(self, addr)

    monkeypatch.setattr(socket.socket, "connect", local_only)
    monkeypatch.setattr(history, "HISTORY", tmp_path / "state" / "history.json")
    monkeypatch.setattr(pipeline, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(pipeline, "OUTPUT_DIR", tmp_path / "output")
    monkeypatch.setattr(pipeline.time, "sleep", lambda s: None)


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    for name in ("STATE_DIR", "OUTPUT_DIR", "LOG_DIR"):
        monkeypatch.setattr(config, name, tmp_path / name.lower())
    c = config.load_config(config.ROOT / "config.yaml")
    c.raw["browser"] = {"headless": True, "slow_mo_ms": 0, "typing_delay_ms": 0,
                        # 브라우저의 미리 연결(preconnect)까지 포함해 외부 접속을 막는다
                        "args": ["--no-proxy-server", "--host-resolver-rules=MAP * ~NOTFOUND"]}
    if os.environ.get("EGOLITE_TEST_CHROMIUM"):       # 이미 설치된 Chromium 을 쓸 때
        c.raw["browser"]["executable_path"] = os.environ["EGOLITE_TEST_CHROMIUM"]
    return c


@pytest.fixture
def blog(monkeypatch):
    """공개 글 목록 대역. blog.add(제목) 으로 올라간 글을 흉내 낸다."""
    class Blog(list):
        def add(self, title, log_no="224000000001", added=None):
            self.insert(0, naver_reader.Post(log_no, title, 1, added or datetime.now(timezone.utc)))

    b = Blog()
    monkeypatch.setattr(naver_reader, "recent_posts", lambda *a, **k: list(b))
    return b


FACTS = [
    {"fact": "청년월세 지원은 월 최대 20만 원을 최대 24개월 지원하며 만 19~34세가 대상이다.",
     "source_title": "복지로", "source_url": "https://www.bokjiro.go.kr/a"},
    {"fact": "커피 한 잔은 4,500원이고 할인율은 10%다.", "source_title": "정부24", "source_url": "https://www.gov.kr/b"},
]


def make_post(**over) -> dict:
    post = {
        "title": "[정책] 청년월세 지원 신청 방법 🏠✨",
        "thumbnail": {"kicker": "자취생 필독", "line1": "청년월세", "line2": "신청 방법", "highlights": ["청년"], "footer": "지금 확인"},
        "intro": ["안녕하세요, 데이터로 경제 독립을 설계하는 움비입니다. 🏙️", "월세 때문에 고민이 많으시죠?"],
        "sections": [
            {"heading": "🛠️ 1. Reality", "paragraphs": ["월 최대 20만 원을 받을 수 있습니다."], "bullets": ["만 19~34세 대상"],
             "table": {"headers": ["항목", "내용"], "rows": [["금액", "200,000원"], ["기간", "24개월"]]},
             "image": {"scene": "a room", "label": "월세 디버깅"}},
        ],
        "closing": ["움비가 응원합니다! 😊🚀"],
        "hashtags": ["움비", "청년정책"],
        "calculations": [],
        "sources": [{"title": "복지로 <청년월세>", "url": "https://www.bokjiro.go.kr/" + "long/" * 60}],
        "topic": "청년월세 지원",
    }
    post.update(over)
    return post
