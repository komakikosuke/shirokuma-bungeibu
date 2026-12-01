# noteメンバー名簿の日次同期（Mac）

Safariのnoteログイン状態を使って、非公開の部室名簿を毎日更新します。noteのCookieと更新用トークンはSafari・キーチェーンの外へ出しません。連絡先、価格、支払方法、招待URLは取得しません。

## 初回設定

1. Safariでnoteへログインする。
2. Safariの「開発」メニューで「Apple EventsからのJavaScriptを許可」を有効にする。表示されない場合は、Safariの設定にある詳細設定からWebデベロッパ用の機能を表示する。
3. `scripts/` の次の4ファイルを同じ場所に置く。
   - `install_membership_sync_macos.sh`
   - `membership_sync_macos.py`
   - `membership_sync_state.py`
   - `note_membership_roster.js`
4. ターミナルでインストーラーを実行し、求められたときだけ名簿更新用トークンを入力する。

```text
zsh scripts/install_membership_sync_macos.sh
```

トークンはmacOSキーチェーンのサービス `jp.komakikosuke.shirokuma-membership-sync`、アカウント `ROOM_MEMBERSHIP_SYNC_TOKEN` に保存されます。ソース、plist、ログには保存されません。

インストーラーは最初に全ページを取得し、部室へ保存したあと、同じsnapshotId・取得時刻・件数をGETで読み戻します。結果が `verified` の場合だけLaunchAgentを有効化します。403/429、ログイン切れ、件数不一致、保存照合失敗では日次実行を有効化しません。

## 日次動作

- LaunchAgentは30分間隔で状態だけを確認します。
- 日本時間6:40を過ぎ、その日にまだ成功していない場合だけnoteと部室へ接続します。
- 成功後は同じ日の接続を行いません。
- 403/429では少なくとも30分待ち、同じスナップショットを保持します。
- Macがスリープ中なら、起床後の次回起動でその日の未実行分を処理します。
- 送信成否が不明なときは、再送の前にサーバーの保存状態を読みます。

## 保存場所

- コード・非公開状態：`~/Library/Application Support/ShirokumaMembershipSync/`
- LaunchAgent：`~/Library/LaunchAgents/jp.komakikosuke.shirokuma-membership-sync.plist`
- ログ：`~/Library/Application Support/ShirokumaMembershipSync/log/`

状態ファイルは保留中の正規化済み名簿を含む場合があるため、共有・添付しないでください。ログには状態コード・件数・snapshotIdだけが出ます。

## 手動の再照合

日次登録済みのコードで、初回と同じ完全同期・読戻し照合を実行します。

```text
/usr/bin/python3 "$HOME/Library/Application Support/ShirokumaMembershipSync/membership_sync_macos.py" \
  --state-dir "$HOME/Library/Application Support/ShirokumaMembershipSync/state" \
  --collector "$HOME/Library/Application Support/ShirokumaMembershipSync/note_membership_roster.js" \
  --force
```

成功時は `status` が `verified` です。会員名や契約内容は出力されません。
