"""블로그 주제와 경쟁률로 순서를 정한다."""
from __future__ import annotations

SECTIONS = (
    ("delivery", "집에서 하는 체험", "제품을 받거나 온라인으로 이용한 뒤 후기를 씁니다."),
    ("visit", "방문 체험", "매장에 직접 가야 합니다. 다닐 수 있는 지역인지 먼저 보세요."),
    ("press", "기자단 (주의)", "제품을 써보지 않고 업체 자료로 글을 쓰는 방식일 수 있습니다. 직접 경험한 후기처럼 쓰면 안 됩니다."),
)


def fit(item: dict, config: dict) -> tuple[int, str]:
    """2 = 블로그 주제와 맞음, 1 = 관련 있음, 0 = 그 외."""
    # 제공 내역은 방문 매장의 부대시설까지 나열하는 경우가 많아 제목만 본다.
    title = item["title"]
    # 제목에 없는 "차량 소유자만 신청 가능" 같은 자격은 상세 페이지에만 있다.
    restricted = " ".join([title, *item.get("limits", [])])
    if any(word in restricted for word in config["off_topic_keywords"]):
        return 0, ""
    for topic in config["topics"]:
        if any(word in title for word in topic["keywords"]) or item.get("category") in topic["categories"]:
            return 2, topic["name"]
    if item.get("category") in config["related_categories"]:
        return 1, item["category"]
    return 0, ""


def rate(item: dict) -> float:
    return item["applicants"] / max(item["quota"], 1)


def notes(item: dict) -> list[str]:
    result = [
        f"신청 자격: {limit}"
        for limit in item.get("limits", [])
        # 쿠팡 안내는 구매처와 상관없이 모든 구매평 모집에 붙어 있다.
        if "쿠팡" not in limit or "쿠팡" in item["title"]
    ]
    if item["kind"] == "구매평" or "선결제" in item["offer"]:
        result.append("먼저 내 돈으로 결제하고 나중에 돌려받음")
    if any(c.startswith("별점 5점") for c in item.get("conditions", [])):
        result.append("쇼핑몰 별점 5점을 요구함")
    return result


def section(item: dict) -> str:
    return {"방문": "visit", "기자단": "press"}.get(item["kind"], "delivery")


def select(items: list[dict], config: dict) -> list[dict]:
    """내 블로그로 신청할 수 있는 모집만 남긴다."""
    regions = config["regions"]
    return [
        item
        for item in items
        if config["media"] in item["media"]
        and (section(item) != "visit" or not regions or any(r in item["region"] for r in regions))
    ]


def arrange(items: list[dict], config: dict) -> dict[str, list[dict]]:
    groups: dict[str, list[dict]] = {key: [] for key, _, _ in SECTIONS}
    for item in select(items, config):
        level, topic = fit(item, config)
        groups[section(item)].append({**item, "fit": level, "topic": topic, "rate": rate(item), "notes": notes(item)})
    for group in groups.values():
        group.sort(key=lambda i: (-i["fit"], i["rate"], i["deadline"], i["url"]))
    return groups
