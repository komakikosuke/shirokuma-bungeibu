"""Durable membership-sync coordinator. Live service adapters are not configured.

collect(previous_count) returns the validated note collector's complete snapshot.
publish(snapshot) sends that exact snapshot; readback() returns stored metadata.
No endpoint, authentication scheme, or unattended job is guessed by this module.
"""

import fcntl
import json
import os
import re
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

JST = timezone(timedelta(hours=9))
OWNER = "komaki_kousuke"
IDENTITY = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_-]{0,99}$")
FORCE_RETRY_BYPASS_CODES = {
    "SAFARI_DOCUMENT_LOST",
    "SAFARI_JAVASCRIPT_PERMISSION_REQUIRED",
    "SAFARI_AUTOMATION_PERMISSION_REQUIRED",
    "NOTE_LOGIN_OR_PAGE_REQUIRED",
}


class SyncError(Exception):
    def __init__(self, code, retry_after_seconds=1800):
        super().__init__(code)
        self.code = code
        self.retry_after_seconds = max(1800, retry_after_seconds)


def _integer(value, minimum=0):
    return type(value) is int and value >= minimum


def validate_snapshot(snapshot, now_ms, previous_count=0):
    if not isinstance(snapshot, dict):
        raise SyncError("INVALID_SNAPSHOT")
    if (snapshot.get("version") != 1 or snapshot.get("ownerNoteId") != OWNER
            or snapshot.get("complete") is not True):
        raise SyncError("INVALID_SNAPSHOT")
    snapshot_id = snapshot.get("snapshotId")
    captured = snapshot.get("capturedAt")
    members = snapshot.get("members")
    if (not isinstance(snapshot_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", snapshot_id)
            or not _integer(captured, 1) or captured > now_ms + 300000
            or not _integer(snapshot.get("pageCount"), 1)
            or not isinstance(members, list)
            or not _integer(snapshot.get("reportedTotal"))
            or len(members) != snapshot["reportedTotal"]):
        raise SyncError("INVALID_SNAPSHOT")
    if previous_count > 0 and not members:
        raise SyncError("UNEXPECTED_EMPTY_ROSTER")
    identities = set()
    for member in members:
        if not isinstance(member, dict):
            raise SyncError("INVALID_MEMBER")
        note_id = member.get("noteId")
        if (not isinstance(note_id, str) or not IDENTITY.fullmatch(note_id)
                or note_id.lower() in identities):
            raise SyncError("INVALID_MEMBER")
        identities.add(note_id.lower())
        if (not isinstance(member.get("displayName"), str)
                or type(member.get("isKicked")) is not bool
                or not isinstance(member.get("subscriptions"), list)):
            raise SyncError("INVALID_MEMBER")
        # The collector owns subscription normalization. Reject accidental private fields.
        if set(member) != {"noteId", "displayName", "isKicked", "subscriptions"}:
            raise SyncError("UNEXPECTED_MEMBER_FIELDS")
        for subscription in member["subscriptions"]:
            if (not isinstance(subscription, dict)
                    or set(subscription) != {"joinedAt", "leftAt", "isCanceled", "renewalDate", "kind"}
                    or type(subscription.get("isCanceled")) is not bool):
                raise SyncError("INVALID_SUBSCRIPTION")
            for key in ["joinedAt", "leftAt", "renewalDate", "kind"]:
                value = subscription[key]
                if value is not None and not isinstance(value, str) and not _integer(value):
                    raise SyncError("INVALID_SUBSCRIPTION")
    return snapshot


def validate_stored(metadata):
    """Internal adapter contract, NOT an assertion about the current server API."""
    if (not isinstance(metadata, dict) or metadata.get("ownerNoteId") != OWNER
            or not _integer(metadata.get("memberCount"))
            or not _integer(metadata.get("capturedAt"))
            or (metadata.get("snapshotId") is not None
                and not isinstance(metadata["snapshotId"], str))):
        raise SyncError("INVALID_READBACK")
    return metadata


def matches(stored, snapshot):
    return (stored["snapshotId"] == snapshot["snapshotId"]
            and stored["memberCount"] == len(snapshot["members"])
            and stored["capturedAt"] == snapshot["capturedAt"])


class SyncJob:
    """One journal preserves the pending snapshot across ambiguous delivery failures."""

    def __init__(self, state_directory, daily_at=(6, 40)):
        self.directory = Path(state_directory)
        self.daily_at = daily_at

    def _read(self):
        path = self.directory / "state.json"
        if not path.exists():
            return {"version": 1, "retryAt": 0, "lastVerifiedDay": None, "pending": None}
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            raise SyncError("INVALID_LOCAL_STATE") from None
        if (not isinstance(state, dict) or state.get("version") != 1
                or not _integer(state.get("retryAt"))
                or not all(key in state for key in ["pending", "lastVerifiedDay"])):
            raise SyncError("INVALID_LOCAL_STATE")
        return state

    def _save(self, state):
        fd, temporary = tempfile.mkstemp(prefix=".state-", dir=self.directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(state, handle, ensure_ascii=False, separators=(",", ":"))
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.directory / "state.json")
            directory_fd = os.open(self.directory, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def run(self, *, collect, publish, readback, now_ms, force=False):
        # State directories must be dedicated private directories, not user document roots.
        if self.directory.is_symlink():
            raise SyncError("UNSAFE_STATE_DIRECTORY")
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.directory.chmod(0o700)
        fd = os.open(self.directory / "run.lock", os.O_CREAT | os.O_RDWR, 0o600)
        with os.fdopen(fd, "w") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return {"status": "already_running"}
            # Never overwrite unreadable journals: they might contain an unverified delivery.
            state = self._read()
            if now_ms < state["retryAt"]:
                can_retry_local_setup = (
                    force and state["pending"] is None
                    and state.get("lastError") in FORCE_RETRY_BYPASS_CODES
                )
                if not can_retry_local_setup:
                    return {"status": "deferred", "retryAt": state["retryAt"]}
                state.update(retryAt=0, lastError=None)
                self._save(state)
            local = datetime.fromtimestamp(now_ms / 1000, JST)
            today = local.date().isoformat()
            if state["pending"] is None and not force:
                if (state["lastVerifiedDay"] == today
                        or (local.hour, local.minute) < self.daily_at):
                    return {"status": "not_due"}
            try:
                stored = validate_stored(readback())
                if state["pending"] is None:
                    snapshot = validate_snapshot(collect(stored["memberCount"]), now_ms, stored["memberCount"])
                    # Fail before persisting unexpected non-JSON values.
                    snapshot = json.loads(json.dumps(snapshot, allow_nan=False))
                    state["pending"] = snapshot
                    self._save(state)
                snapshot = validate_snapshot(state["pending"], now_ms)
                if not matches(stored, snapshot):
                    if stored["snapshotId"] == snapshot["snapshotId"]:
                        raise SyncError("SNAPSHOT_ID_CONFLICT")
                    if stored["capturedAt"] >= snapshot["capturedAt"]:
                        state["pending"] = None
                        raise SyncError("NEWER_SERVER_SNAPSHOT")
                    publish(snapshot)
                    stored = validate_stored(readback())
                    if not matches(stored, snapshot):
                        raise SyncError("SAVE_NOT_VERIFIED")
                captured_day = datetime.fromtimestamp(snapshot["capturedAt"] / 1000, JST).date().isoformat()
                state.update(lastVerifiedDay=captured_day, lastVerifiedAt=now_ms,
                             lastVerifiedSnapshotId=snapshot["snapshotId"],
                             lastVerifiedCount=len(snapshot["members"]),
                             pending=None, retryAt=0, lastError=None)
                self._save(state)
                return {"status": "verified", "snapshotId": snapshot["snapshotId"],
                        "memberCount": len(snapshot["members"])}
            except Exception as error:
                # Logs/statuses contain stable codes only, never adapter exceptions or rosters.
                code = error.code if isinstance(error, SyncError) else "ADAPTER_FAILED"
                delay = error.retry_after_seconds if isinstance(error, SyncError) else 1800
                state.update(retryAt=now_ms + max(1800, delay) * 1000, lastError=code)
                self._save(state)
                return {"status": "deferred", "code": code, "retryAt": state["retryAt"]}
