"""Exercise the real weekly/first-comment adapter with fake HTTP, not a fake client."""
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from twenty_char import NoteClient, parse_time, run_extraction
from build_twenty_credits import build_documents


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.elapsed = 0
        self.calls = []

    def sleep(self, seconds):
        self.elapsed += seconds

    def client(self, responses, **options):
        responses = iter(responses)

        def opener(request, timeout):
            self.calls.append((self.elapsed, request.full_url, timeout))
            payload = next(responses)
            if isinstance(payload, int):
                raise HTTPError(request.full_url, payload, "blocked", {}, None)
            return io.StringIO(json.dumps(payload))

        return NoteClient(opener=opener, sleep=self.sleep,
                          monotonic=lambda: self.elapsed, **options)

    def extract(self, client, directory):
        return run_extraction(client, tag="20字小説", output=Path(directory) / "results.json",
                              log_path=Path(directory) / "events.jsonl", delay=0, limit=300,
                              since=parse_time("2026-12-01T19:00:00+09:00"),
                              until=parse_time("2026-12-02T00:00:00+09:00"))

    def test_real_adapter_discovers_then_fetches_more_than_eighty_articles(self):
        rows = []
        articles = []
        for index in range(120):
            row = {"key": f"n{index:012d}", "name": "作品", "user": {
                "urlname": "test_author", "nickname": "作者"},
                "publish_at": "2026-12-01T20:00:00+09:00"}
            rows.append(row)
            articles.append({"data": {**row, "body": "<p>" + "あ" * 20 + "</p>",
                "status": "published", "type": "TextNote",
                "hashtag_notes": [{"hashtag": {"name": "#20字小説"}}]}})
        client = self.client([{"data": {"notes": rows, "is_last_page": True}}, *articles])
        with tempfile.TemporaryDirectory() as directory:
            result = self.extract(client, directory)
        self.assertEqual(result["summary"]["success"], 120)
        self.assertEqual(result["latestRun"]["stopReason"], "last_page")
        self.assertFalse(result["latestRun"]["truncated"])
        self.assertEqual(len(self.calls), 121)
        self.assertIn("/api/v3/hashtags/", self.calls[0][1])
        self.assertTrue(all("/api/v3/notes/" in call[1] for call in self.calls[1:]))
        self.assertTrue(all(b[0] - a[0] >= 3 for a, b in zip(self.calls, self.calls[1:])))
        self.assertTrue(all(call[2] == 25 for call in self.calls))
        self.assertGreater(self.elapsed, 240)

    def test_access_block_or_budget_exhaustion_cannot_publish_a_partial_last_page(self):
        rows = [{"key": f"n{index}", "name": "作品", "user": {"urlname": "test_author"},
                 "publish_at": "2026-12-01T20:00:00+09:00"} for index in range(2)]
        page = {"data": {"notes": rows, "is_last_page": True}}
        for options, responses in [({}, [page, 403]), ({}, [page, 429]),
                                   ({"max_requests": 1}, [page]),
                                   ({"budget_seconds": 2}, [page])]:
            with self.subTest(options=options, responses=responses), tempfile.TemporaryDirectory() as directory:
                self.elapsed, self.calls = 0, []
                result = self.extract(self.client(responses, **options), directory)
                self.assertTrue(result["latestRun"]["truncated"])
                self.assertEqual(result["latestRun"]["stopReason"], "discovery_error")
                self.assertLessEqual(len(self.calls), 2)
                with self.assertRaisesRegex(ValueError, "収集が完了していない"):
                    build_documents(result, set(), "2026-12-01")

    def test_missing_article_nickname_fetches_a_paced_identity_matched_profile(self):
        user = {"id": 123, "key": "stable-key", "urlname": "test_author", "nickname": None}
        row = {"key": "n123", "name": "作品", "user": user,
               "publish_at": "2026-12-01T20:00:00+09:00"}
        article = {"data": {**row, "body": "<p>" + "あ" * 20 + "</p>",
                   "status": "published", "type": "TextNote",
                   "hashtag_notes": [{"hashtag": {"name": "#２０字小説"}}]}}
        profile = {"data": {**user, "nickname": "プロフィールの作者名"}}
        client = self.client([{"data": {"notes": [row], "is_last_page": True}}, article, profile])
        with tempfile.TemporaryDirectory() as directory:
            result = self.extract(client, directory)
        self.assertEqual(result["summary"]["success"], 1)
        self.assertEqual(result["works"][0]["authorName"], "プロフィールの作者名")
        self.assertEqual(self.calls[-1][1], "https://note.com/api/v2/creators/test_author")
        self.assertEqual([call[0] for call in self.calls], [0, 3, 6])


if __name__ == "__main__":
    unittest.main()
