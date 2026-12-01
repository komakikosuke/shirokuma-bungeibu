#!/usr/bin/env python3
"""Daily note membership roster sync for the owner's macOS Safari session.

The note session stays inside Safari.  This process receives only the normalized
roster, reads the server token from Keychain, and uses the private room API.
Logs contain stable status codes and counts, never member rows or credentials.
"""

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from membership_sync_state import OWNER, SyncError, SyncJob


SITE_ORIGIN = "https://shirokuma-writing-room.komakikosuke.chatgpt.site"
KEYCHAIN_SERVICE = "jp.komakikosuke.shirokuma-membership-sync"
KEYCHAIN_ACCOUNT = "ROOM_MEMBERSHIP_SYNC_TOKEN"
NOTE_MEMBERS_URL = "https://note.com/membership/settings/members?shirokuma_sync=1"
NOTE_MEMBERS_PATH = "/membership/settings/members"
RESULT_KEY = "__shirokumaMembershipRosterSync"
# The public Sites edge rejects Python's default urllib user agent before the
# request reaches the Room worker.  Match the owner's Safari client so the
# authenticated admin request is dispatched to the existing route.
HTTP_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.6.2 Safari/605.1.15"
)


def _apple_string(value):
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("\r", "\\r").replace("\n", "\\n") + '"'


def _run_osascript(source, timeout=45):
    try:
        result = subprocess.run(
            ["/usr/bin/osascript", "-e", source], capture_output=True,
            text=True, timeout=timeout, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise SyncError("SAFARI_AUTOMATION_FAILED") from None
    if result.returncode:
        lowered = (result.stderr or "").lower()
        if "javascript" in lowered and ("apple event" in lowered or "apple events" in lowered):
            raise SyncError("SAFARI_JAVASCRIPT_PERMISSION_REQUIRED")
        if "not authorized" in lowered or "not permitted" in lowered or "-1743" in lowered:
            raise SyncError("SAFARI_AUTOMATION_PERMISSION_REQUIRED")
        raise SyncError("SAFARI_AUTOMATION_FAILED")
    return result.stdout.rstrip("\n")


class SafariController:
    """A dedicated marked Safari document used only for this collection run."""

    marker = "shirokuma_sync=1"

    def open(self):
        source = f'''tell application "Safari"
  if not running then launch
  set targetDocument to missing value
  repeat with candidate in documents
    try
      if (URL of candidate contains {_apple_string(self.marker)}) then set targetDocument to candidate
    end try
  end repeat
  if targetDocument is missing value then
    set targetDocument to make new document with properties {{URL:{_apple_string(NOTE_MEMBERS_URL)}}}
  else
    set URL of targetDocument to {_apple_string(NOTE_MEMBERS_URL)}
  end if
  return "opened"
end tell'''
        _run_osascript(source)

    def evaluate(self, javascript):
        source = f'''tell application "Safari"
  set targetDocument to missing value
  repeat with candidate in documents
    try
      if (URL of candidate contains {_apple_string(self.marker)}) then set targetDocument to candidate
    end try
  end repeat
  if targetDocument is missing value then return "__MISSING__"
  return do JavaScript {_apple_string(javascript)} in targetDocument
end tell'''
        return _run_osascript(source)

    def close(self):
        source = f'''tell application "Safari"
  repeat with candidate in documents
    try
      if (URL of candidate contains {_apple_string(self.marker)}) then close candidate
    end try
  end repeat
end tell'''
        try:
            _run_osascript(source)
        except SyncError:
            pass


class SafariRosterCollector:
    def __init__(self, collector_path, browser=None, sleep=time.sleep, timeout_seconds=240):
        self.collector_path = Path(collector_path)
        self.browser = browser or SafariController()
        self.sleep = sleep
        self.timeout_seconds = timeout_seconds

    def __call__(self, previous_count):
        try:
            collector = self.collector_path.read_text(encoding="utf-8")
        except OSError:
            raise SyncError("COLLECTOR_NOT_FOUND") from None
        self.browser.open()
        try:
            deadline = time.monotonic() + self.timeout_seconds
            ready_script = (
                "JSON.stringify({origin:location.origin,path:location.pathname,"
                "ready:document.readyState})"
            )
            while True:
                raw = self.browser.evaluate(ready_script)
                if raw == "__MISSING__":
                    raise SyncError("SAFARI_DOCUMENT_LOST")
                try:
                    status = json.loads(raw)
                except (TypeError, ValueError):
                    status = None
                if isinstance(status, dict) and status.get("origin") == "https://note.com" and status.get("path") == NOTE_MEMBERS_PATH and status.get("ready") in ("interactive", "complete"):
                    break
                if time.monotonic() >= deadline:
                    raise SyncError("NOTE_LOGIN_OR_PAGE_REQUIRED")
                self.sleep(1)

            start = collector + f'''
;window.{RESULT_KEY}={{done:false}};
window.ShirokumaNoteMembers.collect({{previousCount:{int(previous_count)}}}).then(
  value=>window.{RESULT_KEY}={{done:true,ok:true,value}},
  error=>window.{RESULT_KEY}={{done:true,ok:false,code:String(error&&error.code||"NOTE_COLLECTION_FAILED"),retryAfterSeconds:Number(error&&error.retryAfterSeconds||1800)}}
);
"started";'''
            if self.browser.evaluate(start) != "started":
                raise SyncError("COLLECTOR_START_FAILED")
            poll = f"JSON.stringify(window.{RESULT_KEY}||null)"
            while True:
                raw = self.browser.evaluate(poll)
                try:
                    result = json.loads(raw)
                except (TypeError, ValueError):
                    result = None
                if isinstance(result, dict) and result.get("done"):
                    if result.get("ok") is True and isinstance(result.get("value"), dict):
                        return result["value"]
                    code = result.get("code") if isinstance(result.get("code"), str) else "NOTE_COLLECTION_FAILED"
                    retry = result.get("retryAfterSeconds")
                    raise SyncError(code, retry if type(retry) is int else 1800)
                if time.monotonic() >= deadline:
                    raise SyncError("NOTE_COLLECTION_TIMEOUT")
                self.sleep(1)
        finally:
            self.browser.close()


def read_keychain_token(service=KEYCHAIN_SERVICE, account=KEYCHAIN_ACCOUNT):
    try:
        result = subprocess.run(
            ["/usr/bin/security", "find-generic-password", "-s", service, "-a", account, "-w"],
            capture_output=True, text=True, timeout=15, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise SyncError("KEYCHAIN_UNAVAILABLE") from None
    token = result.stdout.strip() if result.returncode == 0 else ""
    if len(token) < 32 or len(token) > 249:
        raise SyncError("SYNC_TOKEN_NOT_CONFIGURED")
    return token


class RoomRosterClient:
    def __init__(self, token, origin=SITE_ORIGIN, opener=urllib.request.urlopen):
        self.token = token
        self.endpoint = origin.rstrip("/") + "/api/admin/members"
        self.opener = opener

    def _request(self, method, payload=None):
        body = None if payload is None else json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        request = urllib.request.Request(self.endpoint, data=body, method=method, headers={
            "Accept": "application/json",
            "Authorization": "Bearer " + self.token,
            "User-Agent": HTTP_USER_AGENT,
            **({"Content-Type": "application/json"} if body is not None else {}),
        })
        try:
            with self.opener(request, timeout=45) as response:
                raw = response.read(1_000_001)
                if len(raw) > 1_000_000:
                    raise SyncError("SERVER_RESPONSE_TOO_LARGE")
                return json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as error:
            if error.code == 401:
                raise SyncError("SYNC_TOKEN_REJECTED") from None
            if error.code in (403, 429):
                raise SyncError("SERVER_ACCESS_LIMIT", 1800) from None
            if error.code == 409:
                raise SyncError("SERVER_CONFLICT", 1800) from None
            raise SyncError("SERVER_HTTP_ERROR", 1800) from None
        except SyncError:
            raise
        except (OSError, ValueError, UnicodeError):
            raise SyncError("SERVER_CONNECTION_FAILED", 1800) from None

    def readback(self):
        response = self._request("GET")
        roster = response.get("roster") if isinstance(response, dict) else None
        if roster is None:
            return {"ownerNoteId": OWNER, "snapshotId": None, "capturedAt": 0, "memberCount": 0}
        if not isinstance(roster, dict):
            raise SyncError("INVALID_SERVER_READBACK")
        return {
            "ownerNoteId": OWNER,
            "snapshotId": roster.get("snapshotId"),
            "capturedAt": roster.get("capturedAt"),
            "memberCount": roster.get("totalCount"),
        }

    def publish(self, snapshot):
        response = self._request("POST", snapshot)
        if not isinstance(response, dict) or response.get("ok") is not True:
            raise SyncError("SERVER_SAVE_REJECTED")


def parse_daily_at(value):
    try:
        hour, minute = (int(part) for part in value.split(":"))
    except (ValueError, TypeError):
        raise argparse.ArgumentTypeError("HH:MM形式で指定してください") from None
    if not 0 <= hour <= 23 or not 0 <= minute <= 59:
        raise argparse.ArgumentTypeError("HH:MM形式で指定してください")
    return hour, minute


def main(argv=None):
    default_root = Path.home() / "Library" / "Application Support" / "ShirokumaMembershipSync"
    parser = argparse.ArgumentParser()
    parser.add_argument("--state-dir", type=Path, default=default_root / "state")
    parser.add_argument("--collector", type=Path, default=default_root / "note_membership_roster.js")
    parser.add_argument("--site-origin", default=SITE_ORIGIN)
    parser.add_argument("--daily-at", type=parse_daily_at, default=(6, 40))
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    try:
        token = read_keychain_token()
        client = RoomRosterClient(token, args.site_origin)
        job = SyncJob(args.state_dir, daily_at=args.daily_at)
        result = job.run(
            collect=SafariRosterCollector(args.collector), publish=client.publish,
            readback=client.readback, now_ms=int(time.time() * 1000), force=args.force,
        )
    except SyncError as error:
        result = {"status": "deferred", "code": error.code}
    finally:
        if "token" in locals():
            token = ""
    if result.get("status") not in ("not_due", "already_running"):
        safe = {key: result[key] for key in ("status", "code", "retryAt", "memberCount", "snapshotId") if key in result}
        print(json.dumps(safe, ensure_ascii=False, separators=(",", ":")))
    return 0 if result.get("status") in ("verified", "not_due") else 75


if __name__ == "__main__":
    sys.exit(main())
918020bba1a5f9b78c53a694f5536783fbbcc498
