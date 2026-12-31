from __future__ import annotations

import argparse
import io
import json
import os
import sys
import unittest
import tempfile
import urllib.error
from contextlib import ExitStack
from itertools import count
from pathlib import Path
from unittest.mock import patch, MagicMock

from infra import coolify_release as release
from infra import smokecheck
from infra import verify_runner


APPLICATION_UUID = "b" * 24
DEPLOYMENT_UUID = "d" * 24
ROLLBACK_UUID = "r" * 24
OLD_DIGEST = f"sha256:{'1' * 64}"
NEW_DIGEST = f"sha256:{'2' * 64}"
OLD_REVISION = "3" * 40
NEW_REVISION = "4" * 40


def sample_contract() -> dict[str, object]:
    return {
        "name": "netfilmx-movie-catalog",
        "build_pack": "dockerimage",
        "docker_registry_image_name": "ghcr.io/szczepangrela/netfilmx-movie-catalog",
        "fqdn": "https://catalogue.example.test:8080",
        "redirect": "both",
        "ports_exposes": "8080",
        "ports_mappings": None,
        "health_check_enabled": True,
        "health_check_type": "cmd",
        "health_check_command": "dotnet NetFilmx_Web.dll healthcheck",
        "health_check_interval": 5,
        "health_check_timeout": 5,
        "health_check_retries": 10,
        "health_check_start_period": 10,
        "custom_network_aliases": None,
        "destination_type": "App\\Models\\StandaloneDocker",
        "destination_id": 42,
        "max_restart_count": 10,
        "limits_memory": "512m",
        "limits_memory_swap": "512m",
        "limits_memory_swappiness": 0,
        "limits_memory_reservation": "128m",
        "limits_cpus": "1",
        "limits_cpu_shares": 1024,
        "custom_docker_run_options": "--cap-drop=ALL --init",
        "settings": {
            "connect_to_docker_network": False,
            "docker_images_to_keep": 2,
            "is_consistent_container_name_enabled": False,
            "is_container_label_readonly_enabled": True,
            "is_force_https_enabled": False,
            "stop_grace_period": None,
        },
    }


class FakeClient:
    def __init__(self, expected: dict[str, object], statuses: list[list[str]]) -> None:
        self.application = expected | {
            "id": 1,
            "uuid": APPLICATION_UUID,
            "status": "running:healthy",
            "docker_registry_image_tag": release.digest_to_tag(OLD_DIGEST),
        }
        self.statuses_to_queue = [list(values) for values in statuses]
        self.deployment_statuses: dict[str, list[str]] = {}
        self.updates: list[str] = []
        self.queued: list[str] = []
        self.cancelled: list[str] = []
        self.application_deployments: list[dict[str, object]] = []
        self.live_revision = OLD_REVISION

    def get_application(self, application_uuid: str) -> dict[str, object]:
        assert application_uuid == APPLICATION_UUID
        return dict(self.application)

    def update_tag(self, application_uuid: str, tag: str) -> None:
        assert application_uuid == APPLICATION_UUID
        self.updates.append(tag)
        self.application["docker_registry_image_tag"] = tag

    def list_application_deployments(
        self,
        application_uuid: str,
    ) -> list[dict[str, object]]:
        assert application_uuid == APPLICATION_UUID
        return list(self.application_deployments)

    def queue_deployment(self, application_uuid: str) -> str:
        assert application_uuid == APPLICATION_UUID
        deployment_uuid = DEPLOYMENT_UUID if not self.queued else ROLLBACK_UUID
        self.queued.append(deployment_uuid)
        self.deployment_statuses[deployment_uuid] = self.statuses_to_queue.pop(0)
        return deployment_uuid

    def get_deployment(self, deployment_uuid: str) -> dict[str, object]:
        statuses = self.deployment_statuses[deployment_uuid]
        status = statuses.pop(0) if len(statuses) > 1 else statuses[0]
        if status == "finished":
            tag = self.application["docker_registry_image_tag"]
            self.live_revision = (
                NEW_REVISION
                if tag == release.digest_to_tag(NEW_DIGEST)
                else OLD_REVISION
            )
        return {"deployment_uuid": deployment_uuid, "status": status}

    def cancel_deployment(self, deployment_uuid: str) -> None:
        self.cancelled.append(deployment_uuid)
        self.deployment_statuses[deployment_uuid] = ["cancelled"]


class TestProtectedWebDelivery(unittest.TestCase):
    def test_scoped_read_only_allows_the_two_reviewed_omissions(self):
        contract = sample_contract()
        actual = contract | {"uuid": APPLICATION_UUID, "status": "running:healthy"}
        for key in release.HOST_CHECKS:
            del actual[key]
        with self.assertRaisesRegex(release.ReleaseError, "health_check_command"):
            release.verify_application(actual, contract, APPLICATION_UUID)
        contract["operator_verified"] = sorted(release.HOST_CHECKS)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "contract.json"
            path.write_text(json.dumps(contract))
            release.verify_application(actual, release.load_contract(path), APPLICATION_UUID)
            for change in ({"operator_verified": ["fqdn"]}, {"custom_docker_run_options": ""}):
                path.write_text(json.dumps(contract | change))
                with self.assertRaisesRegex(release.ReleaseError, "host verification"):
                    release.load_contract(path)
        for key in release.HOST_CHECKS:
            with self.assertRaisesRegex(release.ReleaseError, key):
                release.verify_application(actual | {key: None}, contract, APPLICATION_UUID)
        del actual["fqdn"]
        with self.assertRaisesRegex(release.ReleaseError, "fqdn"):
            release.verify_application(actual, contract, APPLICATION_UUID)

    @patch("infra.coolify_release.subprocess.run")
    def test_web_release_requires_matching_objects_in_both_revisions(self, run):
        run.return_value.stdout = "a" * 40
        release.verify_web_compatibility(OLD_REVISION, NEW_REVISION)
        self.assertEqual(run.call_count, 2 * len(release.COORDINATED_PATHS))
        for path in release.COORDINATED_PATHS:
            run.side_effect = lambda cmd, **kwargs: MagicMock(
                stdout="b" if cmd[-1] == f"{NEW_REVISION}:{path}" else "a")
            with self.assertRaisesRegex(release.ReleaseError, "Coordinated release"):
                release.verify_web_compatibility(NEW_REVISION, OLD_REVISION)
        run.side_effect = OSError()
        with self.assertRaisesRegex(release.ReleaseError, "Cannot verify"):
            release.verify_web_compatibility(OLD_REVISION, NEW_REVISION)

    @patch("infra.coolify_release.check_public_release")
    @patch("infra.verify_runner.urllib.request.build_opener")
    def test_route_check_only_requests_private_health_then_public_smoke(self, build, smoke):
        response = build.return_value.open.return_value.__enter__.return_value
        response.status = 200
        response.read.return_value = b"OK\n"
        private, public = "http://internal.test/api/v1", "https://netfilmx.grela.dev"
        verify_runner.verify(private, public, OLD_REVISION)
        build.return_value.open.assert_called_once_with("http://internal.test/api/health", timeout=8)
        smoke.assert_called_once_with(public, OLD_REVISION)
        smoke.reset_mock()
        response.read.return_value = b"<html>"
        with self.assertRaises(release.ReleaseError):
            verify_runner.verify(private, public, OLD_REVISION)
        with self.assertRaises(release.ReleaseError):
            verify_runner.verify(private, "http://other.test", OLD_REVISION)
        smoke.assert_not_called()


class TestCoolifyRelease(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.contract_path = Path(self.directory.name) / "contract.json"
        self.contract_path.write_text(json.dumps(sample_contract()))

    def test_contract_loaded_matches_sample(self):
        loaded = release.load_contract(self.contract_path)
        sample = sample_contract()
        mismatches = release._compare_contract(loaded, sample)
        self.assertEqual(mismatches, [])

    def test_read_scope_api_response_accepts_managed_label_contract(self):
        # Current GET /applications/{uuid} has fqdn/settings but does not
        # serialize the write-side domains alias or sensitive custom_labels.
        response = sample_contract() | {
            "uuid": APPLICATION_UUID, "status": "running:healthy",
            "docker_registry_image_tag": release.digest_to_tag(OLD_DIGEST),
        }
        self.assertNotIn("domains", response)
        self.assertNotIn("custom_labels", response)
        release.verify_application(
            response, release.load_contract(self.contract_path), APPLICATION_UUID,
            expected_tag=release.digest_to_tag(OLD_DIGEST),
        )

    def test_legacy_write_or_sensitive_fields_require_contract_migration(self):
        for field in ("domains", "custom_labels"):
            with self.subTest(field=field):
                self.contract_path.write_text(json.dumps(sample_contract() | {field: None}))
                with self.assertRaisesRegex(release.ReleaseError, "Recreate the private contract"):
                    release.load_contract(self.contract_path)

    def test_manually_managed_labels_are_not_supported(self):
        contract = sample_contract()
        contract["settings"]["is_container_label_readonly_enabled"] = False
        self.contract_path.write_text(json.dumps(contract))
        with self.assertRaisesRegex(release.ReleaseError, "requires Coolify-managed"):
            release.load_contract(self.contract_path)

    def test_read_scope_contract_still_rejects_routing_and_label_mode_drift(self):
        contract = release.load_contract(self.contract_path)
        changes = [
            {"fqdn": "https://other.example.test"},
            {"redirect": "www"},
            {"ports_exposes": "80"},
            {"settings": contract["settings"] | {"is_container_label_readonly_enabled": False}},
        ]
        for change in changes:
            with self.subTest(change=change):
                response = contract | {"uuid": APPLICATION_UUID, "status": "running:healthy"} | change
                with self.assertRaisesRegex(release.ReleaseError, "configuration drift"):
                    release.verify_application(response, contract, APPLICATION_UUID)
        response = contract | {"uuid": APPLICATION_UUID, "status": "running:healthy"}
        del response["fqdn"]
        with self.assertRaisesRegex(release.ReleaseError, "configuration drift: fqdn"):
            release.verify_application(response, contract, APPLICATION_UUID)

    def test_digest_and_tag_conversion(self):
        digest = f"sha256:{'a' * 64}"
        tag = f"sha256-{'a' * 64}"
        self.assertEqual(release.digest_to_tag(digest), tag)
        self.assertEqual(release.tag_to_digest(tag), digest)

        with self.assertRaises(release.ReleaseError):
            release.digest_to_tag("invalid:123")
        with self.assertRaises(release.ReleaseError):
            release.tag_to_digest("invalid-123")

    def test_contract_drift_detection(self):
        app = sample_contract() | {"uuid": APPLICATION_UUID, "limits_memory": "256m"}
        with self.assertRaises(release.ReleaseError) as ctx:
            release.verify_application(app, sample_contract(), APPLICATION_UUID)
        self.assertIn("limits_memory", str(ctx.exception))

    @patch.dict(os.environ, {"COOLIFY_TOKEN": "test-token"})
    @patch("infra.coolify_release.verify_image_revision")
    @patch("infra.coolify_release.check_public_baseline")
    @patch("infra.coolify_release.check_public_release")
    def test_happy_path_deployment(
        self,
        mock_release_smoke,
        mock_baseline_smoke,
        mock_verify_img,
    ):
        client = FakeClient(sample_contract(), [["in_progress", "finished"]])
        args = argparse.Namespace(
            coolify_url="https://coolify.internal",
            application_uuid=APPLICATION_UUID,
            public_url="https://netfilmx-movie-catalog.grela.dev",
            digest=NEW_DIGEST,
            expected_revision=NEW_REVISION,
            contract=self.contract_path,
            deployment_timeout=5,
            poll_interval=0.001,
            settle_checks=1,
            settle_attempts=3,
            soak_checks=1,
        )

        with patch("infra.coolify_release.CoolifyClient", return_value=client):
            with patch(
                "infra.coolify_release.read_public_revision",
                side_effect=lambda url: client.live_revision,
            ):
                release.deploy_release(args)

        self.assertEqual(client.updates, [release.digest_to_tag(NEW_DIGEST)])
        self.assertEqual(client.queued, [DEPLOYMENT_UUID])
        self.assertEqual(client.cancelled, [])
        mock_baseline_smoke.assert_called_once()
        mock_release_smoke.assert_called_once()

    @patch.dict(os.environ, {"COOLIFY_TOKEN": "test-token"})
    def test_active_deployment_conflict(self):
        client = FakeClient(sample_contract(), [])
        client.application_deployments = [{"status": "in_progress"}]
        args = argparse.Namespace(
            coolify_url="https://coolify.internal",
            application_uuid=APPLICATION_UUID,
            public_url="https://netfilmx-movie-catalog.grela.dev",
            digest=NEW_DIGEST,
            expected_revision=NEW_REVISION,
            contract=self.contract_path,
            deployment_timeout=5,
            poll_interval=0.001,
            settle_checks=1,
            settle_attempts=3,
            soak_checks=1,
        )

        with patch("infra.coolify_release.CoolifyClient", return_value=client):
            with self.assertRaises(release.ReleaseError) as ctx:
                release.deploy_release(args)
            self.assertIn("already running", str(ctx.exception))

    @patch.dict(os.environ, {"COOLIFY_TOKEN": "test-token"})
    @patch("infra.coolify_release.verify_image_revision")
    @patch("infra.coolify_release.check_public_baseline")
    @patch("infra.coolify_release.check_public_release")
    def test_already_configured_and_active_noop(
        self,
        mock_release_smoke,
        mock_baseline_smoke,
        mock_verify_img,
    ):
        client = FakeClient(sample_contract(), [])
        client.application["docker_registry_image_tag"] = release.digest_to_tag(NEW_DIGEST)
        client.live_revision = NEW_REVISION

        args = argparse.Namespace(
            coolify_url="https://coolify.internal",
            application_uuid=APPLICATION_UUID,
            public_url="https://netfilmx-movie-catalog.grela.dev",
            digest=NEW_DIGEST,
            expected_revision=NEW_REVISION,
            contract=self.contract_path,
            deployment_timeout=5,
            poll_interval=0.001,
            settle_checks=1,
            settle_attempts=3,
            soak_checks=1,
        )

        with patch("infra.coolify_release.CoolifyClient", return_value=client):
            with patch(
                "infra.coolify_release.read_public_revision",
                return_value=NEW_REVISION,
            ):
                release.deploy_release(args)

        self.assertEqual(client.updates, [])
        self.assertEqual(client.queued, [])
        mock_release_smoke.assert_called_once()

    @patch.dict(os.environ, {"COOLIFY_TOKEN": "test-token"})
    @patch("infra.coolify_release.verify_image_revision")
    @patch("infra.coolify_release.check_public_baseline")
    @patch("infra.coolify_release.check_public_release")
    def test_rollback_on_deployment_failure(
        self,
        mock_release_smoke,
        mock_baseline_smoke,
        mock_verify_img,
    ):
        client = FakeClient(
            sample_contract(),
            [
                ["in_progress", "failed"],   # Candidate fails
                ["in_progress", "finished"], # Rollback succeeds
            ],
        )

        args = argparse.Namespace(
            coolify_url="https://coolify.internal",
            application_uuid=APPLICATION_UUID,
            public_url="https://netfilmx-movie-catalog.grela.dev",
            digest=NEW_DIGEST,
            expected_revision=NEW_REVISION,
            contract=self.contract_path,
            deployment_timeout=5,
            poll_interval=0.001,
            settle_checks=1,
            settle_attempts=3,
            soak_checks=1,
        )

        with patch("infra.coolify_release.CoolifyClient", return_value=client):
            with patch(
                "infra.coolify_release.read_public_revision",
                side_effect=lambda url: client.live_revision,
            ):
                with self.assertRaises(release.ReleaseError) as ctx:
                    release.deploy_release(args)
                self.assertIn("rollback", str(ctx.exception))

        self.assertEqual(
            client.updates,
            [release.digest_to_tag(NEW_DIGEST), release.digest_to_tag(OLD_DIGEST)],
        )
        self.assertEqual(client.queued, [DEPLOYMENT_UUID, ROLLBACK_UUID])

    @patch.dict(os.environ, {"COOLIFY_TOKEN": "test-token"})
    @patch("infra.coolify_release.verify_image_revision")
    @patch("infra.coolify_release.check_public_baseline")
    def test_rollback_on_consecutive_probe_failures_during_overlap(
        self,
        mock_baseline_smoke,
        mock_verify_img,
    ):
        client = FakeClient(
            sample_contract(),
            [
                ["in_progress", "in_progress", "in_progress", "in_progress"], # Candidate
                ["in_progress", "finished"],                                   # Rollback
            ],
        )

        probe_responses = [
            OLD_REVISION,  # Baseline
            release.ReleaseError("down"), # Failure 1
            release.ReleaseError("down"), # Failure 2
            release.ReleaseError("down"), # Failure 3 -> triggers cancel & rollback
            OLD_REVISION,  # Rollback revision checks
            OLD_REVISION,
            OLD_REVISION,
            OLD_REVISION,
        ]

        def dynamic_probe(url):
            if probe_responses:
                val = probe_responses.pop(0)
                if isinstance(val, Exception):
                    raise val
                return val
            return OLD_REVISION

        args = argparse.Namespace(
            coolify_url="https://coolify.internal",
            application_uuid=APPLICATION_UUID,
            public_url="https://netfilmx-movie-catalog.grela.dev",
            digest=NEW_DIGEST,
            expected_revision=NEW_REVISION,
            contract=self.contract_path,
            deployment_timeout=5,
            poll_interval=0.001,
            settle_checks=1,
            settle_attempts=3,
            soak_checks=1,
        )

        with patch("infra.coolify_release.CoolifyClient", return_value=client):
            with patch("infra.coolify_release.read_public_revision", side_effect=dynamic_probe):
                with self.assertRaises(release.ReleaseError) as ctx:
                    release.deploy_release(args)
                self.assertIn("three consecutive deployment probes", str(ctx.exception))

        self.assertEqual(client.cancelled, [DEPLOYMENT_UUID])
        self.assertEqual(client.queued, [DEPLOYMENT_UUID, ROLLBACK_UUID])




class TestCoolifyReleaseEdgeCases(unittest.TestCase):
    setUp = TestCoolifyRelease.setUp
    @patch.dict(os.environ, {"COOLIFY_TOKEN": "test-token"})
    @patch("infra.coolify_release.verify_image_revision")
    @patch("infra.coolify_release.check_public_baseline")
    def test_uncertain_deployment_request_stops_mutation(
        self,
        mock_baseline,
        mock_verify_img,
    ):
        class UncertainClient(FakeClient):
            def queue_deployment(self, application_uuid: str) -> str:
                raise release.UncertainDeployment("network dropped during deploy request")

        client = UncertainClient(sample_contract(), [])
        args = argparse.Namespace(
            coolify_url="https://coolify.internal",
            application_uuid=APPLICATION_UUID,
            public_url="https://netfilmx-movie-catalog.grela.dev",
            digest=NEW_DIGEST,
            expected_revision=NEW_REVISION,
            contract=self.contract_path,
            deployment_timeout=5,
            poll_interval=0.001,
            settle_checks=1,
            settle_attempts=3,
            soak_checks=1,
        )

        with patch("infra.coolify_release.CoolifyClient", return_value=client):
            with patch("infra.coolify_release.read_public_revision", return_value=OLD_REVISION):
                with self.assertRaises(release.UncertainDeployment) as ctx:
                    release.deploy_release(args)
                self.assertIn("network dropped", str(ctx.exception))

        self.assertEqual(client.updates, [release.digest_to_tag(NEW_DIGEST)])
        self.assertEqual(client.queued, [])

    def test_cancellation_must_reach_terminal_state(self):
        client = FakeClient(sample_contract(), [])
        client.deployment_statuses[DEPLOYMENT_UUID] = ["in_progress", "cancelled"]

        with patch("infra.coolify_release.time.sleep", return_value=None):
            release.cancel_and_confirm(
                client,
                DEPLOYMENT_UUID,
                timeout=1,
                interval=0.001,
            )

        self.assertEqual(client.cancelled, [DEPLOYMENT_UUID])

    @patch.dict(os.environ, {"COOLIFY_TOKEN": "test-token"})
    @patch("infra.coolify_release.verify_image_revision")
    @patch("infra.coolify_release.check_public_baseline")
    def test_lost_active_status_does_not_queue_rollback(self, baseline, image):
        class LostStatusClient(FakeClient):
            def get_deployment(self, deployment_uuid):
                raise release.ReleaseError("status request failed")

        client = LostStatusClient(sample_contract(), [["in_progress"]])
        args = argparse.Namespace(
            coolify_url="https://coolify.internal", application_uuid=APPLICATION_UUID,
            public_url="https://catalogue.example.test", digest=NEW_DIGEST,
            expected_revision=NEW_REVISION, contract=self.contract_path,
            deployment_timeout=5, poll_interval=0.001, settle_checks=1,
            settle_attempts=3, soak_checks=1,
        )
        with patch("infra.coolify_release.CoolifyClient", return_value=client), patch(
            "infra.coolify_release.read_public_revision", return_value=OLD_REVISION
        ):
            with self.assertRaises(release.UncertainDeployment):
                release.deploy_release(args)
        self.assertEqual(client.queued, [DEPLOYMENT_UUID])
        self.assertEqual(client.updates, [release.digest_to_tag(NEW_DIGEST)])
        self.assertEqual(client.cancelled, [])


    def test_cancellation_reconciles_error_with_terminal_state(self):
        class ErrorOnCancelClient(FakeClient):
            def cancel_deployment(self, deployment_uuid: str) -> None:
                self.cancelled.append(deployment_uuid)
                raise release.ReleaseError("HTTP 502 Bad Gateway")

        client = ErrorOnCancelClient(sample_contract(), [])
        client.deployment_statuses[DEPLOYMENT_UUID] = ["cancelled-by-user"]
        with patch("infra.coolify_release.time.sleep", return_value=None):
            release.cancel_and_confirm(client, DEPLOYMENT_UUID, timeout=1, interval=0.001)
        self.assertEqual(client.cancelled, [DEPLOYMENT_UUID])


class RecordedClient(FakeClient):
    """Record mutation/status order without hiding an unsafe second deployment."""

    def __init__(self, statuses, cancellation_status="cancelled"):
        super().__init__(sample_contract(), statuses)
        self.events = []
        self.cancellation_status = cancellation_status

    def update_tag(self, application_uuid, tag):
        super().update_tag(application_uuid, tag)
        self.events.append(("patch", tag))

    def queue_deployment(self, application_uuid):
        uuid = super().queue_deployment(application_uuid)
        self.events.append(("queue", uuid))
        return uuid

    def get_deployment(self, deployment_uuid):
        result = super().get_deployment(deployment_uuid)
        self.events.append(("status", deployment_uuid, result["status"]))
        return result

    def cancel_deployment(self, deployment_uuid):
        self.cancelled.append(deployment_uuid)
        self.events.append(("cancel", deployment_uuid))
        self.deployment_statuses[deployment_uuid] = [self.cancellation_status]


class TestUnresolvedReleaseRollback(unittest.TestCase):
    setUp = TestCoolifyRelease.setUp

    def execute(self, client, *, probe=None, malformed_health=False, smoke_error=None):
        args = argparse.Namespace(
            coolify_url="https://coolify.example.test", application_uuid=APPLICATION_UUID,
            public_url="https://catalogue.example.test", digest=NEW_DIGEST,
            expected_revision=NEW_REVISION, contract=self.contract_path,
            deployment_timeout=1, poll_interval=0.001, settle_checks=1,
            settle_attempts=3, soak_checks=1,
        )

        def health_transport(request, timeout):
            if client.queued == [DEPLOYMENT_UUID]:
                raise release.http.client.BadStatusLine("synthetic malformed status")
            response = MagicMock()
            response.status = 200
            response.read.return_value = json.dumps({"status": "ready", "revision": client.live_revision}).encode()
            response.__enter__.return_value = response
            return response

        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, {"COOLIFY_TOKEN": "synthetic-token"}))
            stack.enter_context(patch("infra.coolify_release.CoolifyClient", return_value=client))
            stack.enter_context(patch("infra.coolify_release.verify_image_revision"))
            stack.enter_context(patch("infra.coolify_release.check_public_baseline"))
            stack.enter_context(patch("infra.coolify_release.check_public_release", side_effect=smoke_error))
            stack.enter_context(patch("infra.coolify_release.time.sleep"))
            stack.enter_context(patch("infra.coolify_release.time.monotonic", side_effect=count(0, 0.02)))
            if malformed_health:
                stack.enter_context(patch("infra.smokecheck._open", side_effect=health_transport))
            else:
                stack.enter_context(patch("infra.coolify_release.read_public_revision",
                                         side_effect=probe or (lambda url: client.live_revision)))
            release.deploy_release(args)

    def assert_only_candidate_mutations(self, client):
        self.assertEqual(client.updates, [release.digest_to_tag(NEW_DIGEST)])
        self.assertEqual(client.queued, [DEPLOYMENT_UUID])

    def assert_terminal_before_restore(self, client, terminal_status):
        self.assertEqual(client.updates, [release.digest_to_tag(NEW_DIGEST), release.digest_to_tag(OLD_DIGEST)])
        self.assertEqual(client.queued, [DEPLOYMENT_UUID, ROLLBACK_UUID])
        terminal = client.events.index(("status", DEPLOYMENT_UUID, terminal_status))
        restore = client.events.index(("patch", release.digest_to_tag(OLD_DIGEST)))
        second_queue = client.events.index(("queue", ROLLBACK_UUID))
        self.assertLess(terminal, restore)
        self.assertLess(restore, second_queue)

    def test_bad_health_transport_with_active_cancellation_stops_writes(self):
        client = RecordedClient([["in_progress"], ["finished"]], cancellation_status="in_progress")
        with self.assertRaises(release.UncertainDeployment):
            self.execute(client, malformed_health=True)
        self.assert_only_candidate_mutations(client)
        self.assertEqual(client.cancelled, [DEPLOYMENT_UUID])

    def test_unknown_status_at_third_failed_probe_stops_writes(self):
        client = RecordedClient([["in_progress", "in_progress", "future_status"], ["finished"]])
        replies = iter([OLD_REVISION, release.ReleaseError("down"), release.ReleaseError("down"), release.ReleaseError("down")])

        def probe(url):
            value = next(replies, OLD_REVISION)
            if isinstance(value, Exception):
                raise value
            return value

        with self.assertRaises(release.UncertainDeployment):
            self.execute(client, probe=probe)
        self.assert_only_candidate_mutations(client)
        self.assertEqual(client.cancelled, [])

    def test_bad_health_transport_confirmed_cancel_allows_rollback(self):
        client = RecordedClient([["in_progress"], ["finished"]])
        with self.assertRaises(release.ReleaseError) as caught:
            self.execute(client, malformed_health=True)
        self.assertNotIsInstance(caught.exception, release.UncertainDeployment)
        self.assertIn("restored", str(caught.exception))
        self.assertEqual(client.cancelled, [DEPLOYMENT_UUID])
        self.assert_terminal_before_restore(client, "cancelled")

    def test_unexpected_monitor_exception_still_requires_terminal_confirmation(self):
        client = RecordedClient([["in_progress"], ["finished"]], cancellation_status="in_progress")
        replies = iter([OLD_REVISION, release.http.client.BadStatusLine("unexpected probe exception")])

        def probe(url):
            value = next(replies, OLD_REVISION)
            if isinstance(value, Exception):
                raise value
            return value

        with self.assertRaises(release.UncertainDeployment):
            self.execute(client, probe=probe)
        self.assert_only_candidate_mutations(client)
        self.assertEqual(client.cancelled, [DEPLOYMENT_UUID])

    def test_unknown_cancellation_status_stops_writes(self):
        client = RecordedClient([["in_progress"], ["finished"]], cancellation_status="future_status")
        with self.assertRaises(release.UncertainDeployment):
            self.execute(client, malformed_health=True)
        self.assert_only_candidate_mutations(client)
        self.assertEqual(client.cancelled, [DEPLOYMENT_UUID])

    def test_finished_candidate_smoke_failure_retains_terminal_rollback(self):
        client = RecordedClient([["finished"], ["finished"]])
        with self.assertRaises(release.ReleaseError) as caught:
            self.execute(client, smoke_error=release.ReleaseError("smoke failed"))
        self.assertNotIsInstance(caught.exception, release.UncertainDeployment)
        self.assertIn("restored", str(caught.exception))
        self.assert_terminal_before_restore(client, "finished")
        self.assertEqual(client.cancelled, [])

    def test_unexpected_queue_error_does_not_restore_unknown_candidate(self):
        class LostQueueReply(RecordedClient):
            def queue_deployment(self, application_uuid):
                super().queue_deployment(application_uuid)
                raise RuntimeError("unexpected reply failure after acceptance")

        client = LostQueueReply([["in_progress"], ["finished"]])
        with self.assertRaises(release.UncertainDeployment):
            self.execute(client)
        self.assert_only_candidate_mutations(client)
        self.assertEqual(client.cancelled, [])

    def test_uncertain_rollback_state_preserves_uncertain_result(self):
        class LostRollbackStatus(RecordedClient):
            lost_once = False

            def get_deployment(self, deployment_uuid):
                if deployment_uuid == ROLLBACK_UUID and not self.lost_once:
                    self.lost_once = True
                    raise RuntimeError("unexpected rollback status failure")
                return super().get_deployment(deployment_uuid)

        client = LostRollbackStatus([["failed"], ["in_progress"]], cancellation_status="in_progress")
        with self.assertRaises(release.UncertainDeployment):
            self.execute(client)
        self.assert_terminal_before_restore(client, "failed")
        self.assertEqual(client.cancelled, [ROLLBACK_UUID])


class TestCoolifyTransport(unittest.TestCase):
    def setUp(self):
        self.client = release.CoolifyClient("https://coolify.example.test", "synthetic-token")

    def response(self, body: bytes):
        response = MagicMock()
        response.status = 200
        response.read.return_value = body
        response.__enter__.return_value = response
        return response

    @patch("infra.coolify_release.urllib.request.build_opener")
    def test_mutation_server_error_is_not_retried(self, build):
        build.return_value.open.side_effect = urllib.error.HTTPError(
            "https://coolify.example.test/api/v1/deploy", 502, "Bad Gateway", {}, None
        )
        with self.assertRaises(release.UncertainDeployment):
            self.client.queue_deployment(APPLICATION_UUID)
        self.assertEqual(build.return_value.open.call_count, 1)

    @patch("infra.coolify_release.urllib.request.build_opener")
    def test_truncated_mutation_response_is_uncertain(self, build):
        response = self.response(b"")
        response.read.side_effect = release.http.client.IncompleteRead(b"partial")
        build.return_value.open.return_value = response
        with self.assertRaises(release.UncertainDeployment):
            self.client.queue_deployment(APPLICATION_UUID)
        self.assertEqual(build.return_value.open.call_count, 1)

    @patch("infra.coolify_release.urllib.request.build_opener")
    def test_bounded_mutation_response_is_uncertain(self, build):
        build.return_value.open.return_value = self.response(b"x" * 1_048_577)
        with self.assertRaises(release.UncertainDeployment):
            self.client.queue_deployment(APPLICATION_UUID)
        self.assertEqual(build.return_value.open.call_count, 1)

    @patch("infra.coolify_release.time.sleep")
    @patch("infra.coolify_release.urllib.request.build_opener")
    def test_read_can_retry_a_transient_server_failure(self, build, sleep):
        build.return_value.open.side_effect = [
            urllib.error.HTTPError("https://coolify.example.test", 503, "Unavailable", {}, None),
            self.response(json.dumps({"uuid": APPLICATION_UUID}).encode()),
        ]
        self.assertEqual(self.client.get_application(APPLICATION_UUID)["uuid"], APPLICATION_UUID)
        self.assertEqual(build.return_value.open.call_count, 2)

    def test_incomplete_runtime_contract_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "contract.json"
            contract = sample_contract()
            del contract["limits_memory"]
            path.write_text(json.dumps(contract))
            with self.assertRaises(release.ReleaseError):
                release.load_contract(path)

    def test_drift_error_contains_field_names_only(self):
        expected = sample_contract()
        actual = expected | {"uuid": APPLICATION_UUID, "fqdn": "private-topology-value"}
        with self.assertRaises(release.ReleaseError) as caught:
            release.verify_application(actual, expected, APPLICATION_UUID)
        self.assertIn("fqdn", str(caught.exception))
        self.assertNotIn("private-topology-value", str(caught.exception))

    def test_missing_nullable_api_field_is_contract_drift(self):
        expected = sample_contract()
        actual = expected | {"uuid": APPLICATION_UUID, "status": "running:healthy"}
        del actual["ports_mappings"]
        with self.assertRaisesRegex(release.ReleaseError, "ports_mappings"):
            release.verify_application(actual, expected, APPLICATION_UUID)


if __name__ == "__main__":
    unittest.main()
