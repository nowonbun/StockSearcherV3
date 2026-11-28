"""클러스터를 변경하지 않고 기존 PostgreSQL 볼륨용 매니페스트를 렌더링합니다."""

import argparse
import copy
import ipaddress
import json
import pathlib
import re
import subprocess

import yaml


DB_KEYS = (
    "STOCK_DB_HOST", "STOCK_DB_PORT", "STOCK_DB_NAME", "STOCK_DB_USER",
    "STOCK_DB_PASSWORD",
)
BATCH_KEYS = (
    "BATCH_SCHEDULE_MODE", "BATCH_SCHEDULE_JP", "BATCH_SCHEDULE_KR",
    "BATCH_MAX_SCHEDULE_DELAY_SECONDS", "BATCH_TASK_TIMEOUT_SECONDS",
)


def load_settings(path: pathlib.Path) -> dict[str, str]:
    """중복 키와 Compose 보간을 거부하고 KEY=VALUE 파일을 읽습니다."""
    settings = {}
    for number, line in enumerate(path.read_text("utf-8-sig").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if (not separator or not re.fullmatch(r"[A-Z][A-Z0-9_]*", key)
                or key in settings):
            raise ValueError(f"잘못되거나 중복된 환경 설정 키: line={number}")
        if value.startswith(("'", '"')) or "${" in value:
            raise ValueError(f"따옴표 또는 변수 보간 미지원: key={key}")
        settings[key] = value
    return settings


def _secret_env(keys: tuple[str, ...]) -> list[dict]:
    return [
        {"name": key, "valueFrom": {"secretKeyRef": {
            "name": "stocksearcher-secrets", "key": key,
        }}} for key in keys
    ]


def _override_env(container: dict, keys: tuple[str, ...]) -> None:
    container["env"] = [
        e for e in container.get("env", []) if e["name"] not in keys
    ] + _secret_env(keys)


def _validate(settings: dict[str, str]) -> None:
    required = DB_KEYS + BATCH_KEYS + (
        "POSTGRES_USER", "POSTGRES_DB", "POSTGRES_PASSWORD",
        "POSTGRES_VOLUME_PATH", "KUBERNETES_NODE", "POSTGRES_IMAGE",
        "BATCH_IMAGE", "VIEWER_IMAGE",
    )
    missing = [key for key in required if not settings.get(key)]
    if missing:
        raise ValueError(f"필수 설정 누락: {', '.join(missing)}")
    path = pathlib.PurePosixPath(settings["POSTGRES_VOLUME_PATH"])
    if (not path.is_absolute() or str(path) == "/" or ".." in path.parts
            or str(path) != settings["POSTGRES_VOLUME_PATH"]):
        raise ValueError("POSTGRES_VOLUME_PATH는 단일 절대 Linux 경로여야 합니다")
    if settings["STOCK_DB_HOST"] != "postgres":
        raise ValueError("이 구성의 STOCK_DB_HOST는 내부 Service postgres여야 합니다")
    if settings["STOCK_DB_PORT"] != "5432":
        raise ValueError("이 구성의 STOCK_DB_PORT는 5432여야 합니다")
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]*", settings["KUBERNETES_NODE"]):
        raise ValueError("KUBERNETES_NODE 형식 오류")
    for key in ("POSTGRES_IMAGE", "BATCH_IMAGE", "VIEWER_IMAGE"):
        if "replace-me" in settings[key] or any(c.isspace() for c in settings[key]):
            raise ValueError(f"실제 이미지 주소 필요: key={key}")
    if settings["POSTGRES_IMAGE"] != "postgres:16":
        raise ValueError("검증된 기존 볼륨은 postgres:16 이미지를 사용해야 합니다")
    for key in ("BATCH_TASK_TIMEOUT_SECONDS", "BATCH_MAX_SCHEDULE_DELAY_SECONDS"):
        if not settings[key].isdigit() or int(settings[key]) <= 0:
            raise ValueError(f"양의 정수 필요: key={key}")
    if settings["BATCH_SCHEDULE_MODE"] not in ("collect", "predict", "full"):
        raise ValueError("BATCH_SCHEDULE_MODE 형식 오류")


def _postgres(pod: dict, settings: dict[str, str]) -> None:
    """빈 DB 생성과 중복 실행을 막고 기존 UID/PGDATA를 유지합니다."""
    container = pod["containers"][0]
    container["image"] = settings["POSTGRES_IMAGE"]
    container["env"] = [
        {"name": "PGDATA", "value": "/var/lib/postgresql/data"},
    ] + _secret_env((
        "POSTGRES_USER", "POSTGRES_DB", "POSTGRES_PASSWORD",
        "STOCK_DB_NAME", "STOCK_DB_USER", "STOCK_DB_PASSWORD",
    ))
    for name in ("startupProbe", "readinessProbe"):
        container[name]["exec"]["command"] = [
            "sh", "-ec", 'pg_isready -h 127.0.0.1 -U "$POSTGRES_USER" '
            '-d "$POSTGRES_DB"',
        ]
    security = {
        "runAsUser": 999, "runAsGroup": 0,
        "allowPrivilegeEscalation": False, "capabilities": {"drop": ["ALL"]},
    }
    container["securityContext"] = security
    pod["initContainers"] = [{
        "name": "verify-existing-pgdata",
        "image": settings["POSTGRES_IMAGE"],
        "securityContext": copy.deepcopy(security),
        "command": ["sh", "-ec", (
            'test "$(cat /data/PG_VERSION)" = 16; '
            'test ! -e /data/postmaster.pid; '
            'LC_ALL=C /usr/lib/postgresql/16/bin/pg_controldata /data '
            '| grep -Eq "^Database cluster state:[[:space:]]+shut down$"'
        )],
        "volumeMounts": [{
            "name": "postgres-data", "mountPath": "/data", "readOnly": True,
        }],
        "resources": {
            "requests": {"cpu": "10m", "memory": "32Mi"},
            "limits": {"cpu": "100m", "memory": "128Mi"},
        },
    }]


def _web_bindings(settings: dict[str, str]) -> dict[str, int]:
    """명시한 사설 노드 IP와 중복되지 않는 웹 포트 두 개를 검증합니다."""
    address = ipaddress.IPv4Address(settings.get("KUBERNETES_NODE_IP", ""))
    if (not address.is_private or address.is_unspecified
            or address.is_loopback or address.is_multicast):
        raise ValueError("KUBERNETES_NODE_IP는 실제 사설 노드 IPv4여야 합니다")
    ports = {}
    for name, key in (("batch-web", "BATCH_UI_PORT"), ("viewer", "VIEWER_PORT")):
        value = settings.get(key, "")
        if not value.isdigit() or not 1 <= int(value) <= 65535:
            raise ValueError(f"올바른 웹 포트 필요: key={key}")
        ports[name] = int(value)
    if len(set(ports.values())) != 2:
        raise ValueError("관리 웹과 뷰어의 노드 포트는 달라야 합니다")
    return ports


def render(
    objects: list[dict], settings: dict[str, str], *, start_batch: bool = False,
    expose_web: bool = False,
) -> list[dict]:
    """비밀 값 없이 기존 볼륨과 Secret 키를 참조하는 자원을 반환합니다.

    원본 객체를 수정하지 않습니다. 배치는 기본적으로 0개를 유지합니다.
    """
    _validate(settings)
    web_ports = _web_bindings(settings) if expose_web else {}
    result = copy.deepcopy(objects)
    for obj in result:
        kind, name = obj["kind"], obj["metadata"]["name"]
        if kind == "PersistentVolumeClaim" and name == "postgres-data":
            obj["spec"].update({
                "storageClassName": "", "volumeName": "stocksearcher-existing-postgres",
            })
        if kind not in ("Deployment", "StatefulSet"):
            continue
        pod = obj["spec"]["template"]["spec"]
        if name == "batch":
            obj["spec"]["replicas"] = 1 if start_batch else 0
        if name == "postgres":
            _postgres(pod, settings)
            continue
        if expose_web and name in ("gateway", "viewer"):
            obj["spec"]["strategy"] = {"type": "Recreate", "rollingUpdate": None}
            pod["nodeSelector"] = {
                "kubernetes.io/hostname": settings["KUBERNETES_NODE"],
            }
        for container in pod["containers"]:
            container["image"] = settings[
                "VIEWER_IMAGE" if name == "viewer" else "BATCH_IMAGE"
            ]
            if container["name"] != "batch-web":
                _override_env(container, DB_KEYS)
            if name == "batch":
                _override_env(container, BATCH_KEYS)
            if container["name"] in web_ports:
                for port in container["ports"]:
                    port["hostIP"] = settings["KUBERNETES_NODE_IP"]
                    port["hostPort"] = web_ports[container["name"]]
    result.append({
        "apiVersion": "v1", "kind": "PersistentVolume",
        "metadata": {"name": "stocksearcher-existing-postgres"},
        "spec": {
            "capacity": {"storage": "50Gi"},
            "volumeMode": "Filesystem", "accessModes": ["ReadWriteOnce"],
            "persistentVolumeReclaimPolicy": "Retain", "storageClassName": "",
            "claimRef": {"namespace": "stocksearcher", "name": "postgres-data"},
            "local": {"path": settings["POSTGRES_VOLUME_PATH"]},
            "nodeAffinity": {"required": {"nodeSelectorTerms": [{
                "matchExpressions": [{
                    "key": "kubernetes.io/hostname", "operator": "In",
                    "values": [settings["KUBERNETES_NODE"]],
                }],
            }]}},
        },
    })
    return result


def main() -> None:
    """환경 파일을 읽고 Secret 본문이 없는 JSON List를 출력합니다."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=pathlib.Path, default=".env.kubernetes")
    parser.add_argument("--output", type=pathlib.Path, required=True)
    parser.add_argument("--start-batch", action="store_true",
                        help="기존 예약 실행기 중지 확인 후 단일 배치 활성화")
    parser.add_argument("--expose-web", action="store_true",
                        help="명시한 사설 노드 IP에 관리 웹·뷰어 포트 연결")
    args = parser.parse_args()
    base = pathlib.Path(__file__).resolve().parent
    text = subprocess.check_output(
        ["kubectl", "kustomize", str(base)], encoding="utf-8"
    )
    objects = render(list(yaml.safe_load_all(text)), load_settings(args.env_file),
                     start_batch=args.start_batch, expose_web=args.expose_web)
    args.output.write_text(
        json.dumps({"apiVersion": "v1", "kind": "List", "items": objects},
                   ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    count = 1 if args.start_batch else 0
    print(f"Rendered {len(objects)} resources; batch replicas={count}; no Secret values")


if __name__ == "__main__":
    main()
