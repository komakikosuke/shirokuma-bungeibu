# 記事で塗る日本地図：トップページ入口の公開

公開日時：2026年12月1日20:00（日本時間、UTCでは同日11:00）。

本番： https://komakikosuke.github.io/shirokuma-bungeibu/

リンク先： https://komakikosuke.github.io/shirokuma-bungeibu/prefectures/

## 事前に反映する状態

`index.html` の `mapEntry` は `data-launch-at="2026-12-01T20:00:00+09:00"` を持ち、hrefなし・操作不可・COMING SOONの表示で待機する。`home/app.js?v=4` はこの日時にリンク先を `./prefectures/` にし、ボタンを「日本地図を見る」に変更する。ページを開いたままでも切り替わり、非表示タブやスリープからの復帰時にも再確認する。日時判定はブラウザの時計を使用する。公開前にデータ取得や記事収集の完了を待つ必要はない。

## 公開時の一度だけの作業

ユーザーはこの日時での公開を許可済み。追加の公開確認は不要。

1. 日本時間の現在日時が公開日時以降であることを確認する。公開日時より前には進めない。
2. 接続済みGitHubで `komakikosuke/shirokuma-bungeibu` の `main` から最新の `index.html` とblob SHAを読む。古いファイル全体を上書きしない。
3. `aria-labelledby="mapTitle"` のarticle内だけを通常のリンクに確定する。
   - articleの `coming-soon` クラスを削除する。
   - `<a class="card-link" id="mapEntry" data-launch-at="2026-12-01T20:00:00+09:00" aria-disabled="true" tabindex="-1">` を `<a class="card-link" id="mapEntry" href="./prefectures/">` に置き換える。
   - `id="mapEntryButton"` の `coming-label` クラスを削除する。
   - `id="mapEntryLabel"` の文言を「日本地図を見る」にする。
   - 紹介文、地図イラスト、その他のバナーやヘッダーはそのまま保つ。
4. 変更点がこのバナー内だけであることを確認し、最新blob SHAを指定してGitHubのupdate_fileで `main` の `index.html` を更新する。コミットメッセージは `Open prefecture atlas entrance on homepage`。競合したら最新を読み直し、対象部分だけを再適用する。通常リンクが既に確定していれば重ねて更新しない。
5. GitHub Pagesの対応するビルド・デプロイの成功を確認し、本番トップのバナーが「日本地図を見る」でクリックでき、`/shirokuma-bungeibu/prefectures/` に移動することを確認する。公開結果を簡潔に報告する。失敗時は、予約切替が事前に配信されているか、通常リンクの確定が未完了かを区別して報告する。

`home/app.js` は通常リンクのhrefを見つけると予約処理を終了するため、公開時にJavaScriptの変更は不要。`tests/test_homepage.mjs` は公開前と公開後の両方を検証できる。

この作業で記事収集タスク、メンバー名簿、他のコンテンツ、共有設定を変更しない。
