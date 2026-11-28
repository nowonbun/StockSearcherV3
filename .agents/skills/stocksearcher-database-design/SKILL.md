---
name: stocksearcher-database-design
description: StockSearcherV3의 DB 구조를 설명하거나 스키마 변경을 설계할 때 PostgreSQL 테이블·분리 뷰·SQLite 저장소의 관계와 초기화·전환·소비자 호환성을 확인합니다.
---

# StockSearcher DB 구조와 변경 설계

## Must

### 적용과 공통 제약 연결

- 대상 루트는 `D:/work/StockSearcherV3`입니다. 스키마·키·뷰·저장소 관계의 설명,
  컬럼·인덱스 변경 및 데이터 전환 설계에 선택합니다.
  SQL을 바꾸지 않는 조회 필터나 수집 계산만의 변경에는 기존 영역별 스킬을 사용합니다.
- 실행 전에 적용되는 구성 문서와 공통 `software-design`의
  `계약과 의존성 경계`, `점진적 구현과 검증 계획` 절을 확인합니다.
  원본은 `C:/Users/nowonbun/.agents/skills/software-design/SKILL.md`입니다.
  대안·호환성·복구 판단은 공통 원본이 소유하고 이 스킬은 실제 저장소와 소비자를 구체화합니다.
- 필수 원본을 읽을 수 없으면 해당 작업을 중지하고 누락 경로를 보고합니다.
  상위 원본·DDL·조회 경로가 바뀌면 아래 지도를 재검토합니다.
  참조는 자동 상속이나 SQL 실행 권한이 아닙니다.

### 구조를 확인할 소스

- [빈 볼륨 초기화 DDL](../../../src/database/init/01-create-stock-db.sql)은 역할·DB·테이블·키의 정의입니다.
- [분리 테이블 SQL](../../../src/database/migration/20260727_create_split_dataset_tables.sql)과
  [분리 조회 뷰 SQL](../../../src/database/migration/20260731_create_split_compatibility_views.sql)은
  기존 환경 전환 검토의 참조입니다. 파일 날짜만으로 적용 순서·적용 완료를 단정하지 않습니다.
- 연결 방식은 [Python 설정](../../../src/function/static.py),
  [모델용 PostgreSQL 어댑터](../../../src/create_model/postgre/connector.py),
  [웹 DB 경계](../../../src/viewer/server/utils/db.ts),
  [MCP DB 경계](../../../src/mcp_server.py)를 각각 확인합니다.
  어댑터의 제한된 식별자 변환을 범용 MySQL 호환 계층으로 설명하지 않습니다.

### PostgreSQL 관계 지도

아래 이름의 `m`은 `kr` 또는 `jp`이며 실제 SQL에서는 허용된 고정 이름을 선택합니다.

| 객체군 | 식별·관계 | 쓰기·읽기 경계 |
| --- | --- | --- |
| `stock_list_m` | `code` PK | KR 종목 메타데이터와 JP 업종·stocktype 컬럼은 다름 |
| `stock_data_m`, `stock_data_week_m` | `(code, date)` PK, 종목 FK | 구형 통합 시세·지표 테이블 |
| `stock_ohlcv_m`, `stock_ohlcv_week_m` | `(code, date)` PK, 종목 FK | 분리 수집 원본 OHLCV |
| `stock_indicator_m`, `stock_indicator_week_m` | `(code, date)` PK, 종목 FK | 분리 계산 이동평균·밴드·일목 |
| `stock_data_split_m`, `stock_data_split_week_m` | OHLCV와 지표의 `(code, date)` 내부 조인 | 학습·예측·웹·MCP용 뷰 |
| `stock_predict_m`, `stock_predict_week_m` | `(data_cutoff, code, run_name)` PK, 종목 FK | 확률과 추론 설정 저장, 웹 예측 조회 |

- OHLCV와 지표는 각각 종목 FK를 가지며, 서로 간의 복합 FK가 정의됐다고 추론하지 않습니다.
  지표 행이 없으면 내부 조인 뷰에서 OHLCV 행도 보이지 않는다는 점을 누락 데이터 분석에 반영합니다.
- 뷰는 `close::numeric * volume::numeric`으로 `transamnt`를 계산하고
  `bollinger_*`를 `upperband60_1`·`lowerband60_1`·`lowerband60_3`로 노출합니다.
  BIGINT 원본과 NUMERIC 계산값의 직렬화·NULL 의미를 소비자와 대조합니다.
- 현재 뷰 SQL은 일목 5개 컬럼을 끝에 추가하며 구형 DI 컬럼이 있는 뷰에는 별도 전환 확인을 요구합니다.
  `CREATE OR REPLACE VIEW`라는 이름만으로 임의의 컬럼 삭제·순서·타입 변경이 가능하다고 판단하지 않습니다.
- 초기화 DDL에는 분리 테이블이 있지만 위 조회 뷰 생성은 포함되지 않습니다.
  빈 볼륨 초기화만으로 모든 조회 경로가 준비된다고 설명하지 않습니다.
- 예측 저장은 [predict/common.py](../../../src/predict/common.py)의 복합키 upsert와 대조합니다.
  다른 `run_name`의 결과가 공존하므로 조회 건수·유일성을 `(날짜, 종목)`만으로 판단하지 않습니다.

### PostgreSQL 외의 영속 상태

- [batch/service.py](../../../src/batch/service.py)와 [batch/config.py](../../../src/batch/config.py)의
  `manager.sqlite3`는 큐·예약·예약 실행 키를 관리합니다.
  [batch/history.py](../../../src/batch/history.py)의 `history.sqlite3`는 실행·단계 이력입니다.
- [mcp_audit.py](../../../src/mcp_audit.py)의 `mcp_usage.sqlite3`는 주식 데이터와 분리된 감사 저장소입니다.
  파일·볼륨 변경 시 [Compose](../../../docker-compose.yaml)의 쓰기/읽기 전용 마운트를 함께 대조합니다.
- PostgreSQL 주식 DB, 유지 중인 레거시 메타데이터 DB, 배치·감사 SQLite 사이에
  단일 트랜잭션이나 자동 롤백이 있다고 가정하지 않습니다.

### 변경 설계와 검증

- 변경 대상 객체에서 쓰기 제공자와 읽기 소비자를 추적합니다.
  수집·모델 영향은 [데이터 파이프라인 스킬](../stocksearcher-data-pipeline/SKILL.md),
  응답·조회 영향은 [조회 계약 스킬](../stocksearcher-query-contracts/SKILL.md),
  SQLite 복구 영향은 [배치 개발 스킬](../stocksearcher-batch-development/SKILL.md)의 해당 부분만 사용합니다.
- 초기화 SQL은 빈 PostgreSQL 볼륨에서만 자동 실행됩니다.
  기존 DB 변경안에는 선행 객체·권한·잠금 영향·호환 전환 순서·복구 한계를 구분합니다.
  `IF NOT EXISTS`는 기존 테이블의 컬럼을 최신 정의로 갱신한다는 보장이 아닙니다.
- 인덱스 변경은 실제 WHERE·JOIN·ORDER BY와 기존 인덱스 정의로 필요성을 설명합니다.
  실행계획·데이터량 증거 없이 성능 개선을 확정하지 않습니다.
- 구조 검증은 [분리 데이터 테스트](../../../tests/test_split_dataset.py),
  [조회 경로 테스트](../../../tests/test_split_source.py),
  [MCP 계약 테스트](../../../tests/test_mcp_recommendations.py) 중 영향받는 범위를 선택합니다.
  SQL 정적 검사·mock 테스트와 실제 PostgreSQL DDL 적용·제약·실행계획 검증은 별도로 보고합니다.

## Must NOT

- 구조 설명 요청을 스키마 적용·데이터 복사·볼륨 초기화 요청으로 확대하지 않습니다.
- 저장소 SQL을 운영 DB의 현재 상태로 제시하거나 로컬 검사로 운영 전환 성공을 주장하지 않습니다.
- migration 영역의 참조 SQL을 배치 시작 시 자동 실행하도록 부수 변경하지 않습니다.

## Definition of Done

- 대상 객체·키·조인과 쓰기/읽기 소비자가 소스 위치에 연결됩니다.
- 설계 변경이면 기존·신규 환경의 전환 방법과 데이터·호환성 복구 한계가 설명됩니다.
- 저장소 정의의 검증 범위와 운영 DB 구조·SQL 적용의 검증되지 않음 상태가 구분됩니다.
