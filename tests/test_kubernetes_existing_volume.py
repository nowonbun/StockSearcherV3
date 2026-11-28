"""기존 DB용 렌더링은 클러스터 호출 없이 설정과 비밀정보 경계를 검증합니다."""

import pathlib
import unittest

import yaml

from deploy.kubernetes import render_existing


ROOT = pathlib.Path(__file__).resolve().parents[1]


class ExistingVolumeTest(unittest.TestCase):
    def setUp(self) -> None:
        base = ROOT / "deploy/kubernetes/base"
        config = yaml.safe_load((base / "kustomization.yaml").read_text("utf-8"))
        self.objects = []
        for filename in config["resources"]:
            self.objects.extend(yaml.safe_load_all(
                (base / filename).read_text("utf-8")
            ))
        self.settings = {
            "POSTGRES_VOLUME_PATH": "/root/postgres",
            "KUBERNETES_NODE": "nowonbun",
            "POSTGRES_IMAGE": "postgres:16",
            "BATCH_IMAGE": "stocksearcher-batch:test",
            "VIEWER_IMAGE": "stocksearcher-viewer:test",
            "POSTGRES_USER": "airflow",
            "POSTGRES_DB": "airflow",
            "POSTGRES_PASSWORD": "test-admin-secret",
            "STOCK_DB_HOST": "postgres",
            "STOCK_DB_PORT": "5432",
            "STOCK_DB_USER": "stock_app",
            "STOCK_DB_PASSWORD": "test-app-secret",
            "STOCK_DB_NAME": "stock",
            "BATCH_SCHEDULE_MODE": "collect",
            "BATCH_SCHEDULE_JP": "0 12,18 * * 1-5",
            "BATCH_SCHEDULE_KR": "0 14,20 * * 1-5",
            "BATCH_MAX_SCHEDULE_DELAY_SECONDS": "300",
            "BATCH_TASK_TIMEOUT_SECONDS": "43200",
        }

    def test_existing_volume_is_pinned_and_retained(self) -> None:
        objects = render_existing.render(self.objects, self.settings)
        pv = next(o for o in objects if o["kind"] == "PersistentVolume")
        self.assertEqual(pv["spec"]["local"]["path"], "/root/postgres")
        self.assertEqual(pv["spec"]["persistentVolumeReclaimPolicy"], "Retain")
        affinity = pv["spec"]["nodeAffinity"]["required"]
        self.assertEqual(
            affinity["nodeSelectorTerms"][0]["matchExpressions"][0]["values"],
            ["nowonbun"],
        )
        claim = next(o for o in objects if o["kind"] == "PersistentVolumeClaim"
                     and o["metadata"]["name"] == "postgres-data")
        self.assertEqual(claim["spec"]["storageClassName"], "")
        self.assertEqual(claim["spec"]["volumeName"], pv["metadata"]["name"])

    def test_existing_pgdata_is_guarded_and_credentials_are_references(self) -> None:
        objects = render_existing.render(self.objects, self.settings)
        postgres = next(o for o in objects if o["kind"] == "StatefulSet")
        pod = postgres["spec"]["template"]["spec"]
        env = {e["name"]: e for e in pod["containers"][0]["env"]}
        self.assertEqual(env["PGDATA"]["value"], "/var/lib/postgresql/data")
        self.assertIn("secretKeyRef", env["POSTGRES_USER"]["valueFrom"])
        guard = pod["initContainers"][0]
        self.assertTrue(guard["volumeMounts"][0]["readOnly"])
        self.assertIn("PG_VERSION", guard["command"][2])
        self.assertIn("postmaster.pid", guard["command"][2])
        self.assertNotIn("test-admin-secret", str(objects))
        self.assertNotIn("test-app-secret", str(objects))
        batch = next(o for o in objects if o["kind"] == "Deployment"
                     and o["metadata"]["name"] == "batch")
        self.assertEqual(batch["spec"]["replicas"], 0)

    def test_invalid_paths_and_empty_passwords_are_rejected(self) -> None:
        for key, value in [
            ("POSTGRES_VOLUME_PATH", "/"),
            ("POSTGRES_VOLUME_PATH", "relative"),
            ("POSTGRES_VOLUME_PATH", "/root/../postgres"),
            ("POSTGRES_PASSWORD", ""),
            ("BATCH_IMAGE", "replace-me"),
        ]:
            with self.subTest(key=key, value=value):
                settings = dict(self.settings, **{key: value})
                with self.assertRaises(ValueError):
                    render_existing.render(self.objects, settings)

    def test_explicit_batch_activation_is_single_instance(self) -> None:
        objects = render_existing.render(
            self.objects, self.settings, start_batch=True,
        )
        batch = next(o for o in objects if o["kind"] == "Deployment"
                     and o["metadata"]["name"] == "batch")
        self.assertEqual(batch["spec"]["replicas"], 1)
        self.assertEqual(batch["spec"]["strategy"]["type"], "Recreate")

    def test_web_ports_are_private_by_default(self) -> None:
        objects = render_existing.render(self.objects, self.settings)
        for obj in objects:
            if obj["kind"] not in ("Deployment", "StatefulSet"):
                continue
            for container in obj["spec"]["template"]["spec"]["containers"]:
                for port in container.get("ports", []):
                    self.assertNotIn("hostPort", port)

    def test_explicit_web_exposure_opens_only_requested_lan_ports(self) -> None:
        settings = dict(self.settings, KUBERNETES_NODE_IP="192.168.1.201",
                        BATCH_UI_PORT="4200", VIEWER_PORT="4201")
        objects = render_existing.render(self.objects, settings, expose_web=True)
        exposed = {}
        for obj in objects:
            if obj["kind"] != "Deployment":
                continue
            pod = obj["spec"]["template"]["spec"]
            for container in pod["containers"]:
                for port in container.get("ports", []):
                    if "hostPort" in port:
                        exposed[container["name"]] = (
                            port["hostIP"], port["hostPort"], port["containerPort"],
                        )
                        self.assertEqual(pod["nodeSelector"], {
                            "kubernetes.io/hostname": "nowonbun",
                        })
                        self.assertEqual(obj["spec"]["strategy"]["type"],
                                         "Recreate")
        self.assertEqual(exposed, {
            "batch-web": ("192.168.1.201", 4200, 8002),
            "viewer": ("192.168.1.201", 4201, 8081),
        })

    def test_invalid_web_binding_is_rejected(self) -> None:
        valid = dict(self.settings, KUBERNETES_NODE_IP="192.168.1.201",
                     BATCH_UI_PORT="4200", VIEWER_PORT="4201")
        for key, value in [("KUBERNETES_NODE_IP", "0.0.0.0"),
                           ("BATCH_UI_PORT", "0"),
                           ("VIEWER_PORT", "4200")]:
            with self.subTest(key=key):
                with self.assertRaises(ValueError):
                    render_existing.render(
                        self.objects, dict(valid, **{key: value}), expose_web=True,
                    )


if __name__ == "__main__":
    unittest.main()
