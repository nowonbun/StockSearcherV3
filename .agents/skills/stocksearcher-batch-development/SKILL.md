---
name: stocksearcher-batch-development
description: StockSearcherV3 자체 Python 배치와 관리 웹을 변경할 때 세 실행 모드, SQLite 큐·이력, 예약 중복 방지와 프로세스 취소·복구 계약을 보존합니다.
---

# StockSearcher 자체 배치 개발

# Must

## 적용과 공통 제약 연결
- `D:/work/StockSearcherV3/src/batch`와 그 Compose·레거시 배치 프록시 연계를 개발·검토할 때 선택합니다. 주식 조회 화면만의 변경이나 종목 분석에는 선택하지 않습니다.
- 실행 전에 적용되는 구성 문서와 공통 `internal-batch`의 `작업 계약과 중복 방지`, `청크·재시도·재개`, `개인정보와 검증` 절을 읽습니다. 원본은 `C:/Users/nowonbun/.agents/skills/internal-batch/SKILL.md`이며, 일반 배치 제어는 그 원본이 소유하고 이 스킬은 저장소의 큐·잠금·테스트를 구체화합니다.
- 필수 원본을 읽을 수 없으면 해당 작업을 중지하고 누락 경로를 보고합니다. 상위 또는 배치 구성이 바뀌면 연결을 재검토합니다. 참조는 자동 상속이나 운영 실행 권한이 아닙니다.

## 현재 실행 경로의 근거
- [README](../../../README.md), [자체 배치 계약](../../../issue/self_batch_requirements.md), [config.py](../../../src/batch/config.py), [service.py](../../../src/batch/service.py), [runner.py](../../../src/batch/runner.py)를 먼저 대조합니다.
- 현재 소스의 실행기는 자체 Python 서비스입니다. 루트 `AGENTS.md`의 Airflow 설명만 보고 DAG·Prefect를 새로 도입하지 않습니다. 지침과 요청이 실제로 충돌하면 구성 문서의 우선순위·중지 절차로 처리하고 이 스킬에서 재정의하지 않습니다.

## 프로젝트 결정
- `collect`는 base → indicators, `predict`는 daily → weekly, `full`은 base → indicators → daily → weekly입니다. 앞 단계 실패 시 뒤 단계가 실행되지 않는 계약을 확인합니다. 모델 학습은 이 세 패턴에 포함되지 않습니다.
- 신규 입력은 위 세 모드만 받습니다. `saved_mode`의 이전 이름 변환은 저장된 예약·대기 작업 및 기존 환경 설정의 호환 경로입니다. 신규 API에 이전 이름을 다시 허용하는 변경과 구분합니다.
- `manager.sqlite3`의 큐·예약과 `history.sqlite3`의 실행 이력을 별도로 추적합니다. 재시작 복구에서 queued 유지, running/cancelling의 interrupted 전환, 완료 이력 보존을 검증합니다.
- 서비스의 전체 시장 단일 FIFO worker, `service.lock`, runner의 시장별 잠금은 서로 다른 경계입니다. 직접 CLI는 서비스 FIFO를 우회하므로 시장 잠금만으로 전체 큐 직렬화가 입증됐다고 판단하지 않습니다.
- 중복 키는 활성 작업의 시장·모드, 예약 실행은 같은 예약의 UTC 분입니다. 서울 시간 cron, 미실행 과거 예약 미재생, 저장 설정 우선순위를 변경할 때 [scheduler.py](../../../src/batch/scheduler.py)와 서비스 초기화 순서를 함께 확인합니다.
- 취소·제한시간·부모 종료 변경은 [process_wrapper.py](../../../src/batch/process_wrapper.py)의 하위 프로세스 그룹 정리와 종료 코드를 대조합니다. 취소가 이미 커밋된 PostgreSQL 변경을 되돌리지는 않습니다.
- 관리 웹 변경은 [web.py](../../../src/batch/web.py)와 `static/dashboard.css`를 기준으로 합니다. `design/batch_preview.html`은 정적 예시이며 Nuxt `BatchManager.vue`는 레거시 화면입니다. Python 웹의 폼 CSRF와 프록시의 동일 출처 JSON 검사는 다른 입력 경계입니다.

## 검증 대상 선택
- 모드·입력: [test_batch_patterns.py](../../../tests/test_batch_patterns.py), [test_batch_local_access.py](../../../tests/test_batch_local_access.py).
- 큐·예약·이력: [test_batch_service.py](../../../tests/test_batch_service.py).
- 실패·취소·출력: [test_batch_runner.py](../../../tests/test_batch_runner.py), [test_batch_process_wrapper.py](../../../tests/test_batch_process_wrapper.py).
- 웹·호환 프록시: [test_batch_web.py](../../../tests/test_batch_web.py), [batch-api.test.ts](../../../src/viewer/tests/batch-api.test.ts).
- 전체 게이트 명령은 루트 `AGENTS.md`와 [회귀 요구사항](../../../issue/regression_guard_requirements.md)을 참조합니다. Windows의 스레드 잠금 fallback/mock 테스트와 Linux flock·프로세스 종료 통합 검증을 구분합니다.

# Must NOT

- 개발 검증으로 실제 수집·예측 작업을 큐에 등록하거나 CLI를 실행하지 않습니다.
- SQLite 파일·모델·DB 볼륨 삭제나 스케줄러 재시작을 테스트 정리 절차로 사용하지 않습니다.
- 실패 단계를 통과한 것으로 처리하거나 취소된 전체 작업을 자동 재실행하지 않습니다.

# Definition of Done

- 변경한 상태 전이·중복 방지·복구 경계가 해당 fixture와 연결됩니다.
- 단위 테스트 결과와 Linux·실제 DB·브라우저·운영 전환의 검증되지 않음 범위가 구분됩니다.
