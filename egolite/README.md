# 에고라이트 (EgoLite) — 네이버 블로그 자동 발행

매일 정해진 시각에 **서로 다른 3개 컨셉**의 글을 만들어 [움비의 독립로그](https://blog.naver.com/umbis_)에 자동으로 올립니다.

```
실제 블로그 데이터 조회 ─▶ 웹검색 리서치(공식 출처) ─▶ 원고 작성(ChatGPT)
      │ 중복 주제 회피, 'Day 44' 연재 번호              │ 수치는 출처 있는 것만
      ▼                                                 ▼
이미지 생성(ChatGPT 이미지, 글자 없이) ─▶ 한글은 마지막에 폰트로 합성 ─▶ 스마트에디터 자동 입력·발행
                                          (깨짐 방지, Pretendard)        (맥 Chrome, launchd 매일 실행)
```

## 기본 슬롯 (config.yaml)

| 시각 | 카테고리 | 컨셉 |
|---|---|---|
| 07:40 | [2026 정부지원 정책] | 지금 신청 가능한 청년 지원정책 — 정부 공식 사이트만 검색 |
| 12:20 | [나의 경제 독립기] | `[절약 100일] Day N` 연재 — 최근 글 기준으로 회차 번호 자동 계산 (현재 Day 44부터) |
| 20:10 | [시니어 라이프] | 부모님을 위한 돌봄·연금·건강 제도 — 자녀가 대신 신청하는 가이드 |

카테고리·시각·컨셉은 `config.yaml`에서 바꾸면 됩니다 (`[슬기로운 돈관리]`=2, `[청년 경제 지식 사전]`=3).

> **⚠️ 다른 자동 발행과 함께 켜지 마세요.** EgoLite는 맥의 기존 자동 발행 `UmbiBlog`를 대체합니다.
> `--dry-run` 시험을 마친 뒤 `UmbiBlog` 예약을 먼저 끄고 나서 `schedule install`을 실행하세요. EgoLite는 다른 프로그램의 발행 기록을 알지 못해, 둘 다 켜면 하루 발행량이 늘고 주제나 연재 회차가 겹칩니다.

## 설치 (맥, 최초 1회)

```bash
cd umbi-blog/egolite
bash setup.sh
```

1. `.env` 파일에 `OPENAI_API_KEY=sk-...` 입력 ([API 키 발급](https://platform.openai.com/api-keys)). ChatGPT Plus 구독과는 별개로 API 사용량만큼 과금됩니다.
2. 네이버 로그인 (창이 뜨면 직접 로그인, **로그인 상태 유지** 체크):

```bash
.venv/bin/python -m egolite login
```

## 처음엔 이렇게 확인하세요

```bash
.venv/bin/python -m egolite categories
```

```bash
.venv/bin/python -m egolite run --slot policy --no-upload
```

→ `output/날짜/policy/preview.html`을 열어 글과 이미지를 확인합니다.

```bash
.venv/bin/python -m egolite run --slot policy --dry-run
```

→ 실제 에디터에 제목·본문·이미지를 넣고 발행 창에서 카테고리·태그·공개 설정까지 채우되, **최종 발행 버튼은 누르지 않습니다.** 창에서 확인하세요 (방금 생성한 원고를 재사용하므로 API 비용이 다시 들지 않음).

```bash
.venv/bin/python -m egolite run --slot policy
```

→ 실제 발행. `history` 명령으로 기록을 봅니다.

## 매일 자동 실행

```bash
.venv/bin/python -m egolite schedule install
```

- 슬롯마다 macOS LaunchAgent가 등록됩니다. 시작 시각은 매번 0~7분 무작위로 늦춰집니다.
- 맥이 **켜져 있고 로그인된 상태**여야 합니다. 잠자기 중에 놓친 실행은 깨어나면 실행됩니다. 정시 실행을 원하면 `sudo pmset repeat wakeorpoweron MTWRFSU 07:35:00`
- 실패하면 맥 알림이 뜨고, 로그는 `state/logs/`, 스크린샷은 `output/날짜/슬롯/error.png`에 남습니다.
- 같은 날 같은 슬롯은 두 번 발행하지 않습니다. 업로드만 실패했으면 다시 실행할 때 생성된 원고를 재사용합니다.
- 발행 버튼을 누른 뒤 글을 확인하지 못하면 `unconfirmed`로 기록하고 **자동으로 다시 발행하지 않습니다.** 블로그를 보고 직접 정리하세요.

```bash
.venv/bin/python -m egolite resolve --slot policy --published       # 글이 올라가 있음
.venv/bin/python -m egolite resolve --slot policy --not-published   # 글이 없음 (다시 실행하면 발행)
```

## 출처 없는 수치 차단

- 웹검색이 실제로 돌려준 주소를 출처로 단 사실만 원고에 넘깁니다.
- 원고(제목·썸네일·표·라벨·태그 포함)의 숫자를 근거와 코드로 대조합니다. 월 절감액 같은 계산값은 계산식을 다시 계산해 맞을 때만 통과합니다.
- 맞지 않으면 이유를 알려주고 최대 3번까지 쓰게 하고, 그래도 안 되면 그 회차는 발행하지 않습니다. 반려된 원고는 `output/날짜/슬롯/rejected-N.json`에 남습니다.

## 문제 해결

| 증상 | 해결 |
|---|---|
| `로그인 세션 없음` / 에디터가 안 열림 | `python -m egolite login --reset` 으로 다시 로그인 |
| `요소를 찾지 못함: [...]` | 네이버 에디터 구조가 바뀜 → `selectors.yaml`에서 해당 항목 수정 (Chrome 개발자도구로 확인) |
| 표·굵게가 사라지고 글만 들어감 | 붙여넣기가 막혀 타이핑으로 전환된 것. 내용은 정상 |
| `text 모델을 찾지 못했습니다` | 오류 메시지에 나온 모델명을 `config.yaml`의 `models`에 추가 |

## 주의

- 네이버 블로그 글쓰기 공식 API는 2020년에 폐지되어 브라우저를 자동 조작합니다. 네이버 운영정책상 기계적 대량 발행은 제재나 저품질 판정을 받을 수 있습니다. 하루 3편이면 적은 편이지만 `--no-upload`로 생성한 글을 가끔 직접 검수하는 것을 권장합니다.
- 정책 금액·기간은 웹검색으로 확인한 출처 기반으로만 쓰게 하고 숫자를 대조하지만, AI가 출처를 잘못 읽을 가능성은 남아 있습니다.
- 아이디·비밀번호는 어디에도 저장하지 않습니다. 로그인 쿠키는 `state/browser-profile/`에만 있으며 git에 올라가지 않습니다. 이 폴더는 본인 계정만 읽을 수 있게(700) 두지만 쿠키 자체는 암호로 보호되지 않으니 복사하거나 공유하지 마세요.

## 테스트

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

실제 OpenAI와 네이버에는 접속하지 않습니다. 에디터 테스트는 클래스 이름만 흉내 낸 목업(`tests/mock_editor.html`)을 씁니다.
