"""fixtures는 2026-12-27에 받은 링블 실제 페이지에서 필요한 부분만 잘라낸 것입니다."""
import contextlib
import io
import json
import unittest
from datetime import date, datetime
from pathlib import Path

from campaign_finder import __main__ as app
from campaign_finder import rank, report, ringble
from campaign_finder.web import Client, Robots, SiteRefused

HERE = Path(__file__).parent
LIST = (HERE / "fixtures/list.html").read_text(encoding="utf-8")
DETAIL = (HERE / "fixtures/detail.html").read_text(encoding="utf-8")
CONFIG = json.loads((HERE.parent / "config.json").read_text(encoding="utf-8"))
TODAY = date(2026, 12, 27)
NOW = datetime(2026, 12, 27, 23, 0, tzinfo=app.KST)

RINGBLE_ROBOTS = "User-Agent: *\nAllow: /\nDisallow: /my\nDisallow: /apply\nDisallow: /search\n"


def item(**changes):
    base = ringble.parse_list(LIST, TODAY)[2]
    return {**base, **changes}


class RobotsTest(unittest.TestCase):
    def test_longest_rule_wins_even_after_allow_all(self):
        robots = Robots(RINGBLE_ROBOTS)
        self.assertTrue(robots.allows("https://x.kr/list/closing?page=2"))
        self.assertFalse(robots.allows("https://x.kr/search?q=1"))

    def test_wildcards_and_agent_group(self):
        robots = Robots("User-agent: Yeti\nDisallow: /\n\nUser-agent: *\nDisallow: /*?idx=\nDisallow: /end$\n")
        self.assertTrue(robots.allows("https://x.kr/campaigns"))
        self.assertFalse(robots.allows("https://x.kr/a?idx=3"))
        self.assertFalse(robots.allows("https://x.kr/end"))
        self.assertTrue(robots.allows("https://x.kr/ending"))

    def test_client_never_requests_disallowed_path(self):
        client = Client("https://x.kr", delay=0)
        requested = []
        client._read = lambda url: requested.append(url) or RINGBLE_ROBOTS
        with self.assertRaises(SiteRefused):
            client.get("/my")
        self.assertEqual(requested, ["https://x.kr/robots.txt"])


class ParseTest(unittest.TestCase):
    def test_list_including_streamed_cards(self):
        visit, streamed, film = ringble.parse_list(LIST, TODAY)
        self.assertEqual(visit["title"], "[부산/해운대구] 교토오니마루 신세계 센텀점")
        self.assertEqual((visit["region"], visit["deadline"]), ("부산/해운대구", "2026-12-30"))
        self.assertEqual((visit["applicants"], visit["quota"], visit["reward"]), (17, 10, "링블포인트 2,000P"))
        self.assertEqual((streamed["media"], streamed["applicants"]), ("인스타+릴스", 92))
        self.assertEqual(film["url"], "https://www.ringble.co.kr/campaign/9000112")
        self.assertEqual((film["kind"], film["deadline"]), ("제품", "2026-12-27"))

    def test_changed_layout_is_an_error_not_an_empty_list(self):
        with self.assertRaises(ringble.LayoutChanged):
            ringble.parse_list(LIST.replace("rn-due", "renamed"), TODAY)
        with self.assertRaises(ringble.LayoutChanged):
            ringble.collect(lambda path: "<html></html>", TODAY)

    def test_detail(self):
        detail = ringble.parse_detail(DETAIL)
        self.assertEqual(detail["category"], "식품")
        self.assertIn("사진 3장 이상 / 10장 이상", detail["conditions"])
        self.assertIn("리뷰 등록 기간 12.29(화) ~ 1.10(일)", detail["conditions"])


class RankTest(unittest.TestCase):
    def test_topic_first_then_low_competition(self):
        items = [
            item(url="car", title="차량용 가습기", applicants=0),
            item(url="busy", title="세탁조 클리너", applicants=400, quota=10),
            item(url="calm", title="주방세제", applicants=8, quota=10),
            item(url="food", title="바닐라빈", offer="", category="식품", applicants=1),
        ]
        order = [i["url"] for i in rank.arrange(items, CONFIG)["delivery"]]
        self.assertEqual(order, ["calm", "busy", "food", "car"])

    def test_owner_only_campaign_drops_below_topic(self):
        detail = ringble.parse_detail(
            DETAIL + "<p>제품 특성상 차량을 소유하고 있는 회원분만 신청가능합니다.</p>"
            "<p>구매처가 쿠팡인 경우, 와우 회원만 신청 가능합니다.</p>"
        )
        cleaner = item(url="car", title="루미에르 레클리너", applicants=0, **{**detail, "category": "가구인테리어"})
        order = rank.arrange([cleaner, item(url="calm", title="주방세제")], CONFIG)["delivery"]
        self.assertEqual([i["url"] for i in order], ["calm", "car"])
        self.assertIn("신청 자격: 제품 특성상 차량을 소유하고 있는 회원분만 신청가능합니다.", order[1]["notes"])
        self.assertFalse(any("쿠팡" in note for note in order[1]["notes"]))

    def test_only_blog_and_chosen_regions(self):
        items = ringble.parse_list(LIST, TODAY)
        self.assertEqual(len(rank.select(items, CONFIG)), 2)
        self.assertEqual(len(rank.select(items, {**CONFIG, "regions": ["서울"]})), 1)
        self.assertEqual(len(rank.select(items, {**CONFIG, "regions": ["부산"]})), 2)

    def test_prepaid_and_forced_rating_are_flagged(self):
        self.assertEqual(len(rank.notes(item(kind="구매평", conditions=["별점 5점"]))), 2)
        self.assertEqual(rank.notes(item()), [])


class UpdateTest(unittest.TestCase):
    def setUp(self):
        self.requested = []

    def get(self, path):
        self.requested.append(path)
        return LIST if path.startswith("/list/") else DETAIL

    def test_details_are_read_once(self):
        first = app.update(self, {}, CONFIG, NOW)
        # 두 번째 쪽에 새 모집이 없으면 멈추고, 블로그 모집 2건만 상세를 읽는다.
        self.assertEqual(len(self.requested), 4)
        self.requested.clear()
        second = app.update(self, first, CONFIG, NOW)
        self.assertEqual(len(self.requested), 2)
        self.assertEqual(first["items"], second["items"])

    def test_list_survives_when_details_are_refused(self):
        def get(path):
            if path.startswith("/campaign/"):
                raise SiteRefused("HTTP 429")
            return LIST

        self.get = get
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(len(app.update(self, {}, CONFIG, NOW)["items"]), 3)


class ReportTest(unittest.TestCase):
    def test_links_to_original_and_escapes(self):
        groups = rank.arrange([item(title="<script>alert(1)</script> 세제")], CONFIG)
        page = report.render(groups, TODAY, "2026-12-27 23:00")
        self.assertIn('href="https://www.ringble.co.kr/campaign/9000112"', page)
        self.assertNotIn("<script>", page)
        self.assertNotIn("/apply", page)


if __name__ == "__main__":
    unittest.main()
