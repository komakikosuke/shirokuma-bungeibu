(() => {
  const saved = JSON.parse(localStorage.getItem("shirokuma_last_run_v1") || "null");
  if (!saved) return "実行履歴はまだありません。";
  const format = value => value ? new Date(value).toLocaleString("ja-JP", {timeZone: "Asia/Tokyo"}) : "未完了";
  const result = saved.result || {};
  const states = {running: "実行中", paused: "アクセス制限のため保留", success: "正常完了",
    partial: "一部取得失敗", error: "更新エラー"};
  return ["シロクマ文芸部｜前回の更新",
    "状態: " + (states[saved.state] || saved.state),
    "開始: " + format(saved.startedAt),
    "終了: " + format(saved.finishedAt),
    ...(saved.resumeAfter ? ["自動再開予定: " + format(saved.resumeAfter)] : []),
    ...(saved.error ? ["理由: " + saved.error] : []),
    "コメント調査範囲: 公開から直近7日以内",
    "今回のAPI取得: " + (result.noteRequests || 0) + "回",
    "コメント確認: " + (result.commentsChecked || 0) + "件",
    "既存状態維持: " + (result.statesPreserved ?? "確認中")].join("\n");
})()
