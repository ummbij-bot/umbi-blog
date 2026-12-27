"""출처 없는 수치 차단: 원고의 모든 숫자를 리서치 근거와 코드로 대조한다.

프롬프트로 "지어내지 말라"고 부탁하는 것만으로는 막을 수 없으므로 발행 전에 기계적으로 검사한다.
- 원고의 숫자는 (값, 단위)로 정규화해 비교한다. "20만 원" 과 "200,000원" 은 같고, "30%" 와 "30만 원" 은 다르다.
- 근거에 없는 숫자는 calculations 에 계산식이 있고, 그 식이 근거의 수치에서 출발해 실제로 맞을 때만 허용한다.
한계: 근거 문장이 출처 페이지와 정말 일치하는지는 검사하지 못한다 (AI 가 페이지를 잘못 읽는 경우).
"""
from __future__ import annotations

import ast
import operator
import re
import unicodedata
from urllib.parse import urlsplit

Num = tuple[float, str]

_SCALE = {"천": 1e3, "만": 1e4, "십만": 1e5, "백만": 1e6, "천만": 1e7, "억": 1e8, "조": 1e12}
_N = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_S = r"(?:천만|백만|십만|조|억|만|천)"
_UNITS = ("퍼센트포인트|퍼센트|프로|%p|%|원|년|개월|월|일|주|세|시간|시|분기|분|초|명|인|회|배|kwh|kg|km|gb|mb|g|l|m"
          "|단계|가지|번째|번|개|곳|줄|편|잔|장|건|위|차|호|층|평|끼|끼니|박|대|살")
_NUM = re.compile(rf"(?P<body>{_N}\s*{_S}(?:\s*{_N}\s*{_S})*(?:\s*{_N}(?=\s*원))?|{_N})\s*(?P<unit>{_UNITS})?", re.I)
_PART = re.compile(rf"({_N})\s*({_S})?")
_DATE = re.compile(r"(?<!\d)(20\d{2})\s*[.\-/]\s*(\d{1,2})(?:\s*[.\-/]\s*(\d{1,2}))?(?!\d)")
_ALIAS = {"퍼센트": "%", "프로": "%", "퍼센트포인트": "%p", "살": "세"}
_RANGE = re.compile(r"\s*[~∼〜\-–—]\s*(?:만\s*)?$")
# 숫자 없이 한글로만 쓴 금액 ("오십만 원"): 근거와 대조할 수 없으므로 아라비아 숫자로 쓰게 한다.
_HANGUL_WON = re.compile(r"(?<![가-힣])((?:수\s*)?[일이삼사오육칠팔구십백천만억]*[십백천만억])\s*원(?![가-힣])|"
                         r"(?<![가-힣])((?:수\s*)?[일이삼사오육칠팔구십백천만억]*[십백천만억])\s*원(?=[을은이의에도씩만짜정대])")
# 글의 구조를 세는 말. 10 이하이면 사실 주장이 아니라고 본다.
_STRUCTURAL = {"", "단계", "가지", "번째", "번", "개", "줄", "편", "대"}
_MULTIPLIER_UNITS = {"", "일", "주", "회", "번", "개월", "월", "잔", "끼", "개"}


def _clean(text: str) -> str:
    text = re.sub(r"\d\ufe0f?\u20e3", " ", text)          # 1️⃣ 같은 번호 이모지
    return unicodedata.normalize("NFKC", text)


def _value(body: str) -> float:
    return sum(float(n.replace(",", "")) * _SCALE.get(s, 1) for n, s in _PART.findall(body))


def numbers(text: str) -> list[tuple[Num, str]]:
    """[( (값, 단위), 원문 ), ...]"""
    text = _clean(text)
    out: list[tuple[Num, str]] = []

    def date(m: re.Match) -> str:
        for v, u in zip(m.groups(), ("년", "월", "일")):
            if v:
                out.append(((float(v), u), m.group(0)))
        return " · "

    text = _DATE.sub(date, text)
    ms = list(_NUM.finditer(text))
    units = [_ALIAS.get((m["unit"] or "").lower(), (m["unit"] or "").lower()) for m in ms]
    scales = [_S_TAIL.search(m["body"]) for m in ms]
    for i in range(len(ms) - 2, -1, -1):                   # "19~34세", "10~20만 원": 뒤쪽 단위를 앞에도 적용
        if not units[i] and _RANGE.fullmatch(text[ms[i].end():ms[i + 1].start()]):
            units[i] = units[i + 1]
            if not scales[i] and scales[i + 1]:
                scales[i] = scales[i + 1]
    for m, u, s in zip(ms, units, scales):
        v = _value(m["body"])
        if s and not _S_TAIL.search(m["body"]):
            v *= _SCALE[s.group(1)]
        out.append(((round(v, 6), u), m.group(0).strip()))
    return out


_S_TAIL = re.compile(rf"({_S})\s*$")


def _match(n: Num, known: set[Num]) -> bool:
    if n in known:
        return True
    # "20만" 과 "20만 원" 처럼 큰 수에서 단위를 생략한 경우만 단위 차이를 봐준다
    return n[0] >= 1000 and any(v == n[0] and "" in (u, n[1]) for v, u in known)


# ───────────────────────── 계산식 ─────────────────────────

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}


def _evaluate(expr: str) -> tuple[float, list[float]]:
    """사칙연산만 허용하는 계산기. (결과, 피연산자 목록)"""
    operands: list[float] = []

    def go(node):
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](go(node.left), go(node.right))
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            operands.append(float(node.value))
            return float(node.value)
        raise ValueError("사칙연산이 아닌 식")

    if len(expr) > 200:
        raise ValueError("식이 너무 김")
    expr = _clean(expr).replace(",", "").replace("×", "*").replace("÷", "/")
    return go(ast.parse(expr.strip(), mode="eval").body), operands


def verified_calculations(calcs: list[dict], known: set[Num], facts: set[Num]) -> tuple[set[Num], list[str]]:
    """맞는 계산의 결과 값과 문제 목록. 식에는 리서치 근거(facts)에서 온 금액·비율 등이 하나는 있어야 한다."""
    anchors = {v for v, u in facts if u not in ("년", "월", "일") and (v > 31 or u in ("원", "%"))}
    ok: set[Num] = set()
    problems: list[str] = []
    for c in calcs or []:
        expr = str(c.get("expression", ""))
        try:
            value, operands = _evaluate(expr)
            result = float(c["result"])
        except (ValueError, SyntaxError, ZeroDivisionError, KeyError, TypeError, RecursionError) as e:
            problems.append(f"계산식 오류: {expr} ({e})")
            continue
        values = {v for v, _ in known | ok} | {round(v / 100, 6) for v, u in known | ok if u == "%"}
        base = anchors | {round(v / 100, 6) for v, u in facts if u == "%"} | {v for v, _ in ok if v > 31}
        # 30일, 12개월, 주 3회 같은 곱하는 횟수는 근거가 없어도 되지만, 그 밖의 값은 근거에 있어야 한다.
        unknown = [o for o in operands if o not in values and not (o == int(o) and 1 <= o <= 31 or o in (52, 100, 365))]
        if unknown or not any(o in base for o in operands):
            problems.append(f"근거 없는 값으로 계산함: {expr}")
        elif abs(value - result) > max(0.5, abs(value) * 0.005):
            problems.append(f"계산 결과가 틀림: {expr} = {value:g} (원고는 {result:g})")
        else:
            unit = str(c.get("unit", "")).strip().lower()
            ok.add((round(result, 6), _ALIAS.get(unit, unit)))
            ok |= {(o, u) for o in operands if o <= 31 or o in (52, 100, 365) for u in _MULTIPLIER_UNITS}
    return ok, problems


# ───────────────────────── 원고 검사 ─────────────────────────

def _texts(post: dict):
    """(위치, 글, 표 안의 값인가)"""
    yield "제목", post["title"], False
    for k in ("kicker", "line1", "line2", "footer"):
        yield "썸네일", post["thumbnail"][k], False
    for x in post["intro"]:
        yield "도입", x, False
    for s in post["sections"]:
        yield "소제목", s["heading"], False
        for x in [*s["paragraphs"], *s["bullets"]]:
            yield s["heading"], x, False
        if s.get("table"):
            for h in s["table"]["headers"]:
                yield "표", h, False
            for r in s["table"]["rows"]:
                for i, c in enumerate(r):
                    yield "표", c, i > 0
        if s.get("image"):
            yield "이미지 라벨", s["image"]["label"], False
    for x in post["closing"]:
        yield "마무리", x, False
    for x in post["hashtags"]:
        yield "해시태그", x, False


def check_post(post: dict, facts: list[dict], context: str = "") -> list[str]:
    """근거 없는 수치 목록 (비어 있으면 통과). context: 오늘 날짜·연재 회차·설정 파일의 컨셉처럼 이미 확정된 글."""
    from_facts = {n for f in facts for n, _ in numbers(f["fact"])}
    known = from_facts | {n for n, _ in numbers(context)}
    calc, problems = verified_calculations(post.get("calculations", []), known, from_facts)
    known |= calc
    for where, text, in_table in _texts(post):
        for (v, u), raw in numbers(text):
            if _match((v, u), known):
                continue
            if v <= 10 and v == int(v) and u in _STRUCTURAL and not in_table:
                continue
            if (v, u) == (1, "인") or (v, u) == (2030, ""):   # 1인 가구, 2030 세대
                continue
            problems.append(f"근거 없는 수치 '{raw}' ({where}: {text[:60]})")
        for m in _HANGUL_WON.finditer(_clean(text)):
            if not _clean(text)[:m.start()].rstrip()[-1:].isdigit():
                problems.append(f"한글로 쓴 금액 '{m.group(0)}' 은 확인할 수 없음 ({where})")
    return list(dict.fromkeys(problems))


# ───────────────────────── 출처 검사 ─────────────────────────

def url_key(url: str) -> str:
    """utm·앵커·끝 슬래시·www 차이를 무시한 비교용 키."""
    try:
        p = urlsplit(url.strip())
    except ValueError:
        return ""
    if p.scheme not in ("http", "https") or not p.hostname:
        return ""
    q = "&".join(sorted(x for x in p.query.split("&") if x and not x.startswith("utm_")))
    return f"{p.hostname.removeprefix('www.')}{p.path.rstrip('/')}" + (f"?{q}" if q else "")


def allowed_domain(url: str, domains: list[str]) -> bool:
    host = urlsplit(url).hostname or ""
    return not domains or any(host == d or host.endswith("." + d) for d in domains)


def sourced_facts(facts: list[dict], visited: list[str], domains: list[str]) -> tuple[list[dict], list[dict]]:
    """웹검색이 실제로 돌려준 URL 을 출처로 단 사실만 남긴다. (통과, 탈락)"""
    seen = {url_key(u) for u in visited} - {""}
    good, bad = [], []
    for f in facts:
        url = str(f.get("source_url") or "")
        ok = f.get("fact") and url_key(url) in seen and allowed_domain(url, domains)
        (good if ok else bad).append(f)
    return good, bad
