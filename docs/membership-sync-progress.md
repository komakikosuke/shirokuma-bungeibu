# noteメンバー名簿の日次自動更新：作業記録

2026-12-01更新。**初回の全件取得・保存・読戻し照合に成功し、Macの日次自動更新を有効化した。** 最新名簿は68人。初回の実行結果と本番サーバーログを確認済み。翌日以降の定期実行実績はまだ未確認。

## 現在の状態

- GitHub PR [#4](https://github.com/komakikosuke/shirokuma-bungeibu/pull/4) をmainへ統合した。
  - merge commit: `727844631e2ce5aac221679798444f637faa0b38`
- 部室の `ROOM_MEMBERSHIP_SYNC_TOKEN` だけを新しい秘密値へ更新した。
  - Sites環境設定: revision 10 → 11
  - `ROOM_MEMBER_NETWORK_SECRET`、`ROOM_MEMBER_PASSWORD_SHA256` は保持。
  - 公開範囲、部室パスワード、サイトコードは変更していない。
- 保存済みversion 50を環境revision 11で再デプロイし、production deploymentは成功した。
- 更新用トークン入りの一回限りのMacセットアップファイルを非公開で作成した。公開GitHubにはプレースホルダーの雛形だけを置いている。
- ユーザーがMacでセットアップを実行し、全件取得・保存・読戻し照合の成功を示す `status: verified` と `memberCount: 68` を確認した。
- インストーラーの `launchctl bootstrap` と `launchctl enable` が成功し、「初回照合に成功し、日次自動更新を有効化しました。」の出力を確認した。
- 本番Workerログでも管理APIのGET → POST → GETがすべて200で完了したことを確認した。具体的な記録は以下。

## 確定した部室API

部室version 50（source commit `3df206cb3ceb9a5a8e1704740de1991ca792204b`）の実装から確認した。

- エンドポイント: `GET /api/admin/members`、`POST /api/admin/members`
- 認証: `Authorization: Bearer <ROOM_MEMBERSHIP_SYNC_TOKEN>`
- GET: `roster.snapshotId / capturedAt / importedAt / totalCount` を返す。
- POST: 完全なスナップショットを受け取り、D1の `room_membership_state` と `room_members` をトランザクションで更新する。
- 同じsnapshotId・同じ内容の再送は成功として扱う。
- 同じIDの別内容、古い名簿、取得から24時間を超えた名簿、不完全な名簿は拒否する。
- 保存失敗時は以前の完全名簿を維持する。

日本地図と20字小説はOIDC経路で会員判定を行い、この管理用トークンを参照しない。日本地図は次の通常収集で最新名簿を反映する。20字小説は投稿日時点の資格を保持し、現在の名簿だけで過去作品を書き換えない。

## 実装

### `scripts/note_membership_roster.js`

Safariのnoteログイン状態で `/api/v2/circle/members?page=N` を取得する。

- 全ページ、`totalCount`、重複、終端、最初のページの再確認を検証する。
- リクエスト間隔を2.5秒以上空ける。
- 403・429では即停止し、30分以上の保留を返す。連打しない。
- `subscriptionInfo` 配列から加入日、退会日、解約予約、更新日を保持する。
- 連絡先、価格、決済方法、招待URLは取得・保存しない。
- 全件取得が確定するまでスナップショットを成功扱いにしない。

### `scripts/membership_sync_state.py`

- 不完全な一覧を送信しない。
- 送信前に同じsnapshotIdの名簿を権限600のローカル状態へ保存する。
- 送信成否不明時は、再送前にサーバーの保存結果を読む。
- 未保存なら同じsnapshotIdで再送する。
- snapshotId、取得時刻、件数がすべて一致するまで成功日を記録しない。
- より新しいサーバー名簿を古い保留名簿で上書きしない。
- ファイルロックで多重起動を防ぐ。
- ログには状態コード、件数、snapshotIdだけを出し、名簿・秘密値・生の例外本文を出さない。

### `scripts/membership_sync_macos.py`

- 専用のSafariウィンドウを開き、既存収集処理をページ内で実行する。URLの変化で見失わないようAppleScriptのウィンドウIDで追跡する。
- 部室APIへのHTTP接続ではSafariのUser-Agentを設定する。Python標準のUser-AgentがSitesの手前で403になる事象に対応済み。
- noteのCookieはSafariの外へ出さない。
- 更新用トークンはmacOSキーチェーンから読む。
- 部室APIへのPOST、GET読戻し、完全一致の照合を状態管理へ接続する。
- 401、403、429、409、通信切断を安定した状態コードへ変換する。

### `scripts/install_membership_sync_macos.sh`

- コードを `~/Library/Application Support/ShirokumaMembershipSync/` へ権限600で置く。
- 更新用トークンをmacOSキーチェーンへ保存する。
- 最初に強制同期を1回実行する。
- 結果が `verified` の場合だけLaunchAgentを登録・有効化する。
- 失敗、保留、件数不一致、ログイン切れ、保存照合失敗では日次実行を有効化しない。

LaunchAgentは30分間隔で起動するが、状態管理が日本時間6:40以降に1日1回だけ収集する。成功済みの日はnoteにも部室にも接続しない。Macのスリープ中に時刻を過ぎた場合は、起床後の次回起動で未実行分を行う。

## 検証

### GitHub側

- note取得処理: 10件
- 状態管理: 15件
- Safari・Bearer認証・管理APIアダプター: 6件
- 合計: **31件成功**

### 部室version 50側

- 管理API: 10件
- 設定経由の名簿同期: 2件
- 部員累計時間: 16件
- 日本地図の会員判定: 4件
- 20字小説の会員判定: 5件
- 合計: **37件成功**

## 既知の本番データ（初回同期前）

- 2026-11-30確認時のnote API: `totalCount: 69`
- 部室の保存名簿: 2026-11-24 13:52:52 JST取得、67人

これは初回同期前の記録であり、現在値はMacでの本番収集時に再確認する。

## 初回本番同期の確認記録

- 実行日: 2026-12-01
- 結果: `verified`
- 保存・照合した会員数: **68人**
- snapshotId: `20239e84-90d1-489d-abe8-865b2b400847`
- 保存前GET: 2026-12-01 17:54:04.522 JST、HTTP 200
- 保存POST: 2026-12-01 17:54:29.539 JST、HTTP 200
- 保存後GET: 2026-12-01 17:54:29.771 JST、HTTP 200

会員数とsnapshotIdの一致はMacの実行結果から確認した。サーバーログで保存と読戻しが成功したことも確認した。会員名、契約内容、秘密値は作業記録へ含めていない。

## 今後の運用

- 日本時間6:40以降、1日1回更新する。LaunchAgentは30分間隔で起動し、未実行の日だけ通信する。
- スリープ中なら、起床後の次回起動でその日の未実行分を処理する。
- 403/429で少なくとも30分保留する。送信成否不明の場合は保存側を先に読み、同じsnapshotIdを再利用する。
- 今回のようなローカルSafari設定エラーで、保留中の送信データがない場合だけ、手動の強制再試行で設定修正を直ちに確認できる。noteや部室のアクセス制限は強制実行でも保留を維持する。
- 初回設定の追加作業は不要。翌日以降の定期実行は初回成功とは別に実績確認の対象となる。
