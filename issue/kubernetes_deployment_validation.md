# Kubernetes 전환 검증 기록

2026-11-28 기준 저장소 변경과 로컬 검사 결과입니다. 서버 배포는 실행하지 않았습니다.

위 문장은 최초 로컬 검증 시점의 기록입니다. 이후 수행한 기존 DB 연결·서버 적용 결과와
미해결 컨테이너 생성 오류는 `issue/kubernetes_existing_volume_deployment.md`에 기록합니다.

## 변경 범위

- `deploy/kubernetes/`: 초기 정지용 Kustomize, 활성화 overlay, PostgreSQL StatefulSet,
  배치·gateway·뷰어 Deployment, ClusterIP Service, ConfigMap, PVC, Secret 입력 예제,
  임시 볼륨 복원 Pod 예제, 운영·데이터 전환·복구 안내.
- `tests/test_kubernetes_contracts.py`: Service/포트·PVC·Secret 참조·초기 정지·단일 배치·
  감사 볼륨 공유·DB 초기화 설정 계약. CI Python 명령에 추가했습니다.
- 루트 README에 Kubernetes 안내를 연결하고 Git/Docker의 비밀정보 제외 경로를 추가했습니다.
- 기존 Compose, 앱 코드, SQL 및 사용자의 기존 미커밋 변경은 수정하지 않았습니다.

## 실행한 검사

| 검사 | 결과 |
| --- | --- |
| 신규 계약 테스트 RED | 매니페스트 미구현 상태에서 5개 실패 확인 |
| `python -m unittest tests/test_kubernetes_contracts.py -v` | 최종 6개 통과 |
| `python -m py_compile tests/test_kubernetes_contracts.py` | 통과 |
| `docker compose --env-file .env.example config --quiet` | 통과, 컨테이너 기동 없음 |
| `docker compose -f docker-compose.server.yml --env-file .env.server.example config --quiet` | 통과, 컨테이너 기동 없음 |
| `kubectl kustomize deploy/kubernetes` | 통과, 18개 자원, batch 0개 |
| `kubectl kustomize deploy/kubernetes/active` | 통과, 18개 자원, batch 1개 |
| 렌더링 후 namespace·복제 수 검사 | 통과 |
| `src/viewer`에서 `npm test` | Vitest 2개 파일·21개 테스트 통과 |
| 수정·추가 텍스트 UTF-8 strict 재읽기 | 통과, 대체 문자·물음표 반복 없음, 한국어 보존 |
| Markdown 코드 펜스 및 안내 링크 대상 확인 | 통과 |
| `git diff --check` | 통과, Git 줄바꿈 안내만 출력 |

렌더링 도구는 kubectl v1.32.2 / Kustomize v5.5.0입니다. 처음 발견한 부모 디렉터리
참조 순환은 `base`와 형제 `active` overlay로 분리하여 수정하고 두 경로를 재검사했습니다.
Python/Markdown 로컬 규약의 명명·서식·파일 자원 처리·문서 구조를 적용했습니다.
Kubernetes YAML에는 Python 서식 규약을 전파하지 않았습니다. 저장소에 없는 라이선스를
추정하여 테스트 파일에 추가하거나 별도 타입 검사 도구를 설치하지 않았습니다.

## 전체 Python 회귀 검사 실패

- **finding / 원인:** 전체 회귀 검사는 통과하지 않았습니다. 관찰된 오류는 Windows 임시
  디렉터리 접근의 `PermissionError: [WinError 5]`입니다. 샌드박스 때문인지 Windows ACL
  때문인지는 검증되지 않음입니다. 기능 결함이 없다는 의미로 해석하지 않습니다.
- **evidence / 증거:** `PYTHONPATH=src`, `STOCK_DB_PASSWORD=test-password`로
  `python -W error::ResourceWarning -m unittest discover -s tests -v` 실행.
  기본 TEMP 실행과 저장소 내 `data/k8s-validation`로 TMP/TEMP를 변경한 재실행 모두 실패.
  최종 `Ran 160 tests`, `FAILED (errors=26)`, 종료 코드 1.
  재실행 로그는 `D:/work/StockSearcherV3/data/k8s-validation/python-tests.log`에 보존했습니다.
- **next action / 다음 조치:** 테스트를 삭제·완화하지 않습니다. 쓰기 가능한 임시 디렉터리가
  보장되는 환경이나 기존 Linux CI에서 동일 명령을 다시 실행해야 합니다.

실패 테스트 이름은 다음과 같습니다. 일부 테스트는 본문과 cleanup에서 각각 오류가 났습니다.

`test_batch_patterns.PipelineExecutionTests`:

- `test_collection_contains_both_stages_without_prediction`
- `test_collection_failure_prevents_indicator_and_predictions`
- `test_deprecated_inputs_are_rejected_by_api_manager`
- `test_full_runs_real_runner_stages_in_order_without_real_processes`
- `test_indicator_failure_prevents_both_predictions`
- `test_recovery_migrates_old_schedule_and_queue_without_rewriting_completed_history`

`test_batch_service.BatchApiTests`:

- `test_unauthenticated_submission_keeps_validation_and_origin_checks`

`test_batch_service.BatchServiceTests`:

- `test_dashboard_summary_is_exact_across_history_and_seoul_midnight`
- `test_disabled_schedule_and_missed_minutes_are_not_replayed`
- `test_log_is_bounded_and_paths_are_confined`
- `test_log_symlink_cannot_escape_log_directory`
- `test_queue_validation_persistence_and_cancel`
- `test_restart_marks_interrupted_jobs_and_tasks`
- `test_restart_preserves_live_cli_and_completed_history`
- `test_restart_recovers_orphan_history_and_is_idempotent`
- `test_running_count_excludes_unmanaged_history`
- `test_scheduler_deduplicates_and_persists_settings`
- `test_single_worker_completion_and_running_cancel`
- `test_start_failure_does_not_stall_queue`
- `test_successful_completion_starts_next_job`

## 검증되지 않음과 적용 전 조건

서버 context·Kubernetes 버전·스토리지·가용 자원·레지스트리 권한은 확인하지 않았습니다.
이미지 빌드/pull, 서버 스키마 검증/dry-run, PVC 바인딩, DB 복원, 실제 데이터 조회·수집·
예측·외부 접속은 **검증되지 않음**입니다. TCP/HTTP 프로세스 probe와 정적 계약 검사는
이 통합 검증을 대신하지 않습니다. CI 원격 실행 결과도 검증되지 않음입니다.

운영자는 실제 이미지 태그·Secret·StorageClass를 설정하고 기존 배치 중지와 데이터 복원을
확인한 뒤에만 `active` overlay를 적용해야 합니다. PostgreSQL 초기화 SQL은 빈 볼륨에만
적용됩니다. 롤백 때는 Kubernetes 배치를 먼저 중지하며 DB·SQLite·모델·원본 볼륨을
삭제하지 않습니다. 전환 후 쓰기는 이전 DB에 자동 반영되지 않습니다.
