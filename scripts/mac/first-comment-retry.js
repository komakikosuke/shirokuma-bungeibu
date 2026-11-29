(() => {
  if (location.hostname !== "note.com") return "WAIT";
  const saved = JSON.parse(localStorage.getItem("shirokuma_last_run_v1") || "null");
  if (!saved || saved.version !== 2) return "WAIT";
  if (saved.state === "paused" && Number.isFinite(Date.parse(saved.resumeAfter)) &&
      Date.now() >= Date.parse(saved.resumeAfter)) return "RESUME";
  if (saved.state === "success" && saved.finishedAt &&
      localStorage.getItem("shirokuma_first_comment_sync_attempt_v2") !== saved.finishedAt) {
    localStorage.setItem("shirokuma_first_comment_sync_attempt_v2", saved.finishedAt);
    return "SYNC";
  }
  return "WAIT";
})()
