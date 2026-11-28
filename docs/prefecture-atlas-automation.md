# 記事で塗る日本地図の本番収集

GitHub: `komakikosuke/shirokuma-bungeibu`
更新ブランチ: `main`
本番ページ: https://komakikosuke.github.io/shirokuma-bungeibu/prefectures/

本番はGitHub Pages。記事の自動収集は2026年12月1日0:50（日本時間）から3時間ごとに既存のクラウドタスクが起動する。スケジュールの変更・重複するGitHub cronの追加は不要。

## 1回の実行

1. `main` のこの手順と `data/prefecture-atlas-request.json` の最新内容・blob SHAを読む。同じブランチの収集が進行中なら、重ねて起動せずその実行を確認する。
2. 接続済みGitHubのupdate_fileで `main` の要求JSONだけを更新する。`version` は1、`requestedAt` は現在UTC日時（秒付きISO 8601、末尾Z）。直前に読んだblob SHAを渡し、メッセージは `Request prefecture atlas collection`。競合したら最新内容を読み直して1回だけ再試行する。認証情報をファイルやプロンプトに保存しない。
3. このpushで `.github/workflows/sync-prefecture-atlas.yml` が起動する。要求コミットに対応する `push` 実行を確認し、完了を待つ。承認・接続が必要になったら回避せず、未完了であることを報告する。
4. 成功後に `main` の `data/prefecture-atlas.json` を読み戻す。`version=1`、仮データの印なし、`tag=記事で塗る日本地図`、`generatedAt` が要求時刻以降、`sync.status=ok`、`membership.status=ok`、`membership.checkedAt` が今回の要求時刻以降であることを確認する。0記事でも正常終了。各記事の `isMember` は真偽値とし、私的な名簿全体を含めない。
5. 本番ページは `main` の最新JSONを直接読む。通常の収集でSiteを再公開しない。要求JSON・収集に伴う掲載JSON以外の `main` のファイル、ホームの入口、共有設定は変更しない。正常終了の通知は不要。失敗・部分失敗・読み戻し失敗だけを具体的な原因とともに報告する。

## 掲載条件

登録ハッシュタグの `#記事で塗る日本地図` は必須。いずれかの都道府県タグも必要で、正式名と都・府・県の省略名を許容する。北海道は北海道。派生タグや本文だけの記載は対象外。複数県への掲載・有料記事に対応し、出身地やジャンルでは制限しない。

## メンバー名簿

収集後に `scripts/classify_prefecture_members.py` が、みんなの部室に保存した非公開名簿で現在の権利を照合する。ActionsのOIDCはこのリポジトリの本番収集ワークフローに限定する。照合失敗時は新データをコミットせず前回分を保持する。保存済み名簿の取得日時は `membership.source.capturedAt`、今回の照合日時は `membership.checkedAt`。通常収集のたびにnoteから名簿を取り直す必要はない。新しい入退会は既存の名簿を更新した後に反映する。

## 地図の変化の記録

2026年12月1日0:00（日本時間）以降、収集が完全に成功したときだけ `history` にUTC反映日時 `at` と47都道府県の非負整数件数 `counts` を追記する。初回は開始時の白地図も保存する。削除による件数減少も記録し、記事投稿日から過去を推定しない。全体失敗・部分失敗時は履歴を追加しない。既存の履歴を削除・再生成しない。

12月1日以降の正常終了では、最終 `history.at` が `generatedAt` と一致し、すべてのスナップショットに47県の非負整数件数があることも確認する。表示は最初から最新へ再生し、スライダー操作で停止する。

本番コードに確認用操作欄・仮データ・URLによる比較モードは含めない。
