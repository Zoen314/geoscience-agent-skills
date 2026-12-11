import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "guardian_state.py"


def load_guardian_module():
    if not SCRIPT.exists():
        raise AssertionError(f"missing implementation: {SCRIPT}")
    spec = importlib.util.spec_from_file_location("guardian_state", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class GuardianStateTests(unittest.TestCase):
    def setUp(self):
        self.module = load_guardian_module()
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.state_root = Path(self.tempdir.name)
        self.state_file = self.module.create_monitor(
            state_root=self.state_root,
            monitor_id="example-12345",
            cluster="example",
            job_id="12345",
            interval_hours=2,
            email_to="alerts@example.test",
            workdir="/scratch/example/run",
            submit_command="sbatch --parsable run.slurm",
        )

    def observe(self, **overrides):
        observation = {
            "kind": "slurm",
            "job_id": self.module.load_state(self.state_file)["current_job_id"],
            "slurm_state": "RUNNING",
            "exit_code": "0:0",
            "progress_fingerprint": "log:100:2026-08-02T12:00:00Z",
            "detail": "healthy",
        }
        observation.update(overrides)
        return self.module.record_observation(self.state_file, observation)

    def test_initializes_monitor_without_credentials(self):
        state = self.module.load_state(self.state_file)

        self.assertEqual(state["schema_version"], 1)
        self.assertEqual(state["cluster"], "example")
        self.assertEqual(state["current_job_id"], "12345")
        self.assertEqual(state["interval_hours"], 2)
        self.assertEqual(state["general_failure_count"], 0)
        self.assertEqual(state["configuration_failure_count"], 0)
        self.assertEqual(state["configuration_failure_limit"], 5)
        self.assertEqual(state["job_lineage"], ["12345"])
        self.assertEqual(state["automation_kind"], "heartbeat")
        self.assertEqual(state["automation_destination"], "thread")
        self.assertIsNone(state["automation_paused_at"])
        serialized = json.dumps(state).lower()
        self.assertNotIn("password", serialized)
        self.assertNotIn("token", serialized)
        self.assertNotIn("totp", serialized)

    def test_rejects_duplicate_active_monitor_for_same_cluster_job(self):
        matches = self.module.find_active_monitors(
            self.state_root,
            cluster="example",
            job_id="12345",
        )
        self.assertEqual(matches, [self.state_file])

        with self.assertRaisesRegex(FileExistsError, "active monitor already exists"):
            self.module.create_monitor(
                state_root=self.state_root,
                monitor_id="different-monitor-id",
                cluster="example",
                job_id="12345",
                interval_hours=1,
                email_to="alerts@example.test",
                workdir="/scratch/example/run",
                submit_command="sbatch --parsable run.slurm",
            )

    def test_connection_failure_defers_without_counting_or_resubmitting(self):
        decision = self.observe(
            kind="connection_unavailable",
            slurm_state=None,
            exit_code=None,
            progress_fingerprint=None,
            detail="vpn unavailable",
        )
        state = self.module.load_state(self.state_file)

        self.assertEqual(decision["action"], "defer")
        self.assertFalse(decision["allow_resubmit"])
        self.assertEqual(state["general_failure_count"], 0)
        self.assertEqual(state["status"], "active")

    def test_unchanged_running_progress_for_one_cycle_requests_stall_investigation(self):
        first = self.observe()
        second = self.observe(detail="still no output")

        self.assertEqual(first["action"], "continue")
        self.assertEqual(second["action"], "investigate_stall")
        self.assertFalse(second["allow_resubmit"])
        self.assertEqual(
            self.module.load_state(self.state_file)["general_failure_count"], 0
        )

    def test_changed_running_progress_remains_healthy(self):
        self.observe(progress_fingerprint="log:100:t1")
        decision = self.observe(progress_fingerprint="log:200:t2")

        self.assertEqual(decision["action"], "continue")

    def test_completed_zero_exit_pauses_as_success(self):
        decision = self.observe(
            slurm_state="COMPLETED",
            exit_code="0:0",
            progress_fingerprint="final:complete",
        )
        state = self.module.load_state(self.state_file)

        self.assertEqual(decision["action"], "pause_complete")
        self.assertTrue(decision["pause_automation"])
        self.assertFalse(decision["notify_email"])
        self.assertEqual(state["status"], "completed")

    def test_cancelled_by_user_state_with_slurm_suffix_pauses_without_retry(self):
        decision = self.observe(
            slurm_state="CANCELLED by 1000",
            exit_code="0:15",
            failure_class="user_cancelled",
            progress_fingerprint=None,
        )
        state = self.module.load_state(self.state_file)

        self.assertEqual(decision["action"], "pause_cancelled")
        self.assertFalse(decision["allow_resubmit"])
        self.assertFalse(decision["notify_email"])
        self.assertEqual(state["status"], "cancelled")

    def test_fifth_general_failure_escalates_and_duplicate_observation_is_idempotent(self):
        for attempt in range(1, 6):
            decision = self.observe(
                slurm_state="FAILED",
                exit_code="1:0",
                failure_class="recoverable",
                progress_fingerprint=None,
                detail=f"recoverable failure {attempt}",
            )
            if attempt < 5:
                self.assertEqual(decision["action"], "retry")
                duplicate = self.observe(
                    slurm_state="FAILED",
                    exit_code="1:0",
                    failure_class="recoverable",
                    progress_fingerprint=None,
                    detail="same job observed again",
                )
                self.assertEqual(duplicate["action"], "awaiting_resubmission")
                self.module.record_resubmission(
                    self.state_file,
                    new_job_id=str(12345 + attempt),
                    changes={"node": f"retry-node-{attempt}"},
                )

        state = self.module.load_state(self.state_file)
        self.assertEqual(decision["action"], "pause_escalate")
        self.assertTrue(decision["pause_automation"])
        self.assertTrue(decision["notify_email"])
        self.assertEqual(state["general_failure_count"], 5)
        self.assertEqual(state["status"], "needs_human")

    def test_fifth_configuration_failure_escalates(self):
        for attempt in range(1, 6):
            decision = self.observe(
                slurm_state="FAILED",
                exit_code="2:0",
                failure_class="configuration",
                progress_fingerprint=None,
                detail=f"configuration failure {attempt}",
            )
            if attempt < 5:
                self.assertEqual(decision["action"], "retry")
                self.module.record_resubmission(
                    self.state_file,
                    new_job_id=str(12345 + attempt),
                    changes={"path_fix": f"evidenced correction {attempt}"},
                )

        state = self.module.load_state(self.state_file)

        self.assertEqual(decision["action"], "pause_escalate")
        self.assertEqual(decision["reason"], "configuration_failure_limit")
        self.assertTrue(decision["notify_email"])
        self.assertEqual(state["configuration_failure_count"], 5)
        self.assertEqual(state["configuration_failure_streak"], 5)
        self.assertEqual(state["general_failure_count"], 5)
        self.assertTrue(state["notification_pending"])

        self.module.mark_notification_sent(self.state_file)
        notified_state = self.module.load_state(self.state_file)
        self.assertFalse(notified_state["notification_pending"])
        self.assertIsNotNone(notified_state["notification_sent_at"])
        self.assertEqual(notified_state["history"][-1]["event"], "notification_sent")

    def test_persisted_legacy_configuration_limit_remains_effective(self):
        state = self.module.load_state(self.state_file)
        state["configuration_failure_limit"] = 2
        self.module._write_state(self.state_file, state)

        first = self.observe(
            slurm_state="FAILED",
            exit_code="2:0",
            failure_class="configuration",
            progress_fingerprint=None,
        )
        self.assertEqual(first["action"], "retry")
        self.module.record_resubmission(
            self.state_file,
            new_job_id="12346",
            changes={"path_fix": "legacy monitor correction"},
        )
        second = self.observe(
            slurm_state="FAILED",
            exit_code="2:0",
            failure_class="configuration",
            progress_fingerprint=None,
        )

        self.assertEqual(second["action"], "pause_escalate")
        self.assertEqual(second["reason"], "configuration_failure_limit")
        self.assertEqual(
            self.module.load_state(self.state_file)["configuration_failure_limit"], 2
        )

    def test_configuration_limit_requires_consecutive_configuration_failures(self):
        first = self.observe(
            slurm_state="FAILED",
            exit_code="2:0",
            failure_class="configuration",
            progress_fingerprint=None,
        )
        self.assertEqual(first["action"], "retry")
        self.module.record_resubmission(
            self.state_file,
            new_job_id="12346",
            changes={"path_fix": "corrected input path"},
        )

        middle = self.observe(
            slurm_state="NODE_FAIL",
            exit_code="0:1",
            failure_class="recoverable",
            progress_fingerprint=None,
        )
        self.assertEqual(middle["action"], "retry")
        self.module.record_resubmission(
            self.state_file,
            new_job_id="12347",
            changes={"excluded_node": "node-01"},
        )

        third = self.observe(
            slurm_state="FAILED",
            exit_code="2:0",
            failure_class="configuration",
            progress_fingerprint=None,
        )
        state = self.module.load_state(self.state_file)

        self.assertEqual(third["action"], "retry")
        self.assertEqual(state["configuration_failure_count"], 2)
        self.assertEqual(state["configuration_failure_streak"], 1)
        self.assertEqual(state["status"], "active")

    def test_resubmission_tracks_lineage_and_change_audit(self):
        self.observe(
            slurm_state="NODE_FAIL",
            exit_code="0:1",
            failure_class="recoverable",
            progress_fingerprint=None,
        )
        self.module.record_resubmission(
            self.state_file,
            new_job_id="12346",
            changes={"excluded_node": "node-01", "seed": 41723},
        )
        state = self.module.load_state(self.state_file)

        self.assertEqual(state["current_job_id"], "12346")
        self.assertEqual(state["job_lineage"], ["12345", "12346"])
        self.assertEqual(state["history"][-1]["event"], "resubmitted")
        self.assertEqual(state["history"][-1]["changes"]["seed"], 41723)

    def test_resubmission_rejects_scientific_parameter_changes(self):
        self.observe(
            slurm_state="FAILED",
            exit_code="1:0",
            failure_class="recoverable",
            progress_fingerprint=None,
        )

        with self.assertRaisesRegex(ValueError, "forbidden scientific parameter"):
            self.module.record_resubmission(
                self.state_file,
                new_job_id="12346",
                changes={"timestep": 0.25, "seed": 41723},
            )

        state = self.module.load_state(self.state_file)
        self.assertEqual(state["current_job_id"], "12345")
        self.assertEqual(state["job_lineage"], ["12345"])

    def test_resubmission_rejects_sensitive_audit_fields(self):
        self.observe(
            slurm_state="FAILED",
            exit_code="1:0",
            failure_class="recoverable",
            progress_fingerprint=None,
        )

        with self.assertRaisesRegex(ValueError, "sensitive field"):
            self.module.record_resubmission(
                self.state_file,
                new_job_id="12346",
                changes={"access_token": "must-not-be-stored"},
            )

    def test_observation_detail_redacts_assignment_style_secrets(self):
        self.observe(
            slurm_state="FAILED",
            exit_code="1:0",
            failure_class="recoverable",
            progress_fingerprint="TOKEN=fingerprintsecret",
            detail="request failed TOKEN=supersecret password: alsosecret",
        )
        state = self.module.load_state(self.state_file)
        serialized = json.dumps(state["history"][-1]).lower()

        self.assertNotIn("supersecret", serialized)
        self.assertNotIn("alsosecret", serialized)
        self.assertNotIn("fingerprintsecret", json.dumps(state).lower())
        self.assertIn("<redacted>", serialized)

    def test_automation_binding_is_recorded_for_later_pause(self):
        self.module.set_automation(
            self.state_file,
            automation_id="guardian-example-12345",
            automation_name="Monitor job 12345",
            automation_kind="heartbeat",
            automation_destination="thread",
        )
        state = self.module.load_state(self.state_file)

        self.assertEqual(state["automation_id"], "guardian-example-12345")
        self.assertEqual(state["automation_name"], "Monitor job 12345")
        self.assertEqual(state["automation_kind"], "heartbeat")
        self.assertEqual(state["automation_destination"], "thread")

    def test_cron_binding_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "heartbeat"):
            self.module.set_automation(
                self.state_file,
                automation_id="guardian-example-12345",
                automation_name="Monitor job 12345",
                automation_kind="cron",
                automation_destination="thread",
            )

    def test_terminal_monitor_keeps_requesting_pause_until_pause_is_verified(self):
        self.module.set_automation(
            self.state_file,
            automation_id="guardian-example-12345",
            automation_name="Monitor job 12345",
            automation_kind="heartbeat",
            automation_destination="thread",
        )
        first = self.observe(slurm_state="COMPLETED", exit_code="0:0")
        second = self.observe(slurm_state="COMPLETED", exit_code="0:0")

        self.assertEqual(first["action"], "pause_complete")
        self.assertTrue(first["pause_automation"])
        self.assertEqual(second["action"], "already_terminal")
        self.assertTrue(second["pause_automation"])

        self.module.mark_automation_paused(self.state_file)
        state = self.module.load_state(self.state_file)
        third = self.observe(slurm_state="COMPLETED", exit_code="0:0")

        self.assertIsNotNone(state["automation_paused_at"])
        self.assertEqual(state["history"][-1]["event"], "automation_pause_verified")
        self.assertEqual(third["action"], "terminal_pause_verified")
        self.assertFalse(third["pause_automation"])

    def test_cannot_mark_automation_paused_before_monitor_is_terminal(self):
        self.module.set_automation(
            self.state_file,
            automation_id="guardian-example-12345",
            automation_name="Monitor job 12345",
            automation_kind="heartbeat",
            automation_destination="thread",
        )

        with self.assertRaisesRegex(ValueError, "terminal"):
            self.module.mark_automation_paused(self.state_file)

    def test_explicit_escalation_ends_retry_wait_and_requires_email(self):
        self.observe(
            slurm_state="FAILED",
            exit_code="1:0",
            failure_class="recoverable",
            progress_fingerprint=None,
        )

        decision = self.module.escalate_to_human(
            self.state_file,
            reason="recovery would require changing timestep",
        )
        state = self.module.load_state(self.state_file)

        self.assertEqual(decision["action"], "pause_escalate")
        self.assertTrue(decision["notify_email"])
        self.assertEqual(decision["reason"], "unsafe_or_unavailable_recovery")
        self.assertEqual(state["status"], "needs_human")
        self.assertFalse(state["awaiting_resubmission"])
        self.assertTrue(state["notification_pending"])

    def test_pause_verification_requires_pending_notification_to_be_delivered(self):
        self.module.set_automation(
            self.state_file, automation_id="heartbeat-12345", automation_name="Example"
        )
        self.module.escalate_to_human(self.state_file, reason="missing output")
        with self.assertRaisesRegex(ValueError, "notification is pending"):
            self.module.mark_automation_paused(self.state_file)
        self.module.mark_notification_sent(self.state_file)
        state = self.module.mark_automation_paused(self.state_file)
        self.assertIsNotNone(state["automation_paused_at"])


if __name__ == "__main__":
    unittest.main()
