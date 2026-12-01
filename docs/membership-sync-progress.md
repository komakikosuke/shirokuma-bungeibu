# noteメンバー名簿の日次自動更新：作業記録

2026-12-01更新。**コード・サーバー設定・Mac用セットアップは完成。日次実行はまだ有効化していない。** Macで初回の「全件取得 → 部室へ保存 → GETで読戻し照合」が成功した場合だけLaunchAgentを有効化する。

## 現在の状態

- GitHub PR [#4](https://github.com/komakikosuke/shirokuma-bungeibu/pull/4) をmainへ統合した。
  - merge commit: `727844631e2ce5aac221679798444f637faa0b38`
- 部室の `ROOM_MEMBERSHIP_SYNC_TOKEN` だけを新しい秘密値へ更新した。
  - Sites環境設定: revision 10 → 11
  - `ROOM_MEMBER_NETWORK_SECRET`、`ROOM_MEMBER_PASSWORD_SHA256` は保持。
  - 公開範囲、部室パスワード、サイトコードは変更していない。
- 保存済みversion 50を環境revision 11で再デプロイし、production deploymentは成功した。
- 更新用トークン入りの一回限りのMacセットアップファイルを非公開で作成した。公開GitHubにはプレースホルダーの雛形だけを置いている。
- このLinux環境からユーザーのMac Safari・キーチェーン・launchdは操作できないため、**初回の本番名簿取得・保存照合と日次登録だけが未実施**。
- したがって、2026-12-01時点では本番名簿を更新しておらず、日次同期も稼働済みとは扱わない。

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

- 専用のSafariタブを開き、既存収集処理をページ内で実行する。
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
- 状態管理: 14件
- Safari・Bearer認証・管理APIアダプター: 5件
- 合計: **29件成功**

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

## 残る一回限りのMac作業

1. Safariでnoteへログインしておく。
2. Safariで「Apple EventsからのJavaScriptを許可」を有効にする。
3. 非公開のセットアップファイルをMacへダウンロードし、Terminalから1回実行する。
4. 出力の `status` が `verified` であることを確認する。

`verified` は、noteの全件取得、部室への保存、同じsnapshotId・取得時刻・件数の読戻し照合がすべて成功したことを示す。その場合だけインストーラーが日次実行を有効化する。
