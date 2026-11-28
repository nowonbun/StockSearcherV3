# 기존 PostgreSQL 볼륨 배포 기록

2026-11-28, 대상 Kubernetes context `default`, 노드 `nowonbun`.

## 후속 검증: 전체 서비스 기동 확인

사용자는 서버/K3s를 직접 재시작하지 않았다고 확인했습니다. 이후 추가 재시작이나 배포
변경 없이 재조회한 결과 PostgreSQL 1/1, 배치 1/1, gateway 2/2, 뷰어 1/1이 모두
Running이며 컨테이너 재시작 횟수는 0이었습니다. 앞서 발생한 생성 지연의 근본 원인은
여전히 검증되지 않음입니다. 아래의 초기 실패 기록은 당시 관찰 이력으로 보존합니다.

- 배치 `/health`, 관리 웹 `/health`, 뷰어 메인 화면: HTTP 200.
- 뷰어 `/api/scanner-dates?market=KR` 및 JP: HTTP 200, 실제 DB 날짜 조회 확인.
- MCP Streamable HTTP 초기화·도구 목록·readme·usage·KR list_stocks 호출: 성공.
- 실제 배치 예약은 JP `0 12,18 * * 1-5`, KR `0 14,20 * * 1-5`, Asia/Seoul,
  collect 모드, 두 시장 모두 활성 상태임을 GET `/schedules`로 확인했습니다.
- 실행 컨테이너의 `BATCH_TASK_TIMEOUT_SECONDS=43200`을 확인했습니다.
- 임시 이미지 입력 Pod가 제거된 것을 확인했습니다. 노드 런타임 소켓은 사용하지 않았습니다.
- 실제 수집·예측을 수동으로 실행하지 않았습니다. 기본 날짜 스캐너의 이전 지연과
  모델·SQLite 이력 이전의 미검증 범위는 그대로 남습니다.

## 확인 및 DB 적용 결과

- 사용자가 정정한 `/root/postgres`를 읽기 전용 점검 Pod로 확인했습니다.
  PG_VERSION은 16, 데이터는 디렉터리 바로 아래에 있으며 소유자 UID는 999입니다.
- `pg_controldata`의 기존 상태는 `shut down`, postmaster.pid는 없었습니다.
  외부 테이블스페이스와 별도 shared_preload_libraries 설정은 발견되지 않았습니다.
- 정상 종료 점검을 거친 뒤 기존 경로를 `stocksearcher-existing-postgres` local PV에
  연결했습니다. PVC는 `stocksearcher/postgres-data`, 삭제 정책은 `Retain`입니다.
- `postgres-0`은 PostgreSQL 16.16으로 기동했고 로그에서 기존 데이터 인식과
  `Skipping initialization`, `database system is ready to accept connections`를 확인했습니다.
- 기존 `airflow` 관리자와 `stock_app` 앱 계정의 TCP 로그인이 성공했습니다.
  `airflow`와 `stock` DB, 일봉·주봉의 KR/JP 분리 조회 뷰 네 개가 존재합니다.
- 두 DB의 저장된 collation 버전과 실행 환경 버전은 모두 2.41로 일치했습니다.
  `stock`의 설치 확장은 plpgsql 1.0입니다. DDL·REINDEX·데이터 초기화는 실행하지 않았습니다.
- 실제 비밀번호는 `.env.kubernetes`에서 `stocksearcher-secrets`로 전달했습니다.
  저장소 파일이나 렌더링 결과에 비밀번호를 기록하지 않았습니다.

## 변경 파일과 로컬 검증

- `deploy/kubernetes/render_existing.py`: 환경 파일을 읽어 기존 경로용 PV/PVC·PGDATA·
  Secret 참조를 구성합니다. 정상 종료 guard와 UID 999를 사용하며 배치는 0개로 유지합니다.
  출력은 `deploy/kubernetes/rendered-existing.json`이며 Git/Docker에서 제외합니다.
  사용자가 기존 예약 실행기 중지를 확인했으므로 `--start-batch`로 단일 배치를 요청했습니다.
- `.env.kubernetes.example`, Kubernetes README, Git/Docker 제외 규칙을 갱신했습니다.
  실제 `.env.kubernetes`에는 비밀 값을 유지한 채 볼륨·노드·이미지 설정만 추가했습니다.
- `tests/test_kubernetes_existing_volume.py`를 추가하고 기존 CI Python 명령에 포함했습니다.
- 미구현 렌더러의 실패 테스트를 확인한 뒤 구현했습니다.
  `python -m unittest tests/test_kubernetes_existing_volume.py tests/test_kubernetes_contracts.py tests/test_regression_guard_contract.py -v`에서 최종 11개가 통과했습니다.
- Python 문법, 두 Compose 구성 검사, Git 제외, 비밀번호 없는 출력 검사를 통과했습니다.
  서버 `kubectl apply --dry-run=server`도 19개 자원에서 통과했습니다.

## 이미지 전달 경계

처음 제안한 containerd 소켓 연결 Pod는 자동 심사에서 노드 런타임 제어 권한이
너무 넓다는 이유로 거부됐고 생성되지 않았습니다. 같은 소켓 접근을 재시도하지 않았습니다.
대신 K3s 공식 아카이브 가져오기 경로인 `/var/lib/rancher/k3s/agent/images`만 연결한
임시 Pod를 사용합니다. 노드 루트·런타임 소켓·DB 볼륨은 이 Pod에 연결하지 않습니다.
이 디렉터리는 없었으므로 이미지 입력용으로 생성했고, 서버 여유 공간은 약 196GiB였습니다.
참고: [K3s 이미지 가져오기](https://docs.k3s.io/add-ons/import-images).

## 이미지 빌드와 실제 서비스 검증

- 루트 Dockerfile과 `src/viewer/Dockerfile`로 현재 소스의 이미지를 빌드했습니다.
  두 이미지 모두 K3s 노드 이미지 목록에 반영된 것을 확인했습니다.
- `stocksearcher-batch:k8s-20261128`의 이미지 인덱스 digest:
  `sha256:5586cbb7eabeb8a171be59d70dba73657c4026d08857a8f9732436a40a520ab1`.
- `stocksearcher-viewer:k8s-20261128`의 이미지 인덱스 digest:
  `sha256:6fcd88d495138de52442047ce4da67d50f5b14e7fe58a6da32abe3a7e206f23f`.
- 아카이브 두 개는 서버 `/var/lib/rancher/k3s/agent/images/`의
  `stocksearcher-batch-k8s-20261128.tar`, `stocksearcher-viewer-k8s-20261128.tar`에 보존합니다.
  입력 전용 임시 Pod는 최종 삭제를 확인했습니다. 런타임 소켓은 사용하지 않았습니다.
- Linux 배치 이미지에 저장소를 읽기 전용 마운트하고 네트워크를 차단한 상태로
  `PYTHONPATH=src`, `STOCK_DB_PASSWORD=container-test-password`를 주어
  `python -W error::ResourceWarning -m unittest discover -s tests -v`를 실행했습니다.
  **164개 통과**, 종료 코드 0입니다. 로그는
  `D:/work/StockSearcherV3/data/k8s-validation/linux-python-tests.log`에 보존했습니다.
  이전 Windows 임시 디렉터리 오류와 구분되는 Linux 실행 증거입니다.
- 뷰어는 1/1 Running, 메인 화면 HTTP 200을 확인했습니다.
- 중간에 API 6443 연결 거부·503이 발생했다가 `/readyz` 및 노드 heartbeat가 복구됐습니다.
  사용자는 수동 재시작을 부인했으며 연결 중단 원인은 검증되지 않음입니다.
  CoreDNS 조회 오류 EAI_AGAIN도 관찰했으나
  이후 DNS Service/Pod 직접 질의와 PostgreSQL TCP 연결 검사는 성공했습니다.

## 초기 배포 실패 이력과 원인 분석 한계

- **finding / 원인:** 배치와 gateway는 이미지 반영 후에도 앱 프로세스 실행 전
  컨테이너 생성 단계에서 멈췄습니다. 근본 원인은 검증되지 않음입니다.
- **evidence / 증거:** 배치 0/1, gateway 0/2, `CreateContainerError`,
  `context deadline exceeded`, `failed to reserve container name` 이벤트가 반복됐습니다.
  시작된 컨테이너가 없는 것을 확인하고 해당 앱 Pod를 한 차례 정상 삭제·재생성했으나
  동일 오류가 재현됐습니다. 강제 삭제·노드 런타임 재시작은 하지 않았습니다.
- **next action / 다음 조치:** 이후 앱이 기동되어 후속 검증을 통과했습니다. 원인 분석이
  필요하거나 재발하면 노드 K3s/containerd 로그를 확인합니다. SSH root 로그인이 거부되어
  노드 로그는 확보하지 못했습니다. 노드 전체에 영향을 주는 변경은 별도 확인이 필요합니다.

뷰어의 KR/JP 기본 날짜 조회는 HTTP 제한 시간 내 완료되지 않았습니다.
확인용 조회 두 건이 DB에서 DataFileRead 대기 중인 것을 클라이언트 주소·SQL·PID로
대조한 뒤 `pg_cancel_backend`로 해당 읽기 요청만 취소했습니다. SQL/인덱스는 변경하지
않았습니다. DB 연결 성공과 실제 조회 응답 성능 검증을 동일한 결과로 취급하지 않습니다.

## 남은 운영 경계

### 4200·4201 접속 요청과 승인 후 적용 결과

사용자가 기존 호스트 포트로 접속할 수 없음을 알렸습니다. 기존 Service가 ClusterIP이고
hostPort를 설정하지 않았기 때문에 해당 서버 주소에 직접 연결되지 않는 구성이었습니다.
`render_existing.py`에 명시적 `--expose-web` 옵션과 사설 노드 IP·포트 검증을 추가했습니다.
기본 비공개, 관리 웹/뷰어 포트만 연결, 노드 고정, Recreate, 잘못된 주소·중복 포트 거부를
검사했고 기존 볼륨/구성 테스트와 합쳐 13개가 통과했습니다. 문법·Compose 검사도 통과했습니다.

서버 적용 명령은 자동 안전 심사에서 **무인증 관리 웹 공개에 대한 명시적 승인 부족**으로
거부됐고 실행되지 않았습니다. 실제 서버 포트는 아직 변경하지 않았습니다.
관리 웹에 접속한 사용자가 실행·취소·예약 변경을 할 수 있다는 위험을 고지하고,
사설 서버 IP의 4200·4201 공개에 대한 사용자 결정을 기다립니다.

이후 사용자가 위험 고지에 대해 `응 적용해줘`라고 명시 승인했습니다.
전체 매니페스트에서 gateway와 viewer Deployment 두 개만 추출해 서버 dry-run 후
적용했습니다. 두 Deployment의 rollout이 모두 성공했고, 현재 PC에서 프록시 없이
다음 주소를 직접 조회해 HTTP 200을 확인했습니다.

- `http://192.168.1.201:4200/health`: HTTP 200.
- `http://192.168.1.201:4200/`: 관리 웹 HTTP 200.
- `http://192.168.1.201:4201/`: 뷰어 HTTP 200.

hostIP는 `192.168.1.201`이며 관리 웹 4200→8002, 뷰어 4201→8081만 연결했습니다.
DB·배치 Deployment·MCP 호스트 포트·방화벽은 이 적용에서 변경하지 않았습니다.
무인증 관리 웹의 접근 권한 위험은 유지되며 인증·TLS를 추가한 변경이 아닙니다.

- 배치는 사용자 승인에 따라 단일 인스턴스로 기동했으며 예약 설정을 확인했습니다.
- 모델·기존 배치 SQLite 상태는 자동 이전하지 않았고 실제 수집·예측은 검증되지 않음입니다.
- Service는 ClusterIP로 유지합니다. 승인받은 관리 웹 4200과 뷰어 4201만 사설 노드 IP의
  hostPort로 연결했고, DB 5432와 MCP 8000의 호스트 포트는 공개하지 않았습니다.
- 완료된 DB 점검 Pod 세 개는 삭제했습니다. DB 파일을 삭제·이동·chown하지 않았습니다.
- PV/PVC/namespace 삭제를 복구 방법으로 사용하지 마세요. 기존 서버에서는
  일반 base/active 대신 전용 렌더러의 결과로 갱신해야 합니다.
- 전체 워크로드 기동과 위 HTTP/MCP 호출은 검증했습니다. 모든 조회의 성능이나
  실제 수집·예측·외부 접속까지 검증한 것으로 확대하지 않습니다.
