import importlib.util
import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
SPEC = importlib.util.spec_from_file_location("mac_sync", ROOT / "scripts/membership_sync_macos.py")
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)


class Response:
    def __init__(self, body):
        self.body = json.dumps(body).encode()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self, limit):
        return self.body[:limit]


class FakeSafari:
    def __init__(self, result):
        self.result = result
        self.opened = self.closed = False
        self.calls = 0

    def open(self):
        self.opened = True

    def close(self):
        self.closed = True

    def evaluate(self, source):
        self.calls += 1
        if self.calls == 1:
            return json.dumps({"origin": "https://note.com", "path": M.NOTE_MEMBERS_PATH, "ready": "complete"})
        if self.calls == 2:
            return "started"
        return json.dumps(self.result)


class AdapterTests(unittest.TestCase):
    def test_safari_controller_tracks_the_created_window_by_id_not_url(self):
        scripts = []
        original = M._run_osascript
        try:
            def fake(source, timeout=45):
                scripts.append(source)
                if "make new document" in source:
                    return "314"
                if "do JavaScript" in source:
                    return "ok"
                return ""
            M._run_osascript = fake
            browser = M.SafariController()
            browser.open()
            self.assertEqual(browser.window_id, 314)
            self.assertEqual(browser.evaluate("1+1"), "ok")
            browser.close()
        finally:
            M._run_osascript = original
        self.assertIn("id of candidate) is 314", scripts[1])
        self.assertIn("current tab of targetWindow", scripts[1])
        self.assertNotIn("shirokuma_sync", "\n".join(scripts))

    def test_room_client_uses_bearer_and_translates_exact_readback_contract(self):
        requests = []

        def opener(request, timeout):
            requests.append((request, timeout))
            if request.method == "GET":
                return Response({"roster": {"snapshotId": "id", "capturedAt": 123, "importedAt": 456, "totalCount": 69}})
            return Response({"ok": True, "alreadyImported": False})

        client = M.RoomRosterClient("x" * 40, opener=opener)
        self.assertEqual(client.readback(), {"ownerNoteId": M.OWNER, "snapshotId": "id", "capturedAt": 123, "memberCount": 69})
        snapshot = {"version": 1, "members": []}
        client.publish(snapshot)
        self.assertEqual(requests[0][0].get_header("Authorization"), "Bearer " + "x" * 40)
        self.assertEqual(requests[0][0].get_header("User-agent"), M.HTTP_USER_AGENT)
        self.assertEqual(requests[1][0].get_header("Content-type"), "application/json")
        self.assertEqual(json.loads(requests[1][0].data), snapshot)

    def test_empty_server_roster_is_a_valid_zero_count_baseline(self):
        client = M.RoomRosterClient("x" * 40, opener=lambda *_args, **_kwargs: Response({"roster": None}))
        self.assertEqual(client.readback(), {"ownerNoteId": M.OWNER, "snapshotId": None, "capturedAt": 0, "memberCount": 0})

    def test_http_auth_and_access_limits_become_stable_retry_codes(self):
        for status, code in [(401, "SYNC_TOKEN_REJECTED"), (403, "SERVER_ACCESS_LIMIT"), (429, "SERVER_ACCESS_LIMIT"), (409, "SERVER_CONFLICT")]:
            with self.subTest(status=status):
                def opener(request, timeout, status=status):
                    raise urllib.error.HTTPError(request.full_url, status, "no", {}, io.BytesIO())
                with self.assertRaises(M.SyncError) as raised:
                    M.RoomRosterClient("x" * 40, opener=opener).readback()
                self.assertEqual(raised.exception.code, code)
                self.assertGreaterEqual(raised.exception.retry_after_seconds, 1800)

    def test_safari_returns_only_the_normalized_snapshot_and_closes_its_document(self):
        snapshot = {"version": 1, "ownerNoteId": M.OWNER, "snapshotId": "id", "capturedAt": 1,
                    "complete": True, "reportedTotal": 0, "pageCount": 1, "members": []}
        safari = FakeSafari({"done": True, "ok": True, "value": snapshot})
        with tempfile.TemporaryDirectory() as directory:
            collector = Path(directory) / "collector.js"
            collector.write_text("window.ShirokumaNoteMembers={collect(){}}", encoding="utf-8")
            self.assertEqual(M.SafariRosterCollector(collector, browser=safari, sleep=lambda _: None)(67), snapshot)
        self.assertTrue(safari.opened)
        self.assertTrue(safari.closed)

    def test_note_limit_preserves_retry_after_and_never_returns_partial_data(self):
        safari = FakeSafari({"done": True, "ok": False, "code": "NOTE_ACCESS_LIMIT", "retryAfterSeconds": 3600})
        with tempfile.TemporaryDirectory() as directory:
            collector = Path(directory) / "collector.js"
            collector.write_text("window.ShirokumaNoteMembers={collect(){}}", encoding="utf-8")
            with self.assertRaises(M.SyncError) as raised:
                M.SafariRosterCollector(collector, browser=safari, sleep=lambda _: None)(67)
        self.assertEqual(raised.exception.code, "NOTE_ACCESS_LIMIT")
        self.assertEqual(raised.exception.retry_after_seconds, 3600)
        self.assertTrue(safari.closed)


if __name__ == "__main__":
    unittest.main()
