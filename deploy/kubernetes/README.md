# Kubernetes 운영 안내

기존 서버 Compose의 PostgreSQL·자체 Python 배치·관리 웹·MCP·Nuxt 뷰어를
Kustomize로 배포합니다. 배포 파일은 기존 데이터를 자동 이전하지 않습니다.
Compose는 로컬 개발과 복구용으로 보존합니다.

## 기존 서버 DB 디렉터리를 재사용하는 배포

`/root/postgres`의 기존 PostgreSQL 16을 사용할 때는 아래의 새 볼륨용 base/active를
직접 적용하지 않습니다. `.env.kubernetes`의 `POSTGRES_VOLUME_PATH`, `KUBERNETES_NODE`,
`POSTGRES_IMAGE`, `BATCH_IMAGE`, `VIEWER_IMAGE`를 설정하고 전용 렌더러를 사용합니다.

```text
python deploy/kubernetes/render_existing.py --output deploy/kubernetes/rendered-existing.json
kubectl apply -f deploy/kubernetes/base/namespace.yaml
kubectl -n stocksearcher create secret generic stocksearcher-secrets --from-env-file=.env.kubernetes
kubectl apply --dry-run=server -f deploy/kubernetes/rendered-existing.json
kubectl apply -f deploy/kubernetes/rendered-existing.json
```

Secret 생성 명령은 최초 1회용입니다. 이미 존재하면 비밀정보 갱신 절차를 사용하세요.
렌더러는 DB 연결·관리자 설정과 예약·시간 제한을 Secret 키로 연결하며 실제 값을
출력 JSON에 넣지 않습니다. `rendered*.json`과 실제 환경 파일은 Git/Docker에서 제외됩니다.
50Gi 표기는 PV/PVC 바인딩용 선언이며 기존 디렉터리에 디스크 쿼터를 설정하지 않습니다.

기존 데이터 경로는 단일 노드 `local` PV와 명시적 PVC로 연결하고 `Retain` 정책을 사용합니다.
확인된 데이터 루트에 맞춰 `PGDATA=/var/lib/postgresql/data`를 사용합니다. 컨테이너는 기존
소유자 UID 999로 실행하며 자동 chown이나 빈 DB 초기화를 수행하지 않습니다.
읽기 전용 initContainer가 PG_VERSION=16, postmaster.pid 부재, 정상 종료 상태를
검사합니다. 실패하면 DB를 시작하지 않습니다. 비정상 종료 후에도 이 검사가 막을 수 있으므로
실제 PostgreSQL 복구는 운영자가 백업·실행 상태를 확인한 뒤 수행해야 합니다.
기존 Compose의 DB가 같은 경로를 다시 열지 않도록 중지 상태를 유지하세요.

### 사설 서버의 4200·4201 포트 연결

외부 연결은 기본적으로 비활성입니다. 무인증 관리 웹의 위험을 확인하고 명시적으로
승인한 경우에만 렌더러의 `--expose-web` 옵션을 사용합니다. `.env.kubernetes`의
`KUBERNETES_NODE_IP`, `BATCH_UI_PORT`, `VIEWER_PORT`를 읽어 해당 노드의 사설 IPv4에
관리 웹·뷰어의 hostPort를 연결합니다. DB·MCP 포트는 공개하지 않습니다.

```text
python deploy/kubernetes/render_existing.py --start-batch --expose-web --output deploy/kubernetes/rendered-existing.json
```

기본 예제는 `192.168.1.201:4200` → 관리 웹 8002,
`192.168.1.201:4201` → 뷰어 8081입니다. 웹 Pod는 지정 노드로 고정되며 포트 충돌을
피하도록 Recreate 전략을 사용합니다. 갱신 시에도 `--expose-web` 옵션을 유지해야 합니다.
파일 생성만으로 서버에 적용되지는 않습니다. 실제 적용 전 공개 범위와 포트 점유를
확인하고, 적용 후 클러스터 외부에서 HTTP 접속을 검증해야 합니다.

관리 웹에 접근할 수 있는 사용자는 로그인 없이 배치 실행·취소·예약 변경을 할 수 있습니다.
hostIP 지정은 인증·TLS·방화벽·라우터 접근 제어를 대신하지 않습니다. 운영자의 명시적
승인 없이 이 옵션을 적용하거나 노드 방화벽을 변경하지 마세요.

이미지는 미리 레지스트리에 게시하거나 K3s 이미지 저장소에 가져와야 합니다.
K3s의 공식 아카이브 가져오기는
[이미지 입력 안내](https://docs.k3s.io/add-ons/import-images)를 참고하세요.
로컬 Docker에 이미지가 있다는 것만으로 다른 서버의 K3s에서 사용할 수는 없습니다.

배치는 기본적으로 0개입니다. 기존 스케줄러 중지와 모델·상태 준비를 확인한 후에만
렌더링 명령에 `--start-batch`를 추가하고 결과를 적용하여 단일 배치를 활성화하세요.
이후 활성 상태로 갱신할 때도 같은 옵션을 유지합니다. 기본 base/active를 다시 적용하면 기존 볼륨 연결과
환경 설정이 되돌아갈 수 있으므로 이 서버에서는 전용 렌더링 결과로 업데이트합니다.

## 배포 구조와 전제

| 리소스 | 실행과 영속 상태 | 내부 포트 |
| --- | --- | --- |
| `postgres` StatefulSet | PostgreSQL 16 초기화 이미지, `postgres-data` PVC | 5432 |
| `batch` Deployment | `python -m batch.service`, 큐·예약·이력·로그·수집 산출물·모델 PVC | 8001 |
| `gateway` Deployment | MCP와 관리 웹, 공유 감사 SQLite PVC | 8000, 8002 |
| `viewer` Deployment | 기존 Nuxt 이미지 | 8081 |

관리 웹은 내부 `http://batch:8001`을 사용합니다. MCP와 관리 웹은 같은 Pod에서
`mcp-audit`를 각각 읽기/쓰기와 읽기 전용으로 공유합니다. 이는 서로 다른 노드의
Pod가 하나의 ReadWriteOnce PVC를 마운트하는 문제를 피하기 위한 선택입니다.
두 프로세스의 배포와 장애 경계가 함께 묶이는 비용이 있습니다.

배치와 gateway는 단일 인스턴스·`Recreate` 전략입니다. 배치의 기본 `replicas: 0`은
전환 전 예약 실행을 막기 위한 의도된 설정입니다. 활성화 후에도 1을 초과하거나 HPA,
별도 CronJob, Compose 배치, 호스트 cron을 병행하지 마세요. 업데이트에는 중단이
발생하며 실행 중인 작업이 중단되면 기존 서비스 복구 규칙이 적용됩니다.

### 적용 전에 확인할 서버 입력

- 대상 kubeconfig/context, Linux 워커 노드, 이미지 아키텍처 일치 여부.
- 동적 프로비저닝 가능한 기본 StorageClass. 없으면 `base/storage.yaml`의 각 PVC에
  실제 `storageClassName`을 지정하거나 관리자가 PV를 준비해야 합니다.
- SQLite 상태·감사 볼륨은 flock과 WAL을 지원하는 POSIX 로컬/블록 파일시스템을
  사용합니다. NFS/SMB 공유에 SQLite를 배치하지 마세요.
- PVC 용량과 CPU/메모리는 시작값입니다. 실제 DB·모델·로그 크기와 노드 여유에 맞춰
  수정하세요. 배치 메모리 제한은 8Gi이며 OOM 여부는 서버에서 관찰해야 합니다.
- 모델 PVC는 비어 있습니다. 예측에 필요한 시장별 일봉·주봉 체크포인트를 별도 준비해야
  합니다. 모델 학습은 이 배포에 자동 포함되지 않습니다.
- 모든 Service는 ClusterIP입니다. 무인증 관리 웹·API는 클러스터 내부에서도 신뢰할 수
  있는 사용자/Pod만 접근하도록 해야 합니다. ClusterIP는 인증이나 NetworkPolicy를
  대신하지 않습니다. 외부 공개용 Ingress/NodePort는 기본 제공하지 않습니다.

공식 동작 참고:
[Kustomize 구성](https://kubernetes.io/docs/tasks/manage-kubernetes-objects/kustomization/),
[영속 볼륨](https://kubernetes.io/docs/tasks/configure-pod-container/configure-persistent-volume-storage/),
[단일 인스턴스 상태 저장 앱](https://kubernetes.io/docs/tasks/run-application/run-single-instance-stateful-application/).

## 이미지와 비밀정보 준비

### 기존 Compose 환경 파일을 옮겨 적을 때

프로젝트 루트의 `.env.kubernetes.example`을 `.env.kubernetes`로 복사하여 기존 값을
옮겨 적을 수 있습니다. `.env.kubernetes`는 Git 및 Docker 빌드 컨텍스트에서 제외합니다.
비밀번호가 없는 로컬 샘플도 함께 제공하며 실제 운영 비밀번호는 사용자가 입력해야 합니다.

`KEY=VALUE` 문법은 유지하되 값에 따옴표를 붙이거나 `${변수}` 치환을 사용하지 마세요.
공백이 있는 cron도 따옴표 없이 입력하고 주석은 별도 줄에 둡니다.
Compose의 `.env` 자동 보간 기능과 Kubernetes 환경 파일 입력을 동일하게 취급하지 않습니다.

**기본 base 구성을 사용할 때는 파일 생성만으로 모든 설정이 연결되지는 않습니다.** base는
Secret의 비밀번호 두 개만 읽고, 나머지 DB·배치 설정은 base YAML/ConfigMap을 사용합니다.
특히 기존 `airflow` 관리자와 이 구성의 기본 `postgres` 관리자는 다르므로 기존 볼륨을
연결하기 전에 환경 변수·probe·PGDATA 경로를 함께 조정해야 합니다.
포트 값은 Compose 호스트 포트의 참고값이며 Service나 port-forward를 자동 변경하지 않습니다.
이 파일에 기존 값을 붙여넣었다는 이유만으로 배포하거나 DB를 전환하지 마세요.

새 Secret을 만들 때는 아래의 기존 `secrets.env` 방식 대신 다음 파일을 사용할 수 있습니다.
이 명령은 파일의 모든 키를 Secret에 보관하지만 컨테이너에는 매니페스트가 참조한 키만
전달합니다. 비어 있는 비밀번호를 채우고 대상 context·namespace를 확인한 뒤 실행합니다.

```text
kubectl -n stocksearcher create secret generic stocksearcher-secrets --from-env-file=.env.kubernetes
```

이미 Secret이 있으면 이 생성 명령을 반복하지 말고 별도 갱신 절차를 사용합니다.

### 이미지 준비와 기존 비밀번호 전용 파일 방식

프로젝트 루트에서 작업합니다. 아래 명령은 운영자가 확인한 서버에서 실행할 절차이며
이번 변경에서 실행한 명령이 아닙니다. `replace-me`는 실제 게시할 동일 소스 커밋의
`sha-커밋값` 태그로 바꾸세요. 이미 게시된 이미지가 있다면 빌드는 생략할 수 있습니다.

```text
docker build -t ghcr.io/nowonbun/stockersearcher_v3-batch:replace-me .
docker build -t ghcr.io/nowonbun/stockersearcher_v3-viewer:replace-me src/viewer
docker build -t ghcr.io/nowonbun/stockersearcher_v3-postgres:replace-me src/database/init
docker push ghcr.io/nowonbun/stockersearcher_v3-batch:replace-me
docker push ghcr.io/nowonbun/stockersearcher_v3-viewer:replace-me
docker push ghcr.io/nowonbun/stockersearcher_v3-postgres:replace-me
```

`base/kustomization.yaml`의 세 `images[].newTag`를 실제 태그로 변경합니다.
PostgreSQL은 일반 `postgres:16`이 아니라 기존 초기화 SQL을 포함한 프로젝트 이미지가
필요합니다. 다른 레지스트리는 `newName`도 변경합니다. 비공개 이미지라면 해당
namespace에 레지스트리 Secret을 별도 생성하고 각 Pod의 `imagePullSecrets`에
연결해야 합니다. 레지스트리 토큰은 저장소에 기록하지 마세요.

`secrets.env.example`을 같은 디렉터리의 `secrets.env`로 복사하고 두 빈 값을 채웁니다.
새 클러스터의 관리자 `POSTGRES_PASSWORD`와 앱 `STOCK_DB_PASSWORD`를 분리하세요.
기존 역할을 사용하면 앱 비밀번호는 실제 역할과 일치해야 합니다.
Secret 변경만으로 기존 PostgreSQL 역할 비밀번호가 변경되지는 않습니다.
`stock-db` ConfigMap의 앱 사용자와 DB 이름도 기존 데이터에 맞춥니다.
기본 `postgres` 관리자와 `stock_app`은 서로 다른 역할이어야 합니다.

```text
kubectl config current-context
kubectl get nodes
kubectl get storageclass
kubectl apply -f deploy/kubernetes/base/namespace.yaml
kubectl -n stocksearcher create secret generic stocksearcher-secrets --from-env-file=deploy/kubernetes/secrets.env
kubectl kustomize deploy/kubernetes
kubectl apply --dry-run=server -k deploy/kubernetes
```

빈 비밀번호, `replace-me` 이미지, 잘못된 context, 스토리지 미준비 상태라면 적용하지
마세요. `secrets.env`는 Git/Docker context에서 제외했습니다. 파일 권한을 운영자만
읽도록 제한하고 보관 정책에 따라 관리하세요. 기존 Secret이 있으면 `create`를
반복하지 말고 운영 비밀정보 갱신 절차를 사용합니다. Kustomize 렌더링에는 Secret
본문이 포함되지 않습니다.

## 최초 적용과 데이터 전환

### 기존 Compose에서 이전할 때

1. 실행 중인 배치가 끝날 때까지 기다린 후 기존 Compose의 `batch`와 `batch-web`을
   중지합니다. Prefect/Airflow/호스트 cron 등 별도 수집 예약도 없는지 확인합니다.
   아래에는 볼륨을 삭제하는 명령을 사용하지 않습니다.
2. PostgreSQL `stock` DB를 논리 백업하고 복구 가능성을 확인합니다. 기존 DB 볼륨을
   Kubernetes PVC로 자동 재사용하지 않습니다. 이 구성의 기본 관리자 DB는 `postgres`이며
   기존 `airflow` 메타데이터 DB를 변경하거나 자동 이전하지 않습니다.
3. 중지된 배치의 `manager.sqlite3`, `history.sqlite3`, 잠금 디렉터리 및 로그를 백업합니다.
   기존 `./data/log`의 실제 로그는 새 `batch-state`의 `logs/` 아래로 별도 복사합니다.
   SQLite는 정상 종료 후 백업하거나 SQLite backup API를 사용합니다. 실행 중 파일이나
   WAL을 빠뜨린 복사본을 사용하지 마세요.
4. `stock-data`, 기존 `MODEL_DIR`, 필요한 MCP 감사 기록도 백업합니다.
   감사 DB는 기존 MCP를 중지한 후 일관된 복사본을 확보합니다.

기존 중지 명령 예시는 `.env.server`를 사용하는 서버 Compose 기준입니다.

```text
docker compose -f docker-compose.server.yml --env-file .env.server stop batch batch-web
```

### Kubernetes 자원 생성과 복원

```text
kubectl apply -k deploy/kubernetes
kubectl -n stocksearcher get pods,pvc,services
kubectl -n stocksearcher rollout status statefulset/postgres --timeout=600s
```

배치는 아직 0개입니다. PostgreSQL 초기화 SQL은 **빈 PGDATA에서만** 자동 실행됩니다.
기존 볼륨에는 다시 실행되지 않습니다. PostgreSQL readiness는 연결 수락 여부만
검사하며, 실제 데이터·분리 뷰·모델의 준비 완료를 보장하지 않습니다.

기존 DB 백업 복원은 새 Kubernetes `stock` DB만 대상으로 수행합니다. 초기화 이미지가
생성한 테이블과 전체 스키마 덤프가 충돌할 수 있으므로, 운영자가 승인한 복원 계획에 따라
새 대상만 정리하거나 빈 복원용 DB를 준비해야 합니다. 원본 DB에서 DROP/clean을 실행하지
마세요. 기본 구성은 기존 `airflow` 관리자 역할을 만들지 않습니다. 덤프의 소유권·권한은
`stock_app` 역할로 매핑해야 합니다. 복원 전후 테이블·행 수·시장별 최신 날짜·필수
`stock_data_split_{kr,jp}` 및 `stock_data_split_week_{kr,jp}` 뷰를 대조하세요.
이 절차는 데이터 자동 마이그레이션 스크립트를 제공하지 않습니다.

모델과 배치 상태를 복원할 때는 `seed-pod.yaml.example`의 이미지를 실제 batch 이미지로
변경한 뒤 임시 Pod를 사용합니다. 같은 PVC를 사용하는 배치는 계속 0개로 유지합니다.
복원 없이 새로 시작하는 경우에도 예측용 모델 파일은 별도 준비해야 합니다.

```text
kubectl apply -f deploy/kubernetes/seed-pod.yaml.example
kubectl -n stocksearcher wait --for=condition=Ready pod/volume-seed --timeout=300s
kubectl -n stocksearcher cp /srv/stock-backup/models/. volume-seed:/seed/models/
kubectl -n stocksearcher cp /srv/stock-backup/batch-state/. volume-seed:/seed/batch-state/
kubectl -n stocksearcher cp /srv/stock-backup/stock-data/. volume-seed:/seed/stock-data/
kubectl -n stocksearcher delete pod volume-seed --wait=true
```

`/srv/stock-backup`은 예시 경로입니다. 실제 백업 경로로 바꾸세요. `kubectl cp`는 batch
이미지의 tar를 사용합니다. 비공개 레지스트리라면 임시 Pod에도 `imagePullSecrets`를
설정합니다. 모델 파일은 batch 컨테이너가 읽을 수 있어야 합니다.
WaitForFirstConsumer StorageClass에서는 PVC가 소비 Pod 생성 전 Pending일 수 있습니다.
로컬 PV로 생성된 볼륨은 노드 장애 시 자동 데이터 복제를 제공하지 않습니다.

감사 기록을 이전한다면 `gateway`를 0개로 축소하고 완전히 종료된 것을 확인한 뒤,
임시 seed Pod에 `mcp-audit` PVC를 추가 마운트하여 중지 시점의 일관된 SQLite 복사본을
옮깁니다. seed Pod 삭제 후 gateway를 1개로 복구합니다.

### 배치 활성화

DB 복원·모델·볼륨·원본 스케줄러 중지 확인이 끝나면 `active` overlay를 적용합니다.
기본 구성은 0개를 유지하고 이 overlay만 배치를 1개로 활성화합니다.
이후 업데이트도 `active`를 사용하세요. 기본 디렉터리를 다시 적용하면 배치가 중지됩니다.

```text
kubectl kustomize deploy/kubernetes/active
kubectl apply --dry-run=server -k deploy/kubernetes/active
kubectl apply -k deploy/kubernetes/active
kubectl -n stocksearcher rollout status deployment/batch --timeout=300s
kubectl -n stocksearcher rollout status deployment/gateway --timeout=300s
kubectl -n stocksearcher rollout status deployment/viewer --timeout=300s
kubectl -n stocksearcher logs deployment/batch --tail=100
```

배치 시작 시 저장된 활성 예약과 대기 작업을 처리할 수 있습니다. 복원본의 큐·예약을
검토한 뒤 활성화하세요. 기존 SQLite 예약 설정은 초기 환경 변수보다 우선합니다.
`collect` 모드에도 DB 스키마/뷰가 필요하며 `predict`/`full`은 모델도 필요합니다.
검증을 위해 무단으로 실제 수집이나 예측 작업을 실행하지 마세요.

## 접속과 운영 변경

각 포워딩은 별도 터미널에서 실행합니다. 기본 loopback 바인딩을 유지하세요.

```text
kubectl -n stocksearcher port-forward service/batch-web 4200:8002
kubectl -n stocksearcher port-forward service/viewer 4201:8081
kubectl -n stocksearcher port-forward service/mcp 8000:8000
```

관리 화면은 `http://localhost:4200`, 뷰어는 `http://localhost:4201`, MCP는
`http://localhost:8000/mcp`입니다. 원격 서버에서 포워딩하면 그 서버의 localhost에만
열리므로 로컬 PC에서 kubeconfig로 실행하거나 SSH 터널을 사용하세요.
관리 웹은 인증이 없으며 접근자는 실행·취소·예약을 변경할 수 있습니다.
외부 제공이 필요하면 별도 인증·TLS·접근 제한과 Ingress controller를 먼저 정하고,
MCP의 `MCP_ALLOWED_HOSTS`에 실제 `호스트:포트`를 명시해야 합니다. 와일드카드 허용을
기본값으로 사용하지 않습니다.

일반 ConfigMap과 외부 Secret의 환경 변수 변경은 기존 Pod에 자동 반영되지 않습니다.
작업이 없는 시점에 해당 Deployment를 `kubectl rollout restart`로 재시작합니다.
DB 비밀번호는 실제 역할과 Secret을 일치시킨 뒤 소비자를 재시작해야 합니다.
PostgreSQL 초기화 환경 변수만 변경해서 기존 역할이나 DB가 바뀐다고 가정하지 마세요.

## 검증 범위와 복구

저장소 테스트는 네트워크 없이 Service 연결·PVC·Secret 참조·단일 배치·초기 정지·
감사 볼륨 동시 배치 계약을 검사합니다.

```text
python -m unittest tests/test_kubernetes_contracts.py -v
kubectl kustomize deploy/kubernetes
```

MCP·뷰어 TCP probe는 포트 개방만 확인하고 실제 쿼리·MCP 프로토콜 성공은 검사하지
않습니다. 이미지 pull/build, 서버 dry-run, PV 프로비저닝, DB 복원, 실제 수집/예측,
외부 접근은 서버에서 별도 확인해야 하며 로컬 정적 검사만으로는 **검증되지 않음**입니다.
로그 PVC는 보관량을 자동 제한하지 않으므로 용량·백업·보관 주기를 운영자가 관리합니다.

복구 시 Kubernetes 배치를 먼저 0개로 줄이고 Pod 종료를 확인한 뒤 이전 Compose
스케줄러를 시작합니다. Kubernetes와 Compose를 동시에 실행하지 마세요.
전환 후 새 DB에 쓴 데이터는 이전 Compose DB로 자동 역동기화되지 않습니다.
이 경우 쓰기를 중지하고 데이터 대조·백업/복원 계획을 먼저 결정해야 합니다.
이미지 롤백과 DB·SQLite·모델 복원은 별개입니다.

`kubectl delete -k`, namespace/PVC 삭제, `docker compose down -v`를 복구 명령으로
사용하지 마세요. PVC 삭제 시 StorageClass/PV reclaim 정책에 따라 실제 데이터도
삭제될 수 있습니다. 기존/신규 DB와 볼륨의 백업을 검증할 때까지 모두 보존합니다.
