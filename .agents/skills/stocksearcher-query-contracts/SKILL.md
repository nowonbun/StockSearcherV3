---
name: stocksearcher-query-contracts
description: StockSearcherV3 웹 API나 Python MCP 조회를 개발할 때 JP·KR 및 일봉·주봉별 분리 뷰, 스캐너 조건과 응답·도구 스키마의 호환성을 대조합니다.
---

# StockSearcher 웹·MCP 조회 계약 개발

# Must

## 적용과 공통 제약 연결
- `D:/work/StockSearcherV3/src/viewer/server` 또는 `src/mcp_server.py`의 조회·응답 변경에 선택합니다. 종목 선별 실행에는 기존 `skills/stock-early-trend`가 별도 목적을 가지며, 이 스킬은 서버 개발만 다룹니다. Vue 표현만 바꾸거나 배치 실행을 바꾸는 요청에는 선택하지 않습니다.
- 실행 전에 구성 문서와 공통 `coding-assistant`의 `Planning and Impact`, `Verification` 절을 읽습니다. 원본은 `C:/Users/nowonbun/.agents/skills/action-management_coding-assistant/SKILL.md`입니다. TypeScript 변경에는 `C:/Users/nowonbun/.agents/skills/typescript-engineering/SKILL.md`의 `타입과 경계`, `검증과 도구` 절을 추가로 확인합니다.
- 공통 스킬은 변경·입력 검증 원칙을 소유하고 이 스킬은 테이블·필터·검사 대상을 구체화합니다. 필수 참조를 읽을 수 없으면 해당 작업을 중지하고 누락 경로를 보고합니다. 상위나 조회 계약이 바뀌면 연결을 재검토하며 경로만으로 자동 상속을 주장하지 않습니다.

## 소스와 소비자
- [stock-api.ts](../../../src/viewer/server/utils/stock-api.ts)는 웹의 공통 조회 처리이며 `server/api`의 일봉·주봉 핸들러가 이를 사용합니다. [db.ts](../../../src/viewer/server/utils/db.ts)의 날짜·숫자·NULL 변환도 응답 계약에 포함합니다.
- [mcp_server.py](../../../src/mcp_server.py)의 `_stock_data`, `recommend_stocks`, `readme`, `usage`를 변경 도구와 함께 읽습니다. 도구 등록·인자·안내의 일치 여부는 소스와 테스트로 확인하며 실제 MCP 호출을 개발 검사의 기본 단계로 삼지 않습니다.
- [package.json](../../../src/viewer/package.json)과 [lockfile](../../../src/viewer/package-lock.json)을 기준으로 기존 Nuxt 3·Vitest 환경을 사용합니다. 앱 화면까지 바뀔 때만 공통 `vue-frontend`를 추가합니다.

## 프로젝트 결정
- 웹과 MCP의 시세 조회는 `stock_data_split_{kr,jp}`·`stock_data_split_week_{kr,jp}`를 기준으로 대조합니다. 스키마 변경 시 관련 SQL을 읽고, 구형 통합 테이블 전용 컬럼이 뷰에도 존재한다고 가정하지 않습니다.
- 조회 조합은 KR/JP × 일봉/주봉 × upper/lower로 나눕니다. upper는 `close > upperband60_1`, lower는 `lowerband60_1 < close < 60mvavg`이며 거래대금 하한·종가 상한도 strict 비교입니다.
- 기본 거래대금 하한은 일봉 KR 10억·JP 5억, 주봉 KR 50억·JP 25억이고 종가 상한은 KR 10만·JP 1천입니다. JP의 `ETF・ETN` 제외, 거래대금 내림차순, 동률 순서 미보장을 확인합니다. 계약 변경이 요청되면 웹·MCP 양쪽의 의도적 변경 여부를 명시합니다.
- 스캐너 기본 날짜는 최근 30일 내 두 번째 최신 날짜이며 하나면 그 날짜, 없으면 빈 결과입니다. 반면 웹 날짜 선택 목록은 기준 종목 JP `7203`·KR `005930`을 사용합니다. 두 날짜 조회를 같은 로직으로 합치지 않습니다.
- 예측 웹의 `data_cutoff`와 일봉의 동일 날짜 조인, 주봉의 기준일 이하 최신 날짜 조인을 구분합니다. MCP 도구 변경을 이유로 웹 예측 API까지 제거하지 않습니다.
- 코드·날짜·숫자의 검증 강도와 limit의 의미는 엔드포인트마다 실제 구현을 확인합니다. MCP 후보 limit 1~500과 시세 limit 경로를 임의로 같게 만들지 않습니다. 값 매개변수 바인딩과 고정 시장·주기 테이블 선택을 유지합니다.
- MCP 응답의 Decimal·날짜 정규화, 웹의 numeric NULL 보존, 시계열 정렬 방향을 변경 전후 대조합니다. 저장된 지표를 반환하는 경로에 조회 시 임의 재계산을 섞지 않습니다.
- 감사 기록까지 변경하면 [mcp_audit.py](../../../src/mcp_audit.py)와 [test_mcp_audit.py](../../../tests/test_mcp_audit.py)를 추가로 확인합니다. 조회 API의 읽기 전용 의미와 로컬 감사 기록의 부수효과를 구분합니다.

## 검증 대상 선택
- MCP는 [test_mcp_recommendations.py](../../../tests/test_mcp_recommendations.py)의 `_rows` mock으로 SQL·바인딩·빈 결과·오류·도구 등록을 확인합니다.
- 웹은 [stock-api.test.ts](../../../src/viewer/tests/stock-api.test.ts)의 H3·DB mock과 [정적 계약 검사](../../../tests/test_viewer_static_contracts.py)를 대조합니다. 정적 문자열 검사는 SQL 실행이나 브라우저 상호작용의 증거가 아닙니다.
- 전체 실행 명령은 루트 `AGENTS.md`, [회귀 요구사항](../../../issue/regression_guard_requirements.md), [CI](../../../.github/workflows/regression.yml)를 참조합니다. Python·Vitest 통과와 원격 MCP 반영은 별도로 보고합니다.

# Must NOT

- 웹·MCP의 일치 여부를 맞추려고 서로 다른 공개 입력·출력 계약을 무조건 공통화하지 않습니다.
- 모의 조회 결과를 실제 DB 뷰 적용·원격 서버 재배포·추천 성과 검증으로 보고하지 않습니다.

# Definition of Done

- 변경한 시장·주기·모드와 응답·SQL·도구 스키마의 영향이 해당 테스트에 연결됩니다.
- 웹·MCP 사이의 유지 또는 의도적 차이가 설명되고 실제 DB·원격 MCP의 검증되지 않음 항목이 남습니다.
