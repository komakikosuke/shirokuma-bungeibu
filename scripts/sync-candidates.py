#!/usr/bin/env python3
"""Collect first-comment candidates, checking comments only on the last seven days.

Keep the monthly article index and existing approval/candidate records. Only
comment API eligibility has a rolling seven-day publication window. All note
requests are serial, at least three seconds apart. A 403/429 checkpoints the
run immediately and prevents further requests for thirty minutes.
"""
import argparse
import datetime as dt
import json
import pathlib
import re
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
CACHE_FILE = ROOT / "data/candidate-discovery-cache.json"
OUT_FILE = ROOT / "data/candidates.json"
TZ = dt.timezone(dt.timedelta(hours=9))
UTC = dt.timezone.utc
TAG = "シロクマ文芸部"
MAX_PAGES = 20
URL = "https://note.com"
HANDLE = re.compile(r"^[a-zA-Z0-9_-]{2,100}$")
KEY = re.compile(r"^[a-zA-Z0-9]+$")
COMMENT_LOOKBACK = dt.timedelta(days=7)
COMMENT_RECHECK_SECONDS = 6 * 3600
REQUEST_GAP_SECONDS = 3
COOLDOWN_SECONDS = 30 * 60
MAX_REQUESTS = 80
RUN_BUDGET_SECONDS = 240


def utcnow():
    return dt.datetime.now(UTC)


def iso(value):
    return value.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def to_time(value):
    try:
        parsed = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=TZ)
        return parsed.timestamp()
    except (TypeError, ValueError, OverflowError):
        return float("-inf")


def week_start(value):
    local = value.astimezone(TZ)
    start = (local - dt.timedelta(days=(local.weekday() - 3) % 7)).replace(
        hour=20, minute=0, second=0, microsecond=0)
    return start if local >= start else start - dt.timedelta(days=7)


def week_key(value):
    stamp = to_time(value)
    return week_start(dt.datetime.fromtimestamp(stamp, TZ)).date().isoformat() if stamp != float("-inf") else None


def scheduled_slot(now):
    local = now.astimezone(TZ)
    slot = local.replace(hour=(local.hour // 6) * 6, minute=30, second=0, microsecond=0)
    return slot if local >= slot else slot - dt.timedelta(hours=6)


def read_json(path, default):
    try:
        result = json.loads(path.read_text(encoding="utf-8"))
        return result if isinstance(result, dict) else default
    except (OSError, ValueError):
        return default


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    temporary.replace(path)


def is_handle(value):
    return isinstance(value, str) and bool(HANDLE.fullmatch(value))


def is_key(value):
    return isinstance(value, str) and bool(KEY.fullmatch(value))


def canonical_note_url(handle, key):
    return f"https://note.com/{handle}/n/{key}"


def comment_eligible(note, now):
    published = to_time(note.get("publishedAt"))
    return (now - COMMENT_LOOKBACK).timestamp() <= published <= now.timestamp()


def comment_due(note, previous, now):
    if not comment_eligible(note, now):
        return False
    if previous.get("firstCommenter") and previous.get("firstCommentAt"):
        return False
    if to_time(previous.get("retryAfter")) > now.timestamp():
        return False
    checked = to_time(previous.get("checkedAt"))
    return now.timestamp() - checked >= COMMENT_RECHECK_SECONDS


def comment_priority(note, comments):
    """Finish unchecked work before revisiting articles that failed or were empty."""
    previous = comments.get(note["key"], {})
    attempted = max(to_time(previous.get("checkedAt")),
                    to_time(previous.get("lastAttemptAt")))
    return attempted, -to_time(note.get("publishedAt")), note["key"]


class BudgetReached(Exception):
    pass


class AccessPaused(Exception):
    def __init__(self, status, path, resume_after):
        self.status, self.path, self.resume_after = status, path, resume_after
        super().__init__(f"HTTP {status}; resume after {iso(resume_after)}")


class NoteClient:
    def __init__(self, clock=utcnow, monotonic=time.monotonic, sleep=time.sleep,
                 opener=urllib.request.urlopen, max_requests=MAX_REQUESTS,
                 budget_seconds=RUN_BUDGET_SECONDS):
        self.clock, self.monotonic, self.sleep, self.opener = clock, monotonic, sleep, opener
        self.max_requests, self.deadline = max_requests, monotonic() + budget_seconds
        self.next_request, self.requests, self.pause = monotonic(), 0, None

    def get(self, path):
        if self.pause:
            raise self.pause
        if self.requests >= self.max_requests or self.monotonic() >= self.deadline:
            raise BudgetReached()
        wait = max(0, self.next_request - self.monotonic())
        if self.monotonic() + wait >= self.deadline:
            raise BudgetReached()
        if wait:
            self.sleep(wait)
        self.next_request = self.monotonic() + REQUEST_GAP_SECONDS
        self.requests += 1
        request = urllib.request.Request(URL + path, headers={
            "User-Agent": "Mozilla/5.0 (compatible; ShirokumaFirstComment/2.0)",
            "Accept": "application/json", "Referer": URL + "/"})
        try:
            with self.opener(request, timeout=25) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            print(f"note request {self.requests}: HTTP {error.code} {path}", flush=True)
            if error.code in (403, 429):
                self.pause = AccessPaused(error.code, path, self.clock() + dt.timedelta(seconds=COOLDOWN_SECONDS))
                raise self.pause from error
            raise


def should_run(control, previous_output, now, scheduled):
    resume = to_time(control.get("resumeAfter"))
    if control.get("state") == "paused":
        return now.timestamp() >= resume
    if control.get("pending"):
        return True
    if not scheduled:
        return True
    previous = control.get("lastScheduledSlot")
    if not previous and to_time(previous_output.get("generatedAt")) != float("-inf"):
        previous = iso(scheduled_slot(dt.datetime.fromtimestamp(to_time(previous_output["generatedAt"]), UTC)))
    return previous != iso(scheduled_slot(now))


def candidate_output(notes, comments, previous, scan_start, now):
    by_author = {}
    for note in notes.values():
        by_author.setdefault(note["handle"], []).append(note)
    for works in by_author.values():
        works.sort(key=lambda work: to_time(work["publishedAt"]), reverse=True)
    discovered = []
    for note in notes.values():
        comment = comments.get(note["key"], {})
        person, when = comment.get("firstCommenter"), comment.get("firstCommentAt")
        if not is_handle(person) or person == note["handle"] or to_time(when) < scan_start.timestamp():
            continue
        month = dt.datetime.fromtimestamp(to_time(when), TZ).strftime("%Y-%m")
        work = next((work for work in by_author.get(person, [])
                     if dt.datetime.fromtimestamp(to_time(work["publishedAt"]), TZ).strftime("%Y-%m") == month
                     and to_time(work["publishedAt"]) <= to_time(when)), None)
        if work:
            discovered.append({"month": month, "weekStart": week_key(when), "handle": person,
                               "title": work["title"], "url": work["url"],
                               "firstCommentAt": when, "commentedNoteUrl": note["url"]})
    candidates = {}
    for work in previous.get("works", []):
        if isinstance(work, dict) and is_handle(work.get("handle")):
            period = work.get("weekStart") or week_key(work.get("firstCommentAt"))
            if period:
                candidates.setdefault(period + "|" + work["handle"], dict(work, weekStart=period))
    for work in sorted(discovered, key=lambda work: to_time(work["firstCommentAt"])):
        candidates.setdefault(work["weekStart"] + "|" + work["handle"], work)
    return {"version": 1, "generatedAt": iso(now),
            "works": sorted(candidates.values(), key=lambda work: work.get("firstCommentAt", ""), reverse=True)}


def scan(scheduled=False, clock=utcnow, client=None):
    now = clock()
    local = now.astimezone(TZ)
    month_start = local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    scan_start = min(month_start, week_start(now), now - COMMENT_LOOKBACK)
    old = read_json(CACHE_FILE, {})
    cache = old.get("months", {}) if isinstance(old.get("months"), dict) else {}
    control = dict(old.get("collectionControl") or {})
    previous_output = read_json(OUT_FILE, {"works": []})
    if not should_run(control, previous_output, now, scheduled):
        print(json.dumps({"state": "waiting", "resumeAfter": control.get("resumeAfter"),
                          "noteRequests": 0}, ensure_ascii=False), flush=True)
        return "waiting"
    continuing = control.get("pending") is True and control.get("phase") == "comments"
    # A comment endpoint can remain forbidden for days. Continue its checkpoint
    # without allowing that backlog to freeze discovery of new publications.
    harvested = to_time(control.get("harvestedAt"))
    refresh_articles = (continuing and harvested != float("-inf")
                        and harvested < scheduled_slot(now).timestamp())
    interrupted_index = control.get("pending") is True and control.get("phase") == "articles"
    stop_at_known = control.get("articleIndexComplete") and not interrupted_index
    notes, comments = {}, {}
    for month in sorted({local.strftime("%Y-%m"), scan_start.astimezone(TZ).strftime("%Y-%m")}):
        stored = cache.get(month, {})
        notes.update(stored.get("notes", {}))
        comments.update(stored.get("comments", {}))
    known = set(notes)
    client = client or NoteClient(clock=clock)
    control.update(version=2, state="running", pending=True, startedAt=iso(now),
                   commentWindowStart=iso(now - COMMENT_LOOKBACK),
                   lastScheduledSlot=iso(scheduled_slot(now)), noteRequests=0)
    control.pop("resumeAfter", None)
    checked, failed = 0, []

    def persist(rebuild=False):
        for note in notes.values():
            month = dt.datetime.fromtimestamp(to_time(note["publishedAt"]), TZ).strftime("%Y-%m")
            stored = cache.setdefault(month, {"notes": {}, "comments": {}})
            stored.setdefault("notes", {})[note["key"]] = note
            if note["key"] in comments:
                stored.setdefault("comments", {})[note["key"]] = comments[note["key"]]
        control.update(updatedAt=iso(clock()), noteRequests=client.requests, commentsChecked=checked)
        write_json(CACHE_FILE, {"version": 1, "months": cache, "collectionControl": control})
        if rebuild:
            write_json(OUT_FILE, candidate_output(notes, comments, previous_output, scan_start, clock()))

    try:
        persist()
        if not continuing or refresh_articles:
            control["phase"] = "articles"
            boundary = False
            for page in range(1, MAX_PAGES + 1):
                payload = client.get(f"/api/v3/hashtags/{urllib.parse.quote(TAG, safe='')}/notes?order=new&page={page}")
                data = payload.get("data") or {}
                rows = data.get("notes") or []
                if not isinstance(rows, list):
                    raise RuntimeError("Unexpected hashtag response")
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    published = str(row.get("publish_at") or "")
                    stamp = to_time(published)
                    if stamp < scan_start.timestamp():
                        boundary = True
                        break
                    key = row.get("key")
                    person = (row.get("user") or {}).get("urlname")
                    if stamp > now.timestamp() or not is_key(key) or not is_handle(person):
                        continue
                    if key in known and stop_at_known:
                        boundary = True
                        break
                    notes[key] = {"key": key, "title": str(row.get("name") or "")[:300],
                                  "handle": person, "publishedAt": published,
                                  "url": canonical_note_url(person, key)}
                control["pages"] = page
                persist()
                if boundary or not rows or data.get("is_last_page") or data.get("next_page") is None:
                    boundary = True
                    break
            if not boundary:
                raise RuntimeError("Reached hashtag API 20-page limit; preserving previous data")
            control.update(phase="comments", articleIndexComplete=True, harvestedAt=iso(clock()))
            persist()
        eligible = [note for note in notes.values() if comment_eligible(note, now)]
        control["eligibleArticles"] = len(eligible)
        for note in sorted(eligible, key=lambda work: comment_priority(work, comments)):
            key = note["key"]
            previous = comments.get(key, {})
            if not comment_due(note, previous, now):
                continue
            try:
                payload = client.get(f"/api/v3/notes/{key}/note_comments?order=oldest&per_page=1")
                rows = payload.get("data") or []
                if not isinstance(rows, list):
                    raise RuntimeError("Unexpected comment list")
                first = rows[0] if rows else {}
                person = (first.get("user") or {}).get("urlname")
                comments[key] = {"firstCommenter": person if is_handle(person) else None,
                                 "firstCommentAt": str(first["created_at"]) if first.get("created_at") else None,
                                 "checkedAt": iso(clock()), "commentCount": payload.get("total_count", len(rows))}
                checked += 1
            except AccessPaused as error:
                # Keep the global thirty-minute cooldown. Record this article's
                # attempt too, so resumption can reach other unchecked articles
                # before returning to a persistently forbidden endpoint.
                comments[key] = dict(previous, lastError=str(error)[:200],
                                     lastErrorStatus=error.status,
                                     lastAttemptAt=iso(clock()),
                                     retryAfter=iso(error.resume_after))
                raise
            except BudgetReached:
                raise
            except Exception as error:
                failed.append(f"{key}: {error}")
                comments[key] = dict(previous, lastError=str(error)[:200], lastAttemptAt=iso(clock()),
                                     retryAfter=iso(clock() + dt.timedelta(seconds=COMMENT_RECHECK_SECONDS)))
            persist()
        control.update(state="success" if not failed else "partial", pending=False,
                       phase="complete", finishedAt=iso(clock()), failureCount=len(failed))
    except AccessPaused as error:
        control.update(state="paused", pending=True, resumeAfter=iso(error.resume_after),
                       lastErrorStatus=error.status, lastErrorPath=error.path)
    except BudgetReached:
        control.update(state="pending", pending=True)
    except Exception as error:
        control.update(state="error", pending=False, error=str(error)[:300])
        persist(rebuild=True)
        raise
    control["latestIndexedPublication"] = max((note["publishedAt"] for note in notes.values()), default=None)
    control["outstandingCommentErrors"] = sum(
        bool(comments.get(note["key"], {}).get("lastError"))
        for note in notes.values() if comment_eligible(note, clock()))
    if control["state"] == "success":
        if control["outstandingCommentErrors"]:
            control["state"] = "partial"
        else:
            control["lastSuccessAt"] = iso(clock())
    persist(rebuild=True)
    print(json.dumps({key: control.get(key) for key in
                      ("state", "phase", "noteRequests", "eligibleArticles", "commentsChecked",
                       "harvestedAt", "latestIndexedPublication", "outstandingCommentErrors", "resumeAfter")},
                     ensure_ascii=False), flush=True)
    for error in failed[:5]:
        print(error, flush=True)
    return control["state"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scheduled", action="store_true", help="Only collect on the regular slot or a due continuation")
    scan(scheduled=parser.parse_args().scheduled)

