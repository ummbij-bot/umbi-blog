# 체험단 모집 정리

[umbis_](https://blog.naver.com/umbis_) 블로그로 신청할 수 있는 체험단을 모아, 블로그 주제에 맞고 경쟁률이 낮은 순서로 보여 줍니다. **신청은 하지 않습니다.** 제목을 눌러 원문에서 직접 신청하세요.

Python 3.9 이상만 있으면 되고 따로 설치할 것은 없습니다. `egolite/`와는 독립적입니다.

```bash
cd umbi-blog
python3 -m campaign_finder update
open campaign_finder/data/report.html
```

- `update`: 새로 수집합니다. 2초 간격으로 요청해서 처음에는 5분쯤 걸리고, 이미 읽은 상세 조건은 다시 요청하지 않습니다.
- `show`: 저장된 목록을 다시 봅니다. 마감이 지난 모집은 빠집니다.
- 결과는 `campaign_finder/data/`에 저장되고 git에는 올라가지 않습니다. `campaigns.json`에는 모집명, 사이트, 분야, 지역, 마감일, 신청 조건, 원문 링크, 신청·모집 인원이 들어 있습니다.

## 설정 (`config.json`)

| 항목 | 뜻 |
|---|---|
| `regions` | 방문 체험을 볼 지역. 예: `["서울", "경기/성남시"]`. 비워 두면 전국 |
| `topics` | 블로그 주제별 단어와 분야. 여기에 걸리면 맨 위로 올라감 |
| `off_topic_keywords` | 블로그와 맞지 않는 단어. 걸리면 아래로 내려감 |
| `detail_limit` | 한 번에 상세 조건을 읽을 최대 개수. 넘는 모집은 "원문에서 확인"으로 표시 |

## 수집하는 사이트와 이유 (2026-12-27 확인)

robots.txt와 이용약관을 모두 확인했고, 둘 다 막지 않으며 접속도 되는 곳만 수집합니다.

| 사이트 | 수집 | 확인한 내용 |
|---|---|---|
| [링블](https://www.ringble.co.kr/list/easy) | 함 | robots.txt가 목록과 모집 페이지를 허용. [약관](https://www.ringble.co.kr/terms) 제20조는 "서비스 운영을 방해하는" 자동 프로그램만 금지해 2초 간격으로 읽음. 상세 페이지에는 검색 노출 금지(noindex) 표시가 있으므로 모은 내용을 공개 페이지로 올리지 말 것 |
| [모두의체험단](https://modan.kr/campaigns) | 안 함 | robots.txt와 약관은 막지 않지만 서버가 프로그램 접속을 거절함(HTTP 403) |
| [파블로](https://pavlovu.com/) | 안 함 | 약관 제22조: 사전 승낙 없이 정보를 영리 목적으로 이용하는 것을 금지 |
| [미블](https://www.mrblog.net/) | 안 함 | 약관 제11조: 개인적 이용을 넘는 복사·가공을 금지 |
| [디너의여왕](https://dinnerqueen.net/) | 안 함 | 약관 제9조: 동의 없는 영리 목적 이용을 금지 |
| [서울오빠](https://www.seoulouba.co.kr/) | 안 함 | robots.txt 때문에 자동 읽기가 거절됨 |
| [스토리앤](https://storyn.kr/), [리뷰웨이브](https://reviewwave.kr/) | 안 함 | robots.txt가 검색 로봇에게 모집 페이지를 막음. 약관은 읽지 않음 |
| [아싸뷰](https://www.assaview.co.kr/) | 안 함 | robots.txt는 허용하지만 이용약관을 찾지 못함 |
| [리뷰플레이스](https://www.reviewplace.co.kr/), [강남맛집](https://xn--939au0g4vj8sq.net/) | 안 함 | robots.txt를 읽지 못함 |

수집하지 않는 곳은 직접 들어가서 보세요. robots.txt는 실행할 때마다 다시 읽고, 막히면 수집을 멈춥니다. 약관은 자동으로 확인하지 않으니 가끔 다시 읽어 주세요.

## 테스트

```bash
python3 -m unittest campaign_finder.tests.test_campaign_finder
```
