"""글자 없이 생성된 이미지 위에 한글을 '마지막에' 폰트로 합성한다.

이미지 모델은 한글 글자를 자주 깨뜨린다 (실제 블로그 썸네일에서 '가족돌봄운직', '교육치리부부' 같은
오탈자가 확인됨). 그래서 이미지 = 그림만, 글자 = Pretendard 폰트로 픽셀 단위 렌더링.
"""
from __future__ import annotations

import io
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .config import FONTS_DIR

YELLOW = (255, 216, 77)
WHITE = (255, 255, 255)
INK = (20, 22, 28)

_MAC_FALLBACK = "/System/Library/Fonts/AppleSDGothicNeo.ttc"
_WEIGHT_INDEX = {"Medium": 3, "Bold": 6, "ExtraBold": 8}  # AppleSDGothicNeo.ttc 내부 순서


def font(weight: str, size: int) -> ImageFont.FreeTypeFont:
    p = FONTS_DIR / f"Pretendard-{weight}.otf"
    if p.exists():
        return ImageFont.truetype(str(p), size)
    if Path(_MAC_FALLBACK).exists():
        return ImageFont.truetype(_MAC_FALLBACK, size, index=_WEIGHT_INDEX.get(weight, 0))
    raise FileNotFoundError("한글 폰트가 없습니다. `bash setup.sh` 로 Pretendard 를 내려받으세요.")


def _fit(text: str, weight: str, max_w: int, start: int, min_size: int = 20) -> ImageFont.FreeTypeFont:
    size = start
    while size > min_size:
        f = font(weight, size)
        if f.getlength(text) <= max_w:
            return f
        size -= 2
    return font(weight, min_size)


def _segments(line: str, highlights: list[str]) -> list[tuple[str, bool]]:
    """line 을 (텍스트, 강조여부) 조각으로 나눈다."""
    marks = [False] * len(line)
    for h in highlights or []:
        h = h.strip()
        if not h:
            continue
        start = line.find(h)
        while start >= 0:
            for i in range(start, start + len(h)):
                marks[i] = True
            start = line.find(h, start + len(h))
    segs: list[tuple[str, bool]] = []
    for ch, m in zip(line, marks):
        if segs and segs[-1][1] == m:
            segs[-1] = (segs[-1][0] + ch, m)
        else:
            segs.append((ch, m))
    return segs


def _draw_line(img: Image.Image, y: int, line: str, highlights: list[str], f: ImageFont.FreeTypeFont,
               base=WHITE, accent=YELLOW) -> int:
    """가운데 정렬 + 부드러운 그림자 + 얇은 외곽선. 다음 줄 y 반환."""
    W = img.width
    total = f.getlength(line)
    x = (W - total) / 2
    shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.text((x + 3, y + 5), line, font=f, fill=(0, 0, 0, 170))
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(6)))
    d = ImageDraw.Draw(img)
    stroke = max(2, f.size // 22)
    for seg, hl in _segments(line, highlights):
        d.text((x, y), seg, font=f, fill=accent if hl else base, stroke_width=stroke, stroke_fill=INK)
        x += f.getlength(seg)
    asc, desc = f.getmetrics()
    return y + asc + desc + int(f.size * 0.12)


def _vertical_gradient(size: tuple[int, int], top_alpha: int, bottom_alpha: int, start: float, end: float) -> Image.Image:
    W, H = size
    grad = Image.new("L", (1, H), 0)
    for yy in range(H):
        t = yy / H
        if t < start:
            a = top_alpha
        elif t > end:
            a = bottom_alpha
        else:
            k = (t - start) / (end - start)
            a = int(top_alpha + (bottom_alpha - top_alpha) * k)
        grad.putpixel((0, yy), a)
    alpha = grad.resize((W, H))
    layer = Image.new("RGBA", (W, H), (10, 12, 18, 255))
    layer.putalpha(alpha)
    return layer


def compose_thumbnail(bg_bytes: bytes, thumb: dict, brand: str) -> bytes:
    """정사각 대표 썸네일: 위쪽 제목 3줄 + 아래 브랜드 띠."""
    img = Image.open(io.BytesIO(bg_bytes)).convert("RGBA")
    W, H = img.size
    img.alpha_composite(_vertical_gradient(img.size, 200, 0, 0.0, 0.48))
    img.alpha_composite(_vertical_gradient(img.size, 0, 210, 0.78, 1.0))

    pad = int(W * 0.07)
    y = int(H * 0.06)
    kf = _fit(thumb["kicker"], "Medium", W - 2 * pad, int(W * 0.045))
    y = _draw_line(img, y, thumb["kicker"], [], kf)
    y += int(H * 0.01)
    big = min(int(W * 0.095), _fit(thumb["line1"], "ExtraBold", W - 2 * pad, int(W * 0.095)).size,
              _fit(thumb["line2"], "ExtraBold", W - 2 * pad, int(W * 0.095)).size)
    bf = font("ExtraBold", big)
    y = _draw_line(img, y, thumb["line1"], thumb.get("highlights", []), bf)
    _draw_line(img, y, thumb["line2"], thumb.get("highlights", []), bf)

    # 하단: 푸터 문구 + 브랜드
    ff = _fit(thumb["footer"], "Bold", W - 2 * pad, int(W * 0.05))
    asc, desc = ff.getmetrics()
    fy = H - int(H * 0.06) - (asc + desc) - int(W * 0.035)
    _draw_line(img, fy, thumb["footer"], [], ff)
    bfnt = font("Medium", int(W * 0.026))
    d = ImageDraw.Draw(img)
    bw = bfnt.getlength(brand)
    d.text(((W - bw) / 2, H - int(H * 0.055)), brand, font=bfnt, fill=(235, 235, 235))

    out = io.BytesIO()
    img.convert("RGB").save(out, "PNG", optimize=True)
    return out.getvalue()


def compose_body_image(bg_bytes: bytes, label: str) -> bytes:
    """본문 이미지: 좌하단 둥근 라벨 하나만."""
    img = Image.open(io.BytesIO(bg_bytes)).convert("RGBA")
    W, H = img.size
    if label.strip():
        f = _fit(label, "Bold", int(W * 0.6), int(W * 0.036))
        tw = f.getlength(label)
        asc, desc = f.getmetrics()
        px, py = int(f.size * 0.8), int(f.size * 0.45)
        x0, y1 = int(W * 0.04), H - int(H * 0.05)
        y0 = y1 - (asc + desc) - 2 * py
        x1 = x0 + int(tw) + 2 * px
        layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)
        ld.rounded_rectangle((x0, y0, x1, y1), radius=(y1 - y0) // 2, fill=(15, 17, 24, 215))
        img.alpha_composite(layer)
        d = ImageDraw.Draw(img)
        d.ellipse((x0 + px * 0.45 - 6, (y0 + y1) / 2 - 6, x0 + px * 0.45 + 6, (y0 + y1) / 2 + 6), fill=YELLOW)
        d.text((x0 + px + 4, y0 + py), label, font=f, fill=WHITE)
    out = io.BytesIO()
    img.convert("RGB").save(out, "PNG", optimize=True)
    return out.getvalue()
