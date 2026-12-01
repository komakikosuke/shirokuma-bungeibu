import contextlib
import datetime as dt
import importlib.util
import io
import json
import pathlib
import tempfile
import unittest
import urllib.error

SOURCE = pathlib.Path(__file__).resolve().parents[1] / 'scripts/sync-candidates.py'
spec = importlib.util.spec_from_file_location('candidate_collection', SOURCE)
collector = importlib.util.module_from_spec(spec)
spec.loader.exec_module(collector)


class Clock:
    def __init__(self, value='2026-11-29T13:00:00+09:00'):
        self.now = dt.datetime.fromisoformat(value)
        self.elapsed = 0

    def clock(self):
        return self.now + dt.timedelta(seconds=self.elapsed)

    def sleep(self, seconds):
        self.elapsed += seconds


class Response(io.StringIO):
    def __init__(self, data):
        super().__init__(json.dumps(data))


class FakeHTTP:
    def __init__(self, clock, responses):
        self.clock, self.responses, self.calls = clock, iter(responses), []

    def __call__(self, request, timeout):
        self.calls.append((self.clock.elapsed, request.full_url))
        value = next(self.responses)
        if isinstance(value, int):
            raise urllib.error.HTTPError(request.full_url, value, 'blocked', {}, None)
        return Response(value)


def note(key, published, handle='writer'):
    return dict(key=key, publishedAt=published, handle=handle, title=key,
                url=f'https://note.com/{handle}/n/{key}')


class CollectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.old_paths = collector.CACHE_FILE, collector.OUT_FILE
        collector.CACHE_FILE = pathlib.Path(self.temp.name) / 'cache.json'
        collector.OUT_FILE = pathlib.Path(self.temp.name) / 'candidates.json'
        self.addCleanup(self.restore_paths)

    def restore_paths(self):
        collector.CACHE_FILE, collector.OUT_FILE = self.old_paths

    def seed(self, notes, comments=None, control=None, output=None):
        months = {}
        for work in notes:
            month = dt.datetime.fromtimestamp(collector.to_time(work['publishedAt']), collector.TZ).strftime('%Y-%m')
            record = months.setdefault(month, dict(notes={}, comments={}))
            record['notes'][work['key']] = work
            if work['key'] in (comments or {}):
                record['comments'][work['key']] = comments[work['key']]
        collector.write_json(collector.CACHE_FILE, dict(version=1, months=months,
                             collectionControl=control or dict(phase='comments', pending=True)))
        collector.write_json(collector.OUT_FILE, output or dict(version=1, works=[]))

    def run_scan(self, clock, responses, scheduled=False, **kwargs):
        http = FakeHTTP(clock, responses)
        client = collector.NoteClient(clock=clock.clock, monotonic=lambda: clock.elapsed,
                                      sleep=clock.sleep, opener=http, **kwargs)
        with contextlib.redirect_stdout(io.StringIO()):
            state = collector.scan(clock=clock.clock, client=client, scheduled=scheduled)
        return state, http, collector.read_json(collector.CACHE_FILE, {})

    def test_seven_day_boundary_future_and_invalid_dates(self):
        clock = Clock()
        for stamp, expected in [('2026-11-22T13:00:00+09:00', True),
                                ('2026-11-22T12:59:59+09:00', False),
                                ('2026-11-29T13:00:01+09:00', False), ('invalid', False)]:
            with self.subTest(stamp=stamp):
                self.assertEqual(collector.comment_eligible(note('n1', stamp), clock.clock()), expected)

    def test_only_recent_comments_requested_and_older_index_retained(self):
        clock = Clock()
        works = [note('nold', '2026-11-01T00:00:00+09:00'),
                 note('nedge', '2026-11-22T13:00:00+09:00'),
                 note('nnew', '2026-11-29T12:00:00+09:00')]
        self.seed(works)
        state, http, saved = self.run_scan(clock, [dict(data=[], total_count=0)] * 2)
        self.assertEqual(state, 'success')
        self.assertEqual(len(http.calls), 2)
        self.assertTrue(all('/nold/' not in url for _, url in http.calls))
        self.assertIn('nold', saved['months']['2026-11']['notes'])
        self.assertGreaterEqual(http.calls[1][0] - http.calls[0][0], 3)

    def test_pause_saves_progress_and_resume_does_not_repeat_success(self):
        for status in [403, 429]:
            with self.subTest(status=status):
                clock = Clock()
                works = [note('nnew', '2026-11-29T12:00:00+09:00'),
                         note('nnext', '2026-11-28T12:00:00+09:00'),
                         note('nlast', '2026-11-27T12:00:00+09:00')]
                self.seed(works)
                state, http, saved = self.run_scan(clock, [dict(data=[], total_count=0), status])
                self.assertEqual(state, 'paused')
                self.assertEqual(len(http.calls), 2)
                self.assertIn('nnew', saved['months']['2026-11']['comments'])
                self.assertNotIn('checkedAt', saved['months']['2026-11']['comments']['nnext'])
                due = collector.to_time(saved['collectionControl']['resumeAfter'])
                self.assertEqual(due - clock.clock().timestamp(), 1800)
                state, http, _ = self.run_scan(clock, [])
                self.assertEqual((state, len(http.calls)), ('waiting', 0))
                clock.sleep(1799)
                state, http, _ = self.run_scan(clock, [])
                self.assertEqual((state, len(http.calls)), ('waiting', 0))
                clock.sleep(1)
                state, http, _ = self.run_scan(clock, [dict(data=[], total_count=0)] * 2)
                self.assertEqual((state, len(http.calls)), ('success', 2))
                self.assertTrue(all('/nnew/' not in url for _, url in http.calls))

    def test_repeated_restriction_starts_another_full_cooldown(self):
        clock = Clock()
        self.seed([note('n1', '2026-11-29T12:00:00+09:00')])
        _, _, saved = self.run_scan(clock, [429])
        first_due = collector.to_time(saved['collectionControl']['resumeAfter'])
        clock.sleep(1800)
        state, http, saved = self.run_scan(clock, [429])
        self.assertEqual(state, 'paused')
        self.assertEqual(len(http.calls), 1)
        self.assertEqual(collector.to_time(saved['collectionControl']['resumeAfter']) - first_due, 1800)

    def test_forbidden_article_does_not_starve_other_comments_after_cooldown(self):
        clock = Clock()
        self.seed([note('nblocked', '2026-11-29T12:00:00+09:00'),
                   note('nnext', '2026-11-28T12:00:00+09:00')])
        state, http, saved = self.run_scan(clock, [403])
        self.assertEqual(state, 'paused')
        failure = saved['months']['2026-11']['comments']['nblocked']
        self.assertEqual(failure['lastErrorStatus'], 403)
        self.assertNotIn('firstCommenter', failure)
        clock.sleep(1800)
        state, http, saved = self.run_scan(clock, [dict(data=[], total_count=0), 403])
        self.assertEqual(state, 'paused')
        self.assertIn('/nnext/', http.calls[0][1])
        self.assertIn('/nblocked/', http.calls[1][1])
        self.assertIn('checkedAt', saved['months']['2026-11']['comments']['nnext'])

    def test_long_pause_does_not_recheck_recent_empty_articles_before_unchecked(self):
        clock = Clock()
        self.seed([note('nnew', '2026-11-29T12:00:00+09:00'),
                   note('nolder', '2026-11-28T12:00:00+09:00')])
        state, _, _ = self.run_scan(clock, [dict(data=[], total_count=0)], max_requests=1)
        self.assertEqual(state, 'pending')
        clock.sleep(7 * 3600)
        state, http, _ = self.run_scan(clock, [dict(data=[], total_count=0)], max_requests=1)
        self.assertEqual(state, 'pending')
        self.assertIn('/nolder/', http.calls[0][1])

    def test_paused_backlog_refreshes_new_articles_in_later_scheduled_slot(self):
        clock = Clock('2026-12-02T06:30:00+09:00')
        self.seed([note('nblocked', '2026-11-28T12:00:00+09:00')],
                  comments=dict(nblocked=dict(lastAttemptAt='2026-12-01T20:00:00Z')),
                  control=dict(state='paused', phase='comments', pending=True,
                               articleIndexComplete=True, harvestedAt='2026-11-29T05:33:03Z',
                               resumeAfter='2026-12-01T20:30:00Z'))
        row = dict(key='nnewsource', publish_at='2026-12-02T05:00:00+09:00',
                   user=dict(urlname='new_writer'), name='new work')
        state, http, saved = self.run_scan(clock, [
            dict(data=dict(notes=[row], next_page=None)), dict(data=[], total_count=0), 403])
        self.assertEqual(state, 'paused')
        self.assertIn('/hashtags/', http.calls[0][1])
        self.assertIn('/nnewsource/', http.calls[1][1])
        self.assertIn('nnewsource', saved['months']['2026-12']['notes'])
        self.assertGreater(collector.to_time(saved['collectionControl']['harvestedAt']),
                           collector.to_time('2026-11-29T05:33:03Z'))

    def test_cooldown_blocks_even_stale_article_refresh(self):
        clock = Clock('2026-12-02T06:00:00+09:00')
        self.seed([], control=dict(state='paused', phase='comments', pending=True,
                                   harvestedAt='2026-11-29T05:33:03Z',
                                   resumeAfter='2026-12-02T00:00:00Z'))
        before = collector.CACHE_FILE.read_bytes()
        state, http, _ = self.run_scan(clock, [])
        self.assertEqual((state, len(http.calls)), ('waiting', 0))
        self.assertEqual(before, collector.CACHE_FILE.read_bytes())

    def test_budget_checkpoint_continues_in_later_batch(self):
        clock = Clock()
        self.seed([note('n1', '2026-11-29T12:00:00+09:00'), note('n2', '2026-11-28T12:00:00+09:00')])
        state, http, saved = self.run_scan(clock, [dict(data=[], total_count=0)], max_requests=1)
        self.assertEqual(state, 'pending')
        self.assertEqual(len(http.calls), 1)
        state, http, _ = self.run_scan(clock, [dict(data=[], total_count=0)])
        self.assertEqual(state, 'success')
        self.assertIn('/n2/', http.calls[0][1])

    def test_scheduled_idle_tick_has_zero_requests_and_no_writes(self):
        clock = Clock()
        self.seed([], control=dict(state='success', pending=False,
                                  lastScheduledSlot=collector.iso(collector.scheduled_slot(clock.clock()))))
        before = collector.CACHE_FILE.read_bytes(), collector.OUT_FILE.read_bytes()
        state, http, _ = self.run_scan(clock, [], scheduled=True)
        self.assertEqual((state, len(http.calls)), ('waiting', 0))
        self.assertEqual(before, (collector.CACHE_FILE.read_bytes(), collector.OUT_FILE.read_bytes()))

    def test_cross_month_keeps_old_publication_for_candidate_selection(self):
        clock = Clock('2026-12-02T12:00:00+09:00')
        old_work = note('nolderwork', '2026-11-10T12:00:00+09:00', 'commenter')
        recent = note('nsource', '2026-11-30T12:00:00+09:00', 'someoneelse')
        self.seed([old_work, recent])
        state, http, saved = self.run_scan(clock, [dict(data=[dict(user=dict(urlname='commenter'),
                                                                  created_at='2026-11-30T13:00:00+09:00')], total_count=1)])
        self.assertEqual(state, 'success')
        self.assertEqual(len(http.calls), 1)
        works = collector.read_json(collector.OUT_FILE, {})['works']
        self.assertEqual(works[0]['url'], old_work['url'])
        self.assertIn('nolderwork', saved['months']['2026-11']['notes'])

    def test_previous_candidates_and_extra_fields_are_preserved(self):
        clock = Clock()
        previous = dict(month='2026-11', handle='approved_person', title='approved',
                        url='https://note.com/approved_person/n/nold', firstCommentAt='2026-11-01T12:00:00+09:00',
                        status='approved', custom='keep')
        self.seed([], output=dict(version=1, works=[previous]))
        state, _, _ = self.run_scan(clock, [])
        work = collector.read_json(collector.OUT_FILE, {})['works'][0]
        self.assertEqual(state, 'success')
        self.assertTrue(all(work[key] == value for key, value in previous.items()))

    def test_interrupted_article_index_does_not_skip_unsaved_pages(self):
        clock = Clock()
        self.seed([], control=dict(state='success', phase='complete', pending=False, articleIndexComplete=True))
        row = lambda key, at: dict(key=key, publish_at=at, user=dict(urlname='writer'), name=key)
        first_page = dict(data=dict(notes=[row('n1', '2026-11-29T12:00:00+09:00')], next_page=2))
        state, http, _ = self.run_scan(clock, [first_page, 403])
        self.assertEqual(state, 'paused')
        clock.sleep(1800)
        second_page = dict(data=dict(notes=[row('n2', '2026-11-28T12:00:00+09:00')], next_page=None))
        state, http, saved = self.run_scan(clock, [first_page, second_page,
                                                  dict(data=[], total_count=0), dict(data=[], total_count=0)])
        self.assertEqual(state, 'success')
        self.assertEqual(len(http.calls), 4)
        self.assertIn('n2', saved['months']['2026-11']['comments'])

    def test_404_is_deferred_without_discarding_previous_comment(self):
        clock = Clock()
        self.seed([note('n1', '2026-11-29T12:00:00+09:00')],
                  comments=dict(n1=dict(commentCount=0, checkedAt='2026-11-28T00:00:00Z')))
        state, http, saved = self.run_scan(clock, [404])
        self.assertEqual(state, 'partial')
        self.assertEqual(saved['months']['2026-11']['comments']['n1']['commentCount'], 0)
        state, http, _ = self.run_scan(clock, [dict(data=dict(notes=[], next_page=None))])
        self.assertEqual((state, len(http.calls)), ('partial', 1))
        self.assertEqual(saved['months']['2026-11']['comments']['n1']['commentCount'], 0)
        self.assertNotIn('note_comments', http.calls[0][1])


if __name__ == '__main__':
    unittest.main()
