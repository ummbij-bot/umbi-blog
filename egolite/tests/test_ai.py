import json
from datetime import datetime
from types import SimpleNamespace as NS

import pytest

from conftest import FACTS, make_post
from egolite import ai


class FakeOpenAI:
    """Responses API 응답 모양은 openai SDK 의 타입 정의(ActionSearch.sources 등)를 따른다."""

    def __init__(self, data, urls):
        out = [NS(type="web_search_call", action=NS(type="search", sources=[NS(type="url", url=u) for u in urls])),
               NS(type="message", content=[NS(annotations=[])])]
        self.models = NS(list=lambda: [NS(id="gpt-5")])
        self.responses = NS(create=lambda **kw: NS(output_text=json.dumps(data), output=out))


@pytest.fixture
def fake(monkeypatch):
    def use(data, urls):
        monkeypatch.setattr(ai, "_client", FakeOpenAI(data, urls))
        monkeypatch.setattr(ai, "_model_cache", {})
    return use


def test_research_keeps_only_visited_sources(cfg, fake):
    fake({"topic": "t", "facts": FACTS}, ["https://www.bokjiro.go.kr/a"])
    r = ai.research(cfg, cfg.slot("policy"), [], datetime.now(), None)
    assert r["facts"] == FACTS[:1]
    assert [c["url"] for c in r["citations"]] == ["https://www.bokjiro.go.kr/a"]


def test_research_without_real_source_stops(cfg, fake):
    fake({"topic": "t", "facts": FACTS}, [])
    with pytest.raises(RuntimeError, match="출처"):
        ai.research(cfg, cfg.slot("policy"), [], datetime.now(), None)


def test_check_title_rules(cfg):
    today = datetime(2026, 12, 27)
    r = {"facts": FACTS}
    assert ai.check(cfg.slot("policy"), make_post(), r, [], today, None) == []
    assert ai.check(cfg.slot("policy"), make_post(), r, ["[정책]  청년월세 지원 신청 방법 🏠✨"], today, None)
    diary = cfg.slot("diary")
    assert ai.check(diary, make_post(title="[절약 100일] Day 43: 커피"), r, [], today, 44)
    p = make_post(title="[절약 100일] Day 44: 커피", intro=["오늘은 2026년 12월 27일, 챌린지 44일차입니다."])
    assert ai.check(diary, p, r, [], today, 44) == []
