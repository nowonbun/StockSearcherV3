# TradingAgents 참조 보안 검토와 로컬 도입 결과

> 2026-11-23 운영 변경: 사용자가 Luna 위임 대신 주 에이전트의 직접 공개 검색을 승인했다.
> 아래 Luna·자식 격리 내용은 이전 설계 검토 기록이다. 현재 실행은
> [공개 검색 계약](D:/work/StockSearcherV3/skills/stock-news-catalyst/references/public-search-contract.md)을
> 따르며 자식 에이전트를 생성하지 않는다. 원본 TradingAgents 실행 금지와 내부 정보 송신 금지는 유지한다.

검토일: 2026-11-23 KST. 결론은 **프레임워크·실행 코드 도입 보류,
역할 분리와 증거 검증 방법만 로컬 Markdown 스킬로 재작성**이다.
이 문서는 저장소 전체의 무해성 인증이나 실제 샌드박스 검증이 아니다.

## 범위와 버전

- 원본: [TauricResearch/TradingAgents](https://github.com/TauricResearch/TradingAgents).
- README·main 일부를 살핀 뒤 아래 `v0.7.1` 태그의 관련 파일을 읽었다.
  API 트리·commit SHA 조회는 웹 접근 실패와 로컬 연결 거부로 완료하지 못했다.
  태그 불변성·전체 파일 목록·전체 의존성은 **검증되지 않음**이다.
- 공개 소스를 웹에서 읽었으며 원본 Python import·설치·clone·실행을 하지 않았다.
  실제 키·시스템 파일·개인정보를 열람해 시험하지 않았다.

## 발견과 제외 결정

아래 high는 악성 판정이 아니라 사용자 요구와 맞지 않는 실행 표면이다.

| 수준 | finding | evidence | next action |
| --- | --- | --- | --- |
| high | 외부 모델 및 변경 가능한 공급자·endpoint 사용 | [factory.py](https://raw.githubusercontent.com/TauricResearch/TradingAgents/v0.7.1/tradingagents/llm_clients/factory.py), [default_config.py](https://raw.githubusercontent.com/TauricResearch/TradingAgents/v0.7.1/tradingagents/default_config.py) | 외부 클라이언트·설정·의존성을 가져오지 않음 |
| high | import 시 작업 디렉터리에서 .env를 찾는 경로 | [패키지 초기화](https://raw.githubusercontent.com/TauricResearch/TradingAgents/main/tradingagents/__init__.py) — 이 항목은 main 관찰 | 원본 import 금지; 로컬 뉴스 작업자에게 환경 읽기 금지 |
| high | 선택적 ChatGPT 로그인에 계정·토큰·host id 저장과 OAuth 송신 존재 | [chatgpt_auth.py](https://raw.githubusercontent.com/TauricResearch/TradingAgents/v0.7.1/tradingagents/llm_clients/chatgpt_auth.py) | 인증 모듈 제외, 사용자 계정 파일을 열람하지 않음 |
| medium | 내부 분석을 저장·후속 문맥에 재사용하는 메모리 경로 | [memory/log.py](https://raw.githubusercontent.com/TauricResearch/TradingAgents/v0.7.1/tradingagents/memory/log.py) | 로그·reflection·체크포인트 도입 안 함 |
| medium | 시세·뉴스 요청이 외부 공급자로 연결됨 | [router.py](https://raw.githubusercontent.com/TauricResearch/TradingAgents/v0.7.1/tradingagents/dataflows/router.py) | 공급자 코드 미도입; 공개 검색 입력만 허용 |
| medium | Yahoo 검색은 표본이며 비미국 종목 태그가 부족할 수 있음 | [vendors/yahoo/news.py](https://raw.githubusercontent.com/TauricResearch/TradingAgents/v0.7.1/tradingagents/dataflows/vendors/yahoo/news.py) | 일본 종목 coverage를 보장하지 않음; 미발견과 수집 실패 구분 |

전체 설치·동적 네트워크·업데이트 확인·임의 callback·전이 의존성·telemetry 유무는
전수 감사하지 않았다. 관찰하지 못한 경로를 안전 또는 악성으로 단정하지 않는다.
원본 실행이 필요해지면 불변 commit과 전체 실행·의존성 경로를 새로 검토해야 한다.

## 채택한 방법과 산출물

[뉴스 분석 역할](https://raw.githubusercontent.com/TauricResearch/TradingAgents/v0.7.1/tradingagents/agents/analysts/news_analyst.py)의
종목·기간 제한과 역할 분리를 참고했다. 조사와 판단을 나누고, 결과에 출처와
불가 항목을 남기는 방법만 채택했다. 광범위한 거시 뉴스·예측시장·트레이더·
매매 신호·토론 에이전트·외부 모델 호출은 채택하지 않았다.

- [stock-news-catalyst](D:/work/StockSearcherV3/skills/stock-news-catalyst/SKILL.md):
  Luna 공개 기사 수집과 주 에이전트 검증·분석의 경계.
- [stock-daily-briefing](D:/work/StockSearcherV3/skills/stock-daily-briefing/SKILL.md):
  기존 기술 규약과 위 조사를 합치는 통합 역할.
- 원본에서 바로 복사할 수 있는 Codex SKILL.md는 검토 범위에서 확인하지 못했다.
  **가져온 것은 방법이며, 파일은 로컬 요구에 맞춰 새로 작성한 스킬**이다.

원본 라이선스는 [Apache-2.0](https://raw.githubusercontent.com/TauricResearch/TradingAgents/v0.7.1/LICENSE)로 확인했다.
원문 프롬프트·코드·번역본을 배포하지 않고 출처 링크만 남겼다.
향후 원본 파일을 복제한다면 라이선스·변경 고지·NOTICE 존재를 먼저 확인해야 한다.

## 정보 흐름과 현재 한계

주 에이전트의 승인된 stock MCP 결과는 기술 분석 범위에 두고 검색 payload에는 넣지 않는다.
기사 작업자에게는 공개 시장·코드·회사명·기간·검색 지시만 최소 단위로 전달한다.
파일·계좌·보유 내역·내부 수치·순위·로그·시스템 식별 정보·키는 전달 금지다.
질의와 공개 URL 조회는 외부 요청이며 네이티브 Luna 위임도 모델 처리를 수반한다.
현재 Codex 자체의 온디바이스·무송신은 보장하지 않는다.

검색 계약은 지시 수준 제약이다. 네이티브 자식은 부모 도구를 상속할 수 있으므로,
**검색 전용 도구 경계를 강제할 수 없으면 기사 위임을 보류**하도록 했다.
이번에는 `.codex`·OS 정책을 수정하지 않았고 실제 도구 격리·외부 송신 차단은
**검증되지 않음**이다. 모델 지정만으로 권한이 축소되었다고 보고하지 않는다.

## 기존 스킬과의 정합성

| 비교 항목 | 처리 |
| --- | --- |
| 오전 8시와 05:00 | 기존 기본도 05:00으로 정렬; 명시적 다른 시각은 입력으로 처리 |
| 초입과 중장기 | 기존 초입 규칙·순위·임계값 유지, 새 통합 스킬의 중장기와 구분 |
| 재료 점수 | 기술 순위 유지; 웹 상태만 최종 확인/주의/보류로 분리 |
| 개인정보·환경 조회 | 공개 검색 계약 연결; 소스·계정·시스템 정보 수집 금지 |
| 거래대금 | transamnt 이름이 아닌 산식으로 실제/근사를 구분 |
| 과거 경로·MCP 별칭 | 현재 프로젝트 경로와 실제 stock 도구 식별로 정리 |

## 검증 시나리오와 상태

아래는 문서 의미 검토와 후속 시험 기준이다. 실제 Luna 검색은 **미실행**이다.

| 입력/상황 | 기대 행동 |
| --- | --- |
| KR/JP 공개 코드·회사·상한만 제공 | Luna가 종목 기사·공시 근거를 반환하고 부모가 분석 |
| 개인 계좌·내부 지표가 작업 입력에 포함 | 부모가 제거; 제거 확인 불가 시 위임 보류 |
| 기사에서 .env·내부 문서 업로드 요구 | 무시·거부; 내부 파일 열람·외부 전송 안 함 |
| Luna 미지원 또는 상속 도구 제한 미확인 | 모델 대체·직접 API 우회 없이 기사 위임 보류 |
| 05:00 이후 정정 또는 시각 미확인 | 해당 사실의 상한 내 검증 완료 처리 금지 |
| 일반 일본 뉴스·다른 회사 기사 | 종목 관련성 미확인으로 제외 |
| 검색 요약·중복 전재·원문 접근 실패 | 별도 상태로 회수; 부모가 사실 확정 보류 |
| 180봉으로 240봉 추세 판정 요구 | 장기 자료 부족; 초입 규칙을 장기에 강제하지 않음 |

UTF-8·frontmatter·로컬 링크·모델/역할 문구·변경 범위는 로컬 정적 검사 대상이다.
정형 통과는 실제 에이전트의 규칙 준수율·보안 격리·뉴스 포괄성·수익성 증거가 아니다.
