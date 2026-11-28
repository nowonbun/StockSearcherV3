---
name: stocksearcher-data-pipeline
description: StockSearcherV3의 JP·KR 분리 수집, 지표 계산, 모델 학습 또는 예측 코드를 변경할 때 테이블 경로·주봉 날짜·특징과 체크포인트 호환성을 확인합니다.
---

# StockSearcher 데이터 파이프라인 개발

# Must

## 적용과 공통 제약 연결
- 대상 루트는 `D:/work/StockSearcherV3`이며 `src/dataset`, `src/create_model`, `src/predict` 변경에 사용합니다. 종목 추천 분석이나 배치 예약·화면만 바꾸는 요청에는 선택하지 않습니다.
- 실행 전에 적용되는 `global_instructions.md`, `AGENTS.md`와 공통 `coding-assistant`의 `Planning and Impact`, `Verification` 절을 확인합니다. 공통 원본은 `C:/Users/nowonbun/.agents/skills/action-management_coding-assistant/SKILL.md`입니다. 변경·테스트의 공통 제약은 그 원본이 소유하고, 이 스킬은 실제 데이터 경로와 검사 대상을 구체화합니다.
- 필수 공통 원본이나 변경 대상 소스를 읽을 수 없으면 해당 작업을 중지하고 누락 경로를 보고합니다. 상위나 기술 구성이 바뀌면 아래 연결을 다시 검토합니다. 경로 참조는 자동 상속을 뜻하지 않습니다.

## 변경 전에 읽을 근거
- 수집·지표: [split_dataset.py](../../../src/dataset/split_dataset.py), 시장별 `base_dataset_*`·`indicator_dataset_*`, [분리 수집 계약](../../../issue/split_dataset_tdd_spec.md).
- 학습·예측: [split_source.py](../../../src/create_model/split_source.py), 변경 시장·주기의 `model_*`·`predict_*`, [예측 공통부](../../../src/predict/common.py).
- 스키마는 [초기화 SQL](../../../src/database/init/01-create-stock-db.sql)과 `src/database/migration`의 관련 SQL을 읽기 전용으로 대조합니다. 코드 변경만으로 기존 DB에 SQL이 적용됐다고 판단하지 않습니다.

## 프로젝트 결정
- 분리 수집은 `stock_ohlcv_{kr,jp}`·`stock_indicator_{kr,jp}`와 각각의 `*_week_*` 테이블을 쓰고, v3 학습·예측과 조회 소비자는 `stock_data_split_{kr,jp}`·`stock_data_split_week_{kr,jp}` 뷰를 사용합니다. 구형 `dataset_*`의 통합 테이블 경로를 현재 분리 수집 경로와 혼동하지 않습니다.
- 시장·주기별 테이블 선택은 `TABLES`, `daily_split_source`, `weekly_split_source`와 해당 예측 spec에서 추적합니다. 테이블 변경 시 웹·MCP 조회 소비자도 영향 대상으로 식별합니다.
- 주봉 날짜 변환을 바꿀 때 KR의 `W-FRI` 재표본화와 JP의 월요일 정규화를 별도로 확인합니다. 두 시장을 같은 요일로 맞추는 것을 단순 정리로 처리하지 않습니다.
- OHLCV 갱신의 `(code, date)` upsert와 지표 계산의 입력 이력 범위를 함께 확인합니다. 최근 수집 구간만으로 장기 이동평균·일목 이력이 충분하다고 가정하지 않습니다.
- 특징 변경 시 `model_features.py`·`model_week_features.py`, 각 모델의 raw column 순서·feature 차원, `PredictionSpec`의 버전·파일명·시퀀스 길이를 대조합니다. v1/v2/v3 경로와 기존 체크포인트의 호환 여부를 명시합니다.
- 날짜·필터 변경 시 `training_cutoff_date`, 예측 `--as-of`, 과거 이력의 시간 순서, 일목의 26봉 이동과 필요한 과거 봉 수를 합성 데이터로 확인합니다. 미래 봉을 현재 특징에 섞지 않습니다.

## 검증 대상 선택
- 수집·뷰 계약: [test_split_dataset.py](../../../tests/test_split_dataset.py), [test_split_source.py](../../../tests/test_split_source.py).
- 특징·버전·선택 필터: [test_prediction_filters.py](../../../tests/test_prediction_filters.py), [test_model_consolidation.py](../../../tests/test_model_consolidation.py). 후자는 torch 의존성이 있으므로 현재 CI의 명시적 게이트 목록에 포함됐는지도 구분합니다.
- 전체 게이트와 실행 순서는 루트 `AGENTS.md`, [회귀 요구사항](../../../issue/regression_guard_requirements.md), [CI](../../../.github/workflows/regression.yml)가 소유합니다. 문서만 수정한 경우 소스 실행 대신 참조·구조 검사를 적용합니다.

# Must NOT

- 검증 목적으로 수집 엔트리포인트·학습·`--save-db` 예측을 실제 실행하지 않습니다. 테스트의 DB·시세 공급자·브라우저 경계는 기존 mock/fixture를 사용합니다.
- 학습 성능이나 예측 성과를 계약 테스트 통과에서 추론하지 않습니다.

# Definition of Done

- 변경한 시장·주기·테이블과 학습/추론 호환성 판단이 소스 근거에 연결됩니다.
- 해당 테스트의 실행 결과와 실제 DB·외부 수집·모델 학습의 검증되지 않음 범위가 구분됩니다.
