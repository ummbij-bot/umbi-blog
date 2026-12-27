import copy

import pytest

from conftest import FACTS, make_post
from egolite import factcheck as fc


def nums(t):
    return {n for n, _ in fc.numbers(t)}


@pytest.mark.parametrize("text,expected", [
    ("20만 원", {(200000, "원")}),
    ("200,000원", {(200000, "원")}),
    ("1억 2,000만 원", {(120000000, "원")}),
    ("2만 5천 원", {(25000, "원")}),
    ("2만 5,000원", {(25000, "원")}),
    ("2.5%", {(2.5, "%")}),
    ("만 19~34세", {(19, "세"), (34, "세")}),
    ("10~20만 원", {(100000, "원"), (200000, "원")}),
    ("2026.1.5", {(2026, "년"), (1, "월"), (5, "일")}),
    ("2026년 1월 5일", {(2026, "년"), (1, "월"), (5, "일")}),
    ("1️⃣ 신청", set()),
])
def test_numbers(text, expected):
    assert nums(text) == expected


def test_sourced_post_passes():
    assert fc.check_post(make_post(), FACTS) == []


@pytest.mark.parametrize("sentence", [
    "월 최대 30만 원을 받습니다.",      # 금액이 다름
    "할인율은 20%입니다.",              # 20 은 근거에 있지만 단위가 다름
    "12월 31일까지 신청하세요.",
    "신청자 5명 중 하나는 탈락합니다.",
    "매달 오십만 원을 아낍니다.",
    "수백만 원을 아낍니다.",
])
def test_unsourced_number_blocked(sentence):
    assert fc.check_post(make_post(intro=[sentence]), FACTS)


@pytest.mark.parametrize("where", ["title", "thumbnail", "table", "label", "closing", "hashtags"])
def test_every_part_is_checked(where):
    p = copy.deepcopy(make_post())
    if where == "title":
        p["title"] += " 77만 원"
    elif where == "thumbnail":
        p["thumbnail"]["line1"] = "77만 원"
    elif where == "table":
        p["sections"][0]["table"]["rows"][0][1] = "7"     # 표 안의 값은 작은 수도 검사
    elif where == "label":
        p["sections"][0]["image"]["label"] = "77만 원"
    else:
        p[where] = ["77만 원"]
    assert fc.check_post(p, FACTS)


def test_calculation_from_fact_allowed():
    p = make_post(intro=["4,500원 × 20일이면 한 달 9만 원입니다."],
                  calculations=[{"expression": "4500*20", "result": 90000, "unit": "원"}])
    assert fc.check_post(p, FACTS) == []


@pytest.mark.parametrize("expr,result", [
    ("4500*20", 100000),        # 계산이 틀림
    ("7000*20", 140000),        # 근거 없는 값
    ("30*12", 360),             # 근거의 수치가 없음
    ("__import__('os')", 1),
    ("9**9**9", 1),
    ("4500/0", 1),
])
def test_bad_calculation_blocked(expr, result):
    p = make_post(calculations=[{"expression": expr, "result": result, "unit": "원"}])
    assert fc.check_post(p, FACTS)


def test_sourced_facts():
    f = [{"fact": "a", "source_url": "https://bokjiro.go.kr/a/?utm_source=x"},
         {"fact": "b", "source_url": "https://bokjiro.go.kr/invented"},
         {"fact": "c", "source_url": "https://fakegov.kr/c"},
         {"fact": "d", "source_url": ""}]
    good, bad = fc.sourced_facts(f, ["https://www.bokjiro.go.kr/a", "https://fakegov.kr/c"], ["bokjiro.go.kr", "gov.kr"])
    assert [x["fact"] for x in good] == ["a"]
    assert len(bad) == 3
