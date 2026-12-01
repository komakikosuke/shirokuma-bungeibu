import copy
import fcntl
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path

SPEC = importlib.util.spec_from_file_location("sync_state", Path(__file__).resolve().parents[1] / "scripts/membership_sync_state.py")
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)
NOW = 1796086800000  # 2026-12-01 10:00 JST


def snapshot(identity="snapshot-1", captured=NOW):
    return {"version": 1, "ownerNoteId": M.OWNER, "complete": True,
            "snapshotId": identity, "capturedAt": captured, "reportedTotal": 1,
            "pageCount": 1, "members": [{"noteId": "creator", "displayName": "Creator",
                                        "isKicked": False, "subscriptions": []}]}


class FakeServices:
    def __init__(self):
        self.stored = {"ownerNoteId": M.OWNER, "snapshotId": "old", "capturedAt": NOW - 86400000, "memberCount": 67}
        self.collect_count = 0
        self.publish_count = 0
        self.read_count = 0
        self.source = snapshot()
        self.after_publish = None

    def collect(self, previous_count):
        self.collect_count += 1
        self.previous_count = previous_count
        return copy.deepcopy(self.source)

    def publish(self, source):
        self.publish_count += 1
        self.stored = {"ownerNoteId": source["ownerNoteId"], "snapshotId": source["snapshotId"],
                       "capturedAt": source["capturedAt"], "memberCount": len(source["members"])}
        if self.after_publish:
            self.after_publish()

    def readback(self):
        self.read_count += 1
        return copy.deepcopy(self.stored)


class SyncTests(unittest.TestCase):
    def test_forced_installer_can_retry_local_safari_setup_without_waiting(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "state.json"
            state_path.write_text(json.dumps({
                "version": 1, "retryAt": NOW + 1800_000,
                "lastVerifiedDay": None, "pending": None,
                "lastError": "SAFARI_DOCUMENT_LOST",
            }), encoding="utf-8")
            services = FakeServices()
            result = M.SyncJob(directory).run(
                collect=services.collect, publish=services.publish,
                readback=services.readback, now_ms=NOW, force=True,
            )
            self.assertEqual(result["status"], "verified")

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name) / "private-state"
        self.job = M.SyncJob(self.directory)
        self.services = FakeServices()

    def run_job(self, **kwargs):
        return self.job.run(collect=self.services.collect, publish=self.services.publish,
                            readback=self.services.readback, now_ms=kwargs.pop("now_ms", NOW), **kwargs)

    def state(self):
        return json.loads((self.directory / "state.json").read_text())

    def test_success_requires_readback_and_runs_once_per_jst_day(self):
        self.assertEqual(self.run_job()["status"], "verified")
        self.assertEqual(self.services.previous_count, 67)
        self.assertEqual(self.services.read_count, 2)
        self.assertEqual(self.run_job()["status"], "not_due")
        self.assertEqual(self.services.publish_count, 1)
        self.assertEqual(self.state()["lastVerifiedDay"], "2026-12-01")

    def test_ambiguous_success_reuses_saved_snapshot_and_does_not_resend(self):
        def lose_response():
            raise TimeoutError("private response including secret")
        self.services.after_publish = lose_response
        self.assertEqual(self.run_job()["status"], "deferred")
        self.assertIsNotNone(self.state()["pending"])
        self.assertNotIn("secret", (self.directory / "state.json").read_text())
        self.services.after_publish = None
        self.assertEqual(self.run_job(now_ms=NOW + 1800000)["status"], "verified")
        self.assertEqual(self.services.collect_count, 1)
        self.assertEqual(self.services.publish_count, 1)

    def test_no_early_retry_even_when_forced(self):
        def rate_limit(previous_count):
            raise M.SyncError("NOTE_ACCESS_LIMIT", 3600)
        self.services.collect = rate_limit
        first = self.run_job()
        self.assertEqual(first["retryAt"], NOW + 3600000)
        self.assertEqual(self.run_job(now_ms=NOW + 3599000, force=True)["status"], "deferred")
        self.assertEqual(self.services.read_count, 1)
        self.assertEqual(self.services.publish_count, 0)

    def test_delivery_failure_resends_same_id_without_recollecting(self):
        def fail(source):
            raise OSError("offline")
        publish = self.services.publish
        self.services.publish = fail
        self.assertEqual(self.run_job()["status"], "deferred")
        identity = self.state()["pending"]["snapshotId"]
        self.services.publish = publish
        self.assertEqual(self.run_job(now_ms=NOW + 1800000)["snapshotId"], identity)
        self.assertEqual(self.services.collect_count, 1)

    def test_count_mismatch_after_save_never_marks_success(self):
        self.services.after_publish = lambda: self.services.stored.update(memberCount=99)
        self.assertEqual(self.run_job()["code"], "SAVE_NOT_VERIFIED")
        self.assertIsNone(self.state()["lastVerifiedDay"])
        self.assertIsNotNone(self.state()["pending"])
        self.assertEqual(self.run_job(now_ms=NOW + 1800000)["code"], "SNAPSHOT_ID_CONFLICT")
        self.assertEqual(self.services.publish_count, 1)

    def test_newer_server_snapshot_is_not_overwritten(self):
        self.services.stored.update(capturedAt=NOW + 1000)
        self.assertEqual(self.run_job()["code"], "NEWER_SERVER_SNAPSHOT")
        self.assertEqual(self.services.publish_count, 0)
        self.assertIsNone(self.state()["pending"])

    def test_partial_or_wrong_owner_or_unexpected_empty_rosters_never_send(self):
        for mutation, expected in [({"complete": False}, "INVALID_SNAPSHOT"),
                                   ({"ownerNoteId": "someone_else"}, "INVALID_SNAPSHOT"),
                                   ({"reportedTotal": 99}, "INVALID_SNAPSHOT"),
                                   ({"members": [], "reportedTotal": 0}, "UNEXPECTED_EMPTY_ROSTER")]:
            with self.subTest(mutation=mutation):
                self.services.source = {**snapshot(), **mutation}
                self.assertEqual(self.run_job(force=True)["code"], expected)
                self.assertEqual(self.services.publish_count, 0)
                (self.directory / "state.json").unlink()

    def test_extra_private_fields_and_duplicate_member_ids_are_rejected(self):
        self.services.source["members"][0]["contactEmail"] = "private"
        self.assertEqual(self.run_job()["code"], "UNEXPECTED_MEMBER_FIELDS")
        (self.directory / "state.json").unlink()
        source = snapshot()
        source["members"].append({**source["members"][0], "noteId": "CREATOR"})
        source["reportedTotal"] = 2
        self.services.source = source
        self.assertEqual(self.run_job()["code"], "INVALID_MEMBER")
        self.assertEqual(self.services.publish_count, 0)

    def test_old_pending_snapshot_verified_today_does_not_skip_todays_collection(self):
        self.services.source = snapshot(captured=NOW - 86400000)
        self.services.stored.update(capturedAt=NOW - 172800000)
        self.assertEqual(self.run_job()["status"], "verified")
        self.services.source = snapshot("snapshot-2", NOW)
        self.assertEqual(self.run_job()["status"], "verified")
        self.assertEqual(self.services.collect_count, 2)

    def test_asleep_at_daily_time_is_caught_up_after_wake(self):
        self.assertEqual(self.run_job(now_ms=NOW - 5 * 3600000)["status"], "not_due")
        self.assertEqual(self.run_job()["status"], "verified")

    def test_invalid_readback_prevents_collection_and_delivery(self):
        self.services.stored["ownerNoteId"] = "someone_else"
        self.assertEqual(self.run_job()["code"], "INVALID_READBACK")
        self.assertEqual(self.services.collect_count, 0)

    def test_second_process_cannot_start_while_locked(self):
        self.directory.mkdir()
        with (self.directory / "run.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(self.run_job()["status"], "already_running")
        self.assertEqual(self.services.collect_count, 0)

    def test_roster_and_directory_are_private(self):
        self.run_job()
        self.assertEqual(os.stat(self.directory).st_mode & 0o777, 0o700)
        self.assertEqual(os.stat(self.directory / "state.json").st_mode & 0o777, 0o600)

    def test_corrupt_local_journal_is_preserved(self):
        self.directory.mkdir()
        path = self.directory / "state.json"
        path.write_text("broken pending delivery")
        with self.assertRaisesRegex(M.SyncError, "INVALID_LOCAL_STATE"):
            self.run_job()
        self.assertEqual(path.read_text(), "broken pending delivery")
        self.assertEqual(self.services.publish_count, 0)


if __name__ == "__main__":
    unittest.main()
