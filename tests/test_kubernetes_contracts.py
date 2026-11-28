"""클러스터 연결 없이 Kubernetes 배포의 저장소·실행·보안 계약을 검사합니다."""

import pathlib
import unittest

import yaml


ROOT = pathlib.Path(__file__).resolve().parents[1]
K8S = ROOT / "deploy" / "kubernetes" / "base"


class KubernetesContractsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.assertTrue(K8S.is_dir(), "Kubernetes deployment must exist")
        config = yaml.safe_load(
            (K8S / "kustomization.yaml").read_text(encoding="utf-8")
        )
        self.objects = {}
        for filename in config["resources"]:
            for obj in yaml.safe_load_all(
                (K8S / filename).read_text(encoding="utf-8")
            ):
                key = (obj["kind"], obj["metadata"]["name"])
                self.assertNotIn(key, self.objects)
                self.objects[key] = obj

    def test_single_scheduler_is_stopped_until_cutover(self) -> None:
        spec = self.objects[("Deployment", "batch")]["spec"]
        self.assertEqual(spec["replicas"], 0)
        self.assertEqual(spec["strategy"]["type"], "Recreate")
        self.assertFalse(any(key[0] == "CronJob" for key in self.objects))
        pod = spec["template"]["spec"]
        self.assertGreaterEqual(pod["terminationGracePeriodSeconds"], 30)
        container = pod["containers"][0]
        self.assertEqual(container["command"], ["python", "-m", "batch.service"])
        self.assertEqual(container["readinessProbe"]["httpGet"]["path"], "/health")

    def test_active_overlay_enables_only_one_batch(self) -> None:
        active = yaml.safe_load(
            (K8S.parent / "active" / "kustomization.yaml").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(active["resources"], ["../base"])
        self.assertEqual(active["replicas"], [{"name": "batch", "count": 1}])

    def test_all_services_are_private_and_select_real_ports(self) -> None:
        pods = []
        for (kind, _), obj in self.objects.items():
            if kind in ("Deployment", "StatefulSet"):
                pods.append(obj["spec"]["template"])
        services = {
            name: obj for (kind, name), obj in self.objects.items()
            if kind == "Service"
        }
        self.assertEqual(set(services), {
            "postgres", "batch", "batch-web", "mcp", "viewer",
        })
        for name, service in services.items():
            with self.subTest(service=name):
                spec = service["spec"]
                self.assertEqual(spec.get("type", "ClusterIP"), "ClusterIP")
                matches = [
                    pod for pod in pods
                    if spec["selector"].items() <= pod["metadata"]["labels"].items()
                ]
                self.assertEqual(len(matches), 1)
                ports = set()
                for container in matches[0]["spec"]["containers"]:
                    ports.update(p["containerPort"] for p in container["ports"])
                for port in spec["ports"]:
                    self.assertIn(port["targetPort"], ports)
                    self.assertNotIn("nodePort", port)

    def test_persistent_mounts_and_audit_colocation(self) -> None:
        claims = {
            name for kind, name in self.objects if kind == "PersistentVolumeClaim"
        }
        self.assertEqual(claims, {
            "postgres-data", "batch-state", "stock-data", "models", "mcp-audit",
        })
        for name in claims:
            self.assertEqual(
                self.objects[("PersistentVolumeClaim", name)]["spec"]["accessModes"],
                ["ReadWriteOnce"],
            )
        gateway = self.objects[("Deployment", "gateway")]["spec"]
        self.assertEqual(gateway["replicas"], 1)
        self.assertEqual(gateway["strategy"]["type"], "Recreate")
        containers = {
            c["name"]: c for c in gateway["template"]["spec"]["containers"]
        }
        self.assertEqual(set(containers), {"mcp", "batch-web"})
        for name, container in containers.items():
            mount = container["volumeMounts"][0]
            self.assertEqual(mount["mountPath"], "/var/lib/stock-mcp")
            self.assertEqual(mount.get("readOnly", False), name == "batch-web")
        batch = self.objects[("Deployment", "batch")]["spec"]["template"]["spec"]
        mounts = batch["containers"][0]["volumeMounts"]
        models = next(m for m in mounts if m["name"] == "models")
        self.assertTrue(models["readOnly"])
        self.assertEqual(models["mountPath"], "/opt/stocksearcher/models")

    def test_volume_and_secret_references_resolve(self) -> None:
        for (kind, name), obj in self.objects.items():
            if kind not in ("Deployment", "StatefulSet"):
                continue
            pod = obj["spec"]["template"]["spec"]
            self.assertFalse(pod["automountServiceAccountToken"])
            volumes = {v["name"]: v for v in pod.get("volumes", [])}
            for volume in volumes.values():
                claim = volume["persistentVolumeClaim"]["claimName"]
                self.assertIn(("PersistentVolumeClaim", claim), self.objects)
            for container in pod["containers"]:
                with self.subTest(workload=name, container=container["name"]):
                    self.assertIn("requests", container["resources"])
                    self.assertIn("limits", container["resources"])
                    self.assertIn("readinessProbe", container)
                    self.assertIn("startupProbe", container)
                    for mount in container.get("volumeMounts", []):
                        self.assertIn(mount["name"], volumes)
                    for env in container.get("env", []):
                        if "PASSWORD" in env["name"]:
                            ref = env["valueFrom"]["secretKeyRef"]
                            self.assertEqual(ref["name"], "stocksearcher-secrets")
                            self.assertEqual(ref["key"], env["name"])
                    for source in container.get("envFrom", []):
                        self.assertIn(
                            ("ConfigMap", source["configMapRef"]["name"]),
                            self.objects,
                        )
        self.assertFalse(any(key[0] == "Secret" for key in self.objects))

    def test_database_initialization_and_data_directory(self) -> None:
        postgres = self.objects[("StatefulSet", "postgres")]["spec"]
        self.assertEqual(postgres["replicas"], 1)
        container = postgres["template"]["spec"]["containers"][0]
        env = {item["name"]: item for item in container["env"]}
        self.assertEqual(env["PGDATA"]["value"], "/var/lib/postgresql/data/pgdata")
        self.assertEqual(env["POSTGRES_DB"]["value"], "postgres")
        self.assertEqual(env["POSTGRES_USER"]["value"], "postgres")
        for key in ("STOCK_DB_USER", "STOCK_DB_NAME"):
            self.assertEqual(env[key]["valueFrom"]["configMapKeyRef"]["key"], key)


if __name__ == "__main__":
    unittest.main()
