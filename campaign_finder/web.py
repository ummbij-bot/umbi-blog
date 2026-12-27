"""robots.txt를 지키는 느린 HTTP 읽기 도구."""
from __future__ import annotations

import re
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

USER_AGENT = "umbi-campaign-finder/1.0"


class SiteRefused(Exception):
    """사이트가 접근을 거절했거나 robots.txt가 허용하지 않는 경우."""


class Robots:
    """가장 길게 일치하는 규칙을 따르는 robots.txt 해석기 (RFC 9309).

    urllib.robotparser는 먼저 나온 규칙을 따르므로, 링블처럼 `Allow: /`가 맨 위에 있으면
    뒤의 Disallow를 전부 무시한다. 그래서 직접 해석한다.
    """

    def __init__(self, text: str, agent: str = USER_AGENT):
        groups: dict[str, list[tuple[str, bool]]] = {}
        current: list[str] = []
        in_rules = False
        for line in text.splitlines():
            key, sep, value = line.split("#", 1)[0].partition(":")
            if not sep:
                continue
            key, value = key.strip().lower(), value.strip()
            if key == "user-agent":
                if in_rules:
                    current, in_rules = [], False
                current.append(value.lower())
                groups.setdefault(value.lower(), [])
            elif key in ("allow", "disallow"):
                in_rules = True
                if value:
                    for name in current:
                        groups[name].append((value, key == "allow"))
        token = agent.split("/")[0].lower()
        self.rules = groups.get(token, groups.get("*", []))

    def allows(self, url: str) -> bool:
        parts = urlsplit(url)
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        best_length, allowed = -1, True
        for pattern, allow in self.rules:
            regex = re.escape(pattern).replace(r"\*", ".*")
            if regex.endswith(r"\$"):
                regex = regex[:-2] + "$"
            if re.match(regex, path) and (
                len(pattern) > best_length or (len(pattern) == best_length and allow)
            ):
                best_length, allowed = len(pattern), allow
        return allowed


class Client:
    def __init__(self, base: str, delay: float = 2.0):
        self.base = base
        self.delay = delay
        self._last = 0.0
        self._robots: Robots | None = None

    def _read(self, url: str) -> str:
        wait = self.delay - (time.monotonic() - self._last)
        if self._last and wait > 0:
            time.sleep(wait)
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=40) as response:
                if urlsplit(response.url).netloc != urlsplit(self.base).netloc:
                    raise SiteRefused(f"다른 사이트로 이동됨: {response.url}")
                return response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as error:
            raise SiteRefused(f"HTTP {error.code}: {url}") from error
        finally:
            self._last = time.monotonic()

    def get(self, path: str) -> str:
        if self._robots is None:
            # robots.txt를 읽지 못하면 허용 여부를 알 수 없으므로 수집하지 않는다.
            self._robots = Robots(self._read(self.base + "/robots.txt"))
        url = self.base + path
        if not self._robots.allows(url):
            raise SiteRefused(f"robots.txt가 허용하지 않음: {url}")
        return self._read(url)
