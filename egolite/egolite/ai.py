"""OpenAI 호출: 모델 자동 선택 → ① 웹검색 리서치 → ② 구조화 원고 작성 → ③ 이미지 생성.

원칙
- 숫자·날짜·금액·자격요건은 ①에서 웹검색으로 확보한 근거(출처 URL)만 쓴다. 지어내지 않는다.
- 이미지는 글자 없이 생성한다. 한글은 이미지 모델이 깨뜨리므로 overlay.py 에서 폰트로 합성한다.
"""
from __future__ import annotations

import base64
import json
import logging
from datetime import datetime

from openai import OpenAI

from . import factcheck, history

log = logging.getLogger("egolite.ai")

_client: OpenAI | None = None
_model_cache: dict[str, str] = {}


def client() -> OpenAI:
    global _client
    if _client is None:
        _client = OpenAI()  # OPENAI_API_KEY 는 .env 에서 로드됨
    return _client


def resolve_model(kind: str, prefs: list[str]) -> str:
    """config 의 선호 목록 중 이 API 키로 실제 쓸 수 있는 첫 모델."""
    if kind in _model_cache:
        return _model_cache[kind]
    available = {m.id for m in client().models.list()}
    for m in prefs:
        if m in available:
            _model_cache[kind] = m
            log.info("%s 모델: %s", kind, m)
            return m
    hint = sorted(a for a in available if ("image" in a) == (kind == "image") and a.startswith("gpt"))
    raise RuntimeError(f"{kind} 모델을 찾지 못했습니다. config.yaml models.{kind} 에 다음 중 하나를 넣으세요: {hint[-15:]}")


# ───────────────────────── ① 리서치 ─────────────────────────

def research(cfg, slot: dict, recent_titles: list[str], today: datetime, series_day: int | None) -> dict:
    model = resolve_model("text", cfg.models["text"])
    tool: dict = {"type": "web_search", "search_context_size": "high",
                  "user_location": {"type": "approximate", "country": "KR", "city": "Seoul",
                                    "timezone": "Asia/Seoul"}}
    if slot.get("research_domains"):
        tool["filters"] = {"allowed_domains": slot["research_domains"]}

    recent = "\n".join(f"- {t}" for t in recent_titles[:40]) or "(없음)"
    series = f"\n이번 글은 연재 'Day {series_day}' 회차입니다." if series_day else ""
    prompt = f"""오늘은 {today:%Y년 %m월 %d일 (%a)}, 한국 시간 기준입니다.
네이버 블로그 '{slot['category_name']}' 카테고리에 올릴 글 1편의 주제를 정하고 사실 근거를 수집하세요.

[컨셉] {slot['concept'].strip()}
[독자] {slot['audience']}{series}

[이미 발행한 글 — 같은 주제·같은 정책은 피할 것]
{recent}

규칙
1. 반드시 웹검색으로 오늘 기준 유효한 최신 정보를 확인하세요. 종료된 정책·지난 신청기간은 고르지 마세요.
2. 금액·비율·기간·자격요건·신청처 등 모든 수치는 출처 페이지에 실제로 적힌 값만 적으세요. 추정 금지.
3. 공식 기관(정부·공공기관) 페이지를 우선 출처로 삼으세요.

아래 JSON 하나만 출력하세요 (코드블록 없이):
{{"topic": "주제 한 줄", "angle": "이 글만의 관점", "keywords": ["검색 키워드 3~5개"],
  "facts": [{{"fact": "확인된 사실 한 문장(수치 포함)", "source_title": "...", "source_url": "https://..."}}],
  "caveats": ["확인이 안 됐거나 바뀔 수 있는 부분"]}}"""

    resp = client().responses.create(
        model=model,
        tools=[tool],
        input=prompt,
        include=["web_search_call.action.sources"],
    )
    text = resp.output_text.strip()
    data = _parse_json(text)
    # 본문 텍스트에 붙은 url_citation 도 출처 목록에 합친다
    cited, visited = [], []
    for item in resp.output:
        action = getattr(item, "action", None)      # 웹검색이 실제로 돌려주거나 연 페이지
        visited += [s.url for s in getattr(action, "sources", None) or []]
        if getattr(action, "url", None):
            visited.append(action.url)
        for c in getattr(item, "content", None) or []:
            for a in getattr(c, "annotations", None) or []:
                if getattr(a, "type", "") == "url_citation":
                    cited.append({"title": a.title, "url": a.url})
    visited += [c["url"] for c in cited]
    facts, dropped = factcheck.sourced_facts(data.get("facts") or [], visited, slot.get("research_domains") or [])
    for f in dropped:
        log.warning("출처를 확인할 수 없어 버린 사실: %s (%s)", f.get("fact"), f.get("source_url"))
    data["facts"] = facts
    if not facts:
        raise RuntimeError("출처가 확인된 근거(facts)가 없습니다. 발행을 중단합니다.")
    data["citations"] = _dedupe_sources(
        [{"title": f.get("source_title", ""), "url": f.get("source_url", "")} for f in facts] + cited
    )
    return data


# ───────────────────────── ② 원고 ─────────────────────────

_POST_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["title", "thumbnail", "intro", "sections", "closing", "hashtags", "calculations"],
    "properties": {
        "title": {"type": "string", "description": "말머리·이모지 포함 최종 제목 (40~60자)"},
        "thumbnail": {
            "type": "object", "additionalProperties": False,
            "required": ["kicker", "line1", "line2", "highlights", "footer"],
            "properties": {
                "kicker": {"type": "string", "description": "맨 위 작은 문구, 예: [시니어] 부모님 대신 신청하는 법 (18자 이내)"},
                "line1": {"type": "string", "description": "큰 제목 1줄 (12자 이내, 이모지 금지)"},
                "line2": {"type": "string", "description": "큰 제목 2줄 (12자 이내, 이모지 금지)"},
                "highlights": {"type": "array", "items": {"type": "string"},
                               "description": "line1/line2 안에서 노란색으로 강조할 단어 (그대로 포함된 부분 문자열)"},
                "footer": {"type": "string", "description": "하단 한 줄 (24자 이내, 이모지 금지)"},
            },
        },
        "intro": {"type": "array", "items": {"type": "string"}, "description": "도입 문단들"},
        "sections": {
            "type": "array",
            "items": {
                "type": "object", "additionalProperties": False,
                "required": ["heading", "paragraphs", "bullets", "table", "image"],
                "properties": {
                    "heading": {"type": "string"},
                    "paragraphs": {"type": "array", "items": {"type": "string"}},
                    "bullets": {"type": "array", "items": {"type": "string"}},
                    "table": {
                        "anyOf": [{"type": "null"}, {
                            "type": "object", "additionalProperties": False,
                            "required": ["headers", "rows"],
                            "properties": {
                                "headers": {"type": "array", "items": {"type": "string"}},
                                "rows": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}},
                            },
                        }]
                    },
                    "image": {
                        "anyOf": [{"type": "null"}, {
                            "type": "object", "additionalProperties": False,
                            "required": ["scene", "label"],
                            "properties": {
                                "scene": {"type": "string", "description": "이미지 장면 묘사 (영어). 글자·숫자·로고·화면 속 텍스트 없음"},
                                "label": {"type": "string", "description": "이미지 위에 합성할 짧은 한글 라벨 (14자 이내)"},
                            },
                        }]
                    },
                },
            },
        },
        "closing": {"type": "array", "items": {"type": "string"}},
        "hashtags": {"type": "array", "items": {"type": "string"}, "description": "# 없이 10~14개"},
        "calculations": {
            "type": "array",
            "description": "검증된 사실의 수치로 직접 계산해 본문에 쓴 값 전부. 없으면 빈 배열",
            "items": {
                "type": "object", "additionalProperties": False,
                "required": ["expression", "result", "unit"],
                "properties": {
                    "expression": {"type": "string", "description": "숫자와 + - * / ( ) 만. 예: 4500*20"},
                    "result": {"type": "number", "description": "계산 결과. 만 단위로 줄이지 않은 값. 예: 90000"},
                    "unit": {"type": "string", "description": "원, %, 시간 등"},
                },
            },
        },
    },
}

_VOICE = """[블로그 정체성 — 실제 블로그 분석 결과]
- 블로그: '움비의 독립로그 : 2030 자취 & 재테크 전략', 필자 닉네임 '움비 IT자취러'
- 첫 인사: "안녕하세요, 데이터로 경제 독립을 설계하는 움비입니다. 🏙️" 다음 줄에 오늘 날짜·요일을 언급
- IT 개발자 은유를 자연스럽게 섞는다: 디버깅, 프로토콜, 스캔, 패치, 버그, 알고리즘, 로그, 최적화
- 구조: 1. Reality(문제 제기) → 2. Logic(데이터·표) → 3. Optimization(실행 전략) → 📝 마무리하며
- 섹션 제목에 이모지 1개 (🛠️ ✨ 💡 📊 🛡️ 등), 본문은 짧은 문단, 존댓말
- 마무리: 응원 멘트 + "움비가 응원합니다! 😊🚀" 톤"""


def write_post(cfg, slot: dict, research_data: dict, today: datetime, series_day: int | None,
               problems: list[str] | None = None) -> dict:
    """problems: 직전 원고가 검사에서 걸린 이유 (다시 쓸 때 알려준다)."""
    model = resolve_model("text", cfg.models["text"])
    n_img = int(cfg.post.get("body_images", 2))
    title_rule = f'제목은 반드시 "{title_prefix(slot, series_day)}" 로 시작'
    prompt = f"""{_VOICE}

[오늘] {today:%Y년 %m월 %d일 %A}
[카테고리] {slot['category_name']} / 독자: {slot['audience']}
[주제] {research_data['topic']}
[관점] {research_data.get('angle', '')}
[검증된 사실 — 이 안의 수치만 사용]
{json.dumps(research_data['facts'], ensure_ascii=False, indent=1)}
[주의] {json.dumps(research_data.get('caveats', []), ensure_ascii=False)}

작성 규칙
- {title_rule}, 끝에 이모지 2개.
- 본문 전체 {cfg.post.get('min_chars', 2500)}자 이상. 섹션 3~4개, 그중 1개 이상은 표(table) 포함.
- 위 '검증된 사실'에 없는 금액·날짜·비율은 쓰지 말 것. 불확실하면 "공고문 확인 필요"라고 쓴다.
  "5분이면 끝" 같은 비유적인 숫자도 쓰지 말 것. 금액은 한글이 아닌 아라비아 숫자로 쓴다 (예: 20만 원).
- 사실의 수치로 계산한 값(월 절감액 등)을 쓰려면 calculations 에 계산식을 모두 적을 것.
  프로그램이 모든 숫자를 사실·계산식과 대조하며, 하나라도 맞지 않으면 발행하지 않는다.
- 정확히 {n_img}개 섹션에만 image 를 넣고 나머지는 null. scene 은 영어로, 인물·장소·조명·구도 묘사.
  scene 에 글자·숫자·간판·화면 속 UI 텍스트·로고를 절대 넣지 말 것.
- 출처 링크는 본문에 쓰지 말 것 (프로그램이 자동으로 '참고 자료' 섹션을 붙임).
- hashtags 에 '움비' 와 카테고리 관련 태그 포함."""
    if problems:
        prompt += "\n\n[직전 원고가 아래 이유로 반려됨. 모두 고쳐서 다시 작성]\n" + "\n".join(f"- {p}" for p in problems[:30])

    resp = client().responses.create(
        model=model,
        input=prompt,
        text={"format": {"type": "json_schema", "name": "naver_post", "schema": _POST_SCHEMA, "strict": True}},
    )
    post = json.loads(resp.output_text)
    post["sources"] = research_data["citations"]
    post["topic"] = research_data["topic"]
    return post


def title_prefix(slot: dict, series_day: int | None) -> str:
    return slot["series"]["title_prefix"].format(day=series_day) if series_day else f"[{slot['tag']}]"


def check(slot: dict, post: dict, research_data: dict, titles: list[str], today: datetime,
          series_day: int | None) -> list[str]:
    """발행하면 안 되는 이유 목록 (비어 있으면 통과)."""
    prefix = title_prefix(slot, series_day)
    context = " / ".join([f"{today:%Y}년 {today.month}월 {today.day}일", prefix, slot["category_name"], slot["tag"],
                          slot["audience"], slot["concept"]])
    if series_day:
        context += f" / {series_day}일 / {series_day}번째 / {series_day}회"
    problems = factcheck.check_post(post, research_data["facts"], context)
    if not post["title"].startswith(prefix.strip()):
        problems.append(f"제목이 '{prefix.strip()}' 로 시작하지 않음")   # 연재 회차 계산이 제목에 의존한다
    if any(history.same_title(post["title"], t) for t in titles):
        problems.append("이미 발행한 글과 제목이 같음")
    return problems


# ───────────────────────── ③ 이미지 ─────────────────────────

_NO_TEXT = ("Absolutely no text, letters, numbers, captions, signage, watermarks, logos or UI text anywhere "
            "in the image. Any phone or laptop screens show only abstract shapes and colors. "
            "Leave clean, uncluttered space where text can be added later.")


def generate_image(cfg, scene: str, style: str, size: str, composition: str) -> bytes:
    model = resolve_model("image", cfg.models["image"])
    prompt = (f"{scene}\nStyle: {style}. Photorealistic editorial photo for a Korean lifestyle finance blog, "
              f"natural colors, high detail, Korean people and Korean everyday settings.\n"
              f"Composition: {composition}\n{_NO_TEXT}")
    resp = client().images.generate(model=model, prompt=prompt, size=size,
                                    quality=cfg.models.get("image_quality", "high"), n=1)
    return base64.b64decode(resp.data[0].b64_json)


# ───────────────────────── util ─────────────────────────

def _parse_json(text: str) -> dict:
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1].rsplit("```", 1)[0]
    s, e = t.find("{"), t.rfind("}")
    if s < 0 or e < 0:
        raise RuntimeError(f"JSON 응답을 해석할 수 없습니다: {text[:300]}")
    return json.loads(t[s:e + 1])


def _dedupe_sources(items: list[dict]) -> list[dict]:
    seen, out = set(), []
    for it in items:
        url = (it.get("url") or "").strip()
        if not url.startswith("http") or factcheck.url_key(url) in seen:
            continue
        seen.add(factcheck.url_key(url))
        out.append({"title": (it.get("title") or url).strip(), "url": url})
    return out
