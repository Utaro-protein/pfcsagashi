# PFCさがし

セブン-イレブン・ファミリーマート・ローソンの商品を、自分で決めたカロリーとPFCの目標から探せるサイトです。

- `index.html` … サイト本体
- `products.json` … 商品データ（自動更新）
- `scripts/update.py` … 各社公式サイトから商品名・価格・販売地域・栄養成分を取得するスクリプト（1秒に1回以下のペース。毎回 robots.txt を確認し、禁止されたURLは取得しません。Crawl-delay があればそれに従います。写真・説明文・ロゴは取得しません）
- `scripts/check_data.py` … 更新後のデータ確認
- `.github/workflows/update-data.yml` … 週2回（火曜 2:47・金曜 7:13 日本時間）の自動更新。「Actions」タブから手動実行もできます
- `.github/workflows/deploy.yml` … GitHub Pages への反映
