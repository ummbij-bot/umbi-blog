"""python3 -m campaign_finder update | show"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import rank, report, ringble
from .web import Client, SiteRefused

HERE = Path(__file__).parent
STORE = HERE / "data" / "campaigns.json"
REPORT = HERE / "data" / "report.html"
KST = timezone(timedelta(hours=9))


def update(client, store: dict, config: dict, now: datetime) -> dict:
    """새 목록을 모은다. 이미 읽은 상세 조건은 다시 요청하지 않는다."""
    today = now.date()
    items = ringble.collect(client.get, today)
    known = {item["url"]: item for item in store.get("items", [])}
    for item in items:
        old = known.get(item["url"], {})
        item["first_seen"] = old.get("first_seen", today.isoformat())
        item.update({key: old[key] for key in ("category", "conditions", "limits") if key in old})

    by_url = {item["url"]: item for item in items}
    wanted = [i["url"] for group in rank.arrange(items, config).values() for i in group if "limits" not in i]
    for url in wanted[: config["detail_limit"]]:
        try:
            by_url[url].update(ringble.parse_detail(client.get(url[len(ringble.BASE):])))
        except (SiteRefused, ringble.LayoutChanged, urllib.error.URLError, TimeoutError) as error:
            # 상세 조건은 보충 정보라서 목록까지 버리지는 않는다.
            print(f"상세 조건 읽기를 멈춤: {error}", file=sys.stderr)
            break
    return {"updated": now.strftime("%Y-%m-%d %H:%M"), "items": items}


def save(path: Path, text: str) -> None:
    path.parent.mkdir(exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def show(store: dict, config: dict, today: date) -> None:
    open_items = [item for item in store["items"] if item["deadline"] >= today.isoformat()]
    groups = rank.arrange(open_items, config)
    save(REPORT, report.render(groups, today, store["updated"]))
    shown = sum(len(group) for group in groups.values())
    print(f"{store['updated']} 수집, 모집 중 {len(open_items)}건 중 {config['media']}로 신청할 수 있는 {shown}건"
          + (" (방문은 설정한 지역만)" if config["regions"] else ""))
    for key, name, _ in rank.SECTIONS:
        print(f"\n[{name}] {len(groups[key])}건")
        for item in groups[key][:5]:
            print(f"  {item['rate']:6.1f}대 1  {item['deadline']}  {item['title']}\n            {item['url']}")
    print(f"\n전체 목록: {REPORT}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="campaign_finder", description=__doc__)
    parser.add_argument("command", choices=["update", "show"], help="update: 새로 수집, show: 저장된 목록 다시 보기")
    command = parser.parse_args(argv).command
    config = json.loads((HERE / "config.json").read_text(encoding="utf-8"))
    store = json.loads(STORE.read_text(encoding="utf-8")) if STORE.exists() else {}
    now = datetime.now(KST)
    if command == "update":
        print("링블에서 읽는 중입니다. 2초 간격으로 요청해서 몇 분 걸립니다.")
        try:
            store = update(Client(ringble.BASE), store, config, now)
        except (SiteRefused, ringble.LayoutChanged, urllib.error.URLError, TimeoutError) as error:
            print(f"수집하지 못했습니다. 저장된 목록은 그대로 둡니다.\n{error}", file=sys.stderr)
            return 1
        save(STORE, json.dumps(store, ensure_ascii=False, indent=1))
    if not store:
        print("저장된 목록이 없습니다. 먼저 update를 실행하세요.", file=sys.stderr)
        return 1
    show(store, config, now.date())
    return 0


if __name__ == "__main__":
    sys.exit(main())
