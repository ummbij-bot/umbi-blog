#!/usr/bin/env bash
# 에고라이트 설치 (macOS). 사용: cd egolite && bash setup.sh
set -euo pipefail
cd "$(dirname "$0")"

PY=${PYTHON:-python3}
"$PY" -c 'import sys; assert sys.version_info >= (3,10), "Python 3.10 이상 필요"'
[ -d .venv ] || "$PY" -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt
# 맥에 Chrome 이 없을 때를 대비해 내장 Chromium 도 설치
.venv/bin/python -m playwright install chromium

# 한글 합성용 Pretendard 폰트 (SIL OFL 1.1)
mkdir -p fonts
BASE=https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/packages/pretendard/dist/public/static
for w in Medium Bold ExtraBold; do
  [ -f "fonts/Pretendard-$w.otf" ] || curl -fsSL -o "fonts/Pretendard-$w.otf" "$BASE/Pretendard-$w.otf"
done

[ -f .env ] || { cp .env.example .env; chmod 600 .env; echo "👉 .env 파일에 OPENAI_API_KEY 를 넣어주세요."; }
echo "✅ 설치 완료. 다음: .venv/bin/python -m egolite login"
