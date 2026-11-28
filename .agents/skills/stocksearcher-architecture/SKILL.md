---
name: stocksearcher-architecture
description: StockSearcherV3의 전체 구조를 설명하거나 여러 모듈에 걸친 기능·리팩터링을 설계할 때 수집·학습·예측·배치·웹·MCP의 의존성과 배포·영속 상태 경계를 추적합니다.
---

# StockSearcher 전체 구조와 변경 설계

## Must

### 적용과 공통 제약 연결

- 대상은 `D:/work/StockSearcherV3`입니다. 시스템 흐름 설명, 서비스 경계 변경,
  여러 모듈을 연결하는 기능 설계·리팩터링에 사용합니다.
  단일 함수 수정·조회 조건 조정·종목 분석에는 전체 구조 검토를 강제하지 않습니다.
- 실행 전에 적용되는 구성 문서와 공통 `software-design`의 `설계 대안과 결정`,
  `계약과 의존성 경계`, `점진적 구현과 검증 계획` 절을 읽습니다.
  원본은 `C:/Users/nowonbun/.agents/skills/software-design/SKILL.md`입니다.
  공통 설계 원칙은 원본이 소유하고 이 스킬은 프로젝트의 모듈·소비자·전환 대상을 구체화합니다.
- 필수 참조를 읽을 수 없으면 해당 작업을 중지하고 누락 경로를 보고합니다.
  상위 원본·서비스 구성·주요 엔트리포인트가 바뀌면 구조 지도를 재검토합니다.
  본문은 구성 계층을 추가하거나 상위 규칙을 재정의하지 않습니다.

### 구조 판단의 근거

- [README](../../../README.md), [개발 Compose](../../../docker-compose.yaml),
  [서버 Compose](../../../docker-compose.server.yml), [Dockerfile](../../../Dockerfile)을 대조합니다.
  문서가 실행 소스와 다르면 차이와 영향받는 판단을 표시합니다.
- 현재 Compose 엔트리포인트는 자체 Python 배치입니다.
  루트 `AGENTS.md`의 Airflow 설명을 현재 실행 중인 서비스의 증거로 사용하지 않습니다.
  지침과 요청 사이의 실제 충돌은 기존 우선순위·중지 절차로 처리하며 임의로 지침을 고치지 않습니다.

### 제어 흐름과 데이터 흐름

| 경계 | 현재 소스 경로 | 제공·소비 관계 |
| --- | --- | --- |
| 배치 제어 | `batch.web` → `batch.service` → `batch.runner` → `batch.process_wrapper` | 폼/API·예약 입력에서 큐·순차 하위 프로세스 실행으로 연결 |
| 수집·지표 | `dataset/base_dataset_*` → `dataset/indicator_dataset_*`, 구현 `dataset/split_dataset.py` | 외부 시세 → OHLCV → 지표 → 분리 조회 뷰 |
| 학습 | `create_model/model_*`, `model_features.py`, `model_week_features.py`, `split_source.py` | 시장·주기·버전별 조회·특징에서 모델 체크포인트 생성 |
| 추론 | `predict/predict_*` → `predict/common.py` | 조회 이력과 체크포인트 → 선택 필터 → 선택적 예측 DB 저장 |
| 주식 웹 | `src/viewer/app.vue`·컴포넌트 → `server/api` → `server/utils/stock-api.ts` → `db.ts` | 브라우저 → Nuxt 서버 → PostgreSQL |
| MCP | `mcp_server.py`, `mcp_audit.py` | 읽기 조회 도구 → PostgreSQL, 호출 감사 → 별도 SQLite |

- 위 연결을 설명하거나 바꿀 때 해당 엔트리포인트와 호출 코드를 직접 확인합니다.
  [배치 명령 매핑](../../../src/batch/config.py)이 실행하는 것은 수집·지표·일봉/주봉 예측이며
  학습은 자동 포함되지 않습니다. 서비스 호출과 학습 산출물 준비를 별개 단계로 설계합니다.
- [학습 조회 경로](../../../src/create_model/split_source.py),
  [예측 spec·저장 경로](../../../src/predict/common.py),
  [웹 조회](../../../src/viewer/server/utils/stock-api.ts), [MCP 조회](../../../src/mcp_server.py)를 대조해
  데이터 흐름을 확인합니다. 모든 모델 버전이 같은 원본을 읽는다고 일반화하지 않습니다.
- 예측 결과와 볼린저 스캐너/MCP 후보는 다른 산출물입니다.
  규칙 기반 후보 순위를 모델 확률과 같은 계약으로 합치지 않습니다.
- 관리 웹은 [Python web.py](../../../src/batch/web.py)가 현재 경로이며 Nuxt의
  [BatchManager.vue](../../../src/viewer/components/BatchManager.vue)와
  [batch-api.ts](../../../src/viewer/server/utils/batch-api.ts)는 레거시 호환 경로입니다.
  `design/batch_preview.html`은 실행 백엔드가 없는 디자인 참조입니다.

### 배포와 영속 상태 경계

- 개발 Compose는 `src`를 읽기 전용 바인드 마운트하고 이미지를 빌드합니다.
  서버 Compose는 지정된 이미지와 외부 `MODEL_DIR`를 사용합니다.
  로컬 소스 수정이 서버 이미지·모델·클라이언트 도구 목록을 자동 갱신하지는 않습니다.
- 서비스 연결은 `batch-web` → 내부 `batch:8001`, viewer/MCP → PostgreSQL입니다.
  외부 포트·볼륨·자격 증명 전달은 선택한 Compose의 현재 정의로 확인합니다.
  기본 포트를 현재 배포의 실제 접근 가능 주소로 단정하지 않습니다.
- 주식 데이터, SQLite 배치 상태·이력, 모델 파일, 실행 로그, MCP 감사 기록은 별도 자원입니다.
  [DB 구조 스킬](../stocksearcher-database-design/SKILL.md)에서 관계를 확인하고,
  코드 롤백과 데이터·모델 복구 가능성을 각각 판단합니다.
- 서비스 healthcheck 성공은 스키마·분리 뷰·모델 준비와 동일하지 않습니다.
  설계의 준비 조건에 필요한 테이블/뷰·입력 이력·체크포인트를 식별합니다.

### 설계 산출물과 검증 연결

- 구조 변경안에는 요청 성공 기준, 변경할 제공자/소비자, 유지할 공개 계약,
  최소 수정 대안, 적용 순서와 실패 시 돌아갈 경계를 포함합니다.
  근거 없는 과거 설계 의도는 추가하지 않습니다.
- 세부 변경을 시작할 때만 관련 스킬을 선택합니다.
  수집·학습·추론은 [파이프라인](../stocksearcher-data-pipeline/SKILL.md),
  예약·큐·취소는 [배치](../stocksearcher-batch-development/SKILL.md),
  웹·MCP 응답은 [조회 계약](../stocksearcher-query-contracts/SKILL.md),
  객체·키·뷰 전환은 [DB 구조](../stocksearcher-database-design/SKILL.md)가 담당합니다.
- 검사 대상은 [회귀 요구사항](../../../issue/regression_guard_requirements.md),
  [CI 게이트](../../../.github/workflows/regression.yml), 변경된 경계의 기존 테스트로 연결합니다.
  설명·설계만 요청됐다면 참조·호출 관계 검토로 범위를 한정합니다.
  설계 스킬 작성만으로 Python·Vitest·Compose·운영 통합 검증을 통과했다고 보고하지 않습니다.

## Must NOT

- 구조 파악을 이유로 Airflow·Prefect·새 큐·ORM 또는 전역 공통 계층을 기본 도입하지 않습니다.
- 문서에 그린 흐름을 실제 배포·DB·프로세스 상태의 관찰 증거로 취급하지 않습니다.
- 설계 요청에 배포·DB 전환·배치 실행을 묵시적으로 포함하지 않습니다.

## Definition of Done

- 요청에 관련된 제어·데이터·배포 경계와 제공자/소비자가 실제 파일에 연결됩니다.
- 변경 설계라면 대안·호환성·전환·복구와 경계별 검증 방법이 설명됩니다.
- 소스 기반 확인과 실행 결과가 구분되고 운영 구성·통합 동작의 검증되지 않음 항목이 남습니다.
