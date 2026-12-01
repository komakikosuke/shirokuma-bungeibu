# 注目記事マガジンの調査・復旧（2026-12-02）

## 確認した原因

GitHub Actions の候補収集は起動していたが、コメント調査の保存状態が
`paused / pending / phase=comments` のまま続いていた。
`n03d807678918` のコメント API が繰り返し HTTP 403 を返し、
30分待って再開しても同じ記事に戻っていた。
コメントの再開中は記事一覧を収集しないため、`harvestedAt` は
2026-11-29 14:33:03 JST、最新の記事インデックスは同日14:10:22公開で止まった。
空のコメント結果も6時間後には再調査対象となり、未調査の記事に到達しにくかった。

Actions の `success` は、保留状態を保存して正常終了した意味を含む。
記事収集・マガジン追加までの成功とは限らない。
実例は [12月2日4:38終了の収集](https://github.com/komakikosuke/shirokuma-bungeibu/actions/runs/46728250433)。

マガジン公開 API の更新時刻は **12月1日1:20:55 JST**。
「ラベンダー」「QED」など11月30日に選定された記事も実際に掲載されていた。
したがって、マガジンへの追加が11月29日から全停止していた証拠はない。
この更新時刻だけでは、Macの自動処理が最後に成功した正確な時刻までは確定しない。

## 修正

- コメント調査を再開中でも、6時間ごとの収集枠が変わったら新着記事一覧を更新する。
- 調査が済んでいない記事を先に確認する。403/429を返した記事にも試行時刻を保存し、
  同じ記事によって他の記事の調査が進まなくなることを防ぐ。
- 403/429後は引き続き全体の通信を30分保留する。直列通信、3秒間隔、
  1回80通信・4分の上限、コメント確認対象の公開後7日間を維持する。
- ログに記事一覧の更新時刻、最新公開日時、未解決のコメントエラー数を出す。
- Safari同期に `--featured-only` と読み取り専用の `--diagnose-featured` を追加する。
  通常の実行、20字小説・部室の実行条件、共通の毎時50件制限、初回ベースライン、
  注目記事の1回5件制限は維持する。

候補の抽出・週ごとの作者別選定・下書き/除外判定・URL重複除外などの掲載基準は変更しない。

## Macで残っている確認

今回の作業環境はLinuxであり、Macの実ログ・Keyboard Maestro設定・Safariセッションは
直接読めない。GitHubへの反映はMacのインストール済みスクリプトを置き換えない。

公開マガジンとの初回照合では200対象中195件が掲載済みだった。
未掲載5件のうち次の3件は公開 API が404を返した。

- `arare1235/n/n4e41db4fd950`
- `wantarou_inuyama/n/n4968c91acb91`
- `tojisha_watashi/n/n1e8c5fbc4cf5`

残る `hot_zephyr144/n/n7b22296e773f` と `great_flea4521/n/n7ab8c955bed0` は公開中だが、
11月14日選定のため初回ベースラインで意図的に対象外だった可能性がある。
Macの `state.json` を読むまでは「追加漏れ」と断定せず、過去分を一括再追加しない。
マガジン全体は196記事で、選定リストにない既存1記事も保持する。

Macを操作できるようになったら、まず以下を実行する。
Safari操作・同期状態の初期化・追加済み履歴の変更は行わない。

```bash
featured_sync_tmp="$(mktemp -t shirokuma-featured)" &&
curl -fsSL 'https://raw.githubusercontent.com/komakikosuke/shirokuma-bungeibu/main/scripts/note_magazine_sync.py' -o "$featured_sync_tmp" &&
/usr/bin/python3 "$featured_sync_tmp" --diagnose-featured
```

`pendingAccordingToLocalState` は未確認の追加対象、`baselineMissing` は初回同期で
既読扱いとなった記事、`recordedAddedButPublicMissing` はローカル確認済みだが
公開マガジンには存在しない記事。`latestFeaturedConfirmationLog` は実ログの最終成功行。
`localStateExists=false` の場合、過去の状態ファイルの所在・バックアップを先に調べる。

Safari停止フラグがなく、対象とログを確認できたら1件を試す。
これは20字小説・部室のフィードや状態ファイルを読み書きしない。

```bash
/usr/bin/python3 "$featured_sync_tmp" --featured-only --max-works 1
```

実際の追加成功と公開マガジンへの掲載を照合後、同じコマンドから
`--max-works 1` を外して残りを5件ずつ処理する。
Safari停止フラグがある場合は診断に出た原因を確認してから
`--featured-only --resume-safari --max-works 1` で再開する。
初回ベースライン・追加済み履歴・時間枠を削除して再開してはいけない。

## 検証

候補収集14件、マガジン同期38件、Mac向け収集JavaScript6件のテストに合格。
Keyboard Maestroパッケージとテスト済みソースの一致も確認した。
Mac上のSafari実動作・今後の定期実行の継続確認は未完了。
