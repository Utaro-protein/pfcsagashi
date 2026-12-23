# PFCさがし

セブン-イレブン・ファミリーマート・ローソンの商品と、すき家・なか卯・吉野家・松屋・大戸屋・やよい軒・マクドナルド・ケンタッキーのメニューを、自分で決めたカロリーとPFCの目標から探せるサイトです。

- `index.html` … サイト本体
- `products.json` … 商品データ（自動更新）
- `scripts/update.py` … 各社公式サイトから商品名・価格・販売地域・栄養成分を取得するスクリプト（1秒に1回以下のペース。毎回 robots.txt を確認し、禁止されたURLは取得しません。Crawl-delay があればそれに従います。写真・説明文・ロゴは取得しません）
- `scripts/pdfchain.py` … 栄養成分PDF＋公式メニューページで取り込む外食チェーンの共通処理
- `scripts/nakau.py` … なか卯（すき家と同じ形式のPDF）。公式サイトへのリンクは、なか卯のお願いによりトップページ
- `scripts/yoshinoya.py` … 吉野家（自前の形のPDFを日本語のページだけ読む。地域限定メニューは載せない）。吉野家のサイトポリシーは営利目的の利用を禁じているため、収益化の前に許可が必要
- `scripts/matsuya.py` … 松屋（PDFはなく、商品ページの栄養成分と価格を読む。牛めし・定食の値はみそ汁込み）。松屋のサイトポリシーも営利目的の利用を禁じているため、収益化の前に許可が必要
- `assets/` … カード画像（ogp.png）とファビコン。サイトのURLは `.github/workflows/deploy.yml` の `SITE_URL` の1か所だけで、公開時に `index.html` の `__SITE_URL__` に入る（独自ドメインに切り替えるときはここを書き換える）
- `scripts/ootoya.py` … 大戸屋（店舗ごとにメニューと価格が違うため、基準の1店舗＝池袋東口店の栄養成分一覧とメニュー一覧を読む。炭水化物は糖質＋食物繊維。弁当は載せない）
- `scripts/yayoiken.py` … やよい軒（都道府県ごとにメニューと価格が違うため、東京都の栄養成分一覧とメニュー一覧を読む。もち麦ごはんの追加料金は商品ページから読む。テイクアウトは載せない）
- `scripts/mcdonalds.py` … マクドナルド（栄養成分一覧表と各商品ページの最低価格。セット・ソース類・地域限定は載せない）
- `scripts/kfc.py` … ケンタッキー。価格はメニューページから自動取得。栄養成分は `data/kfc_nutrition.json` から読む
  - 栄養成分表PDFは robots.txt で禁止された /api/ の下にあるため自動では取らない。新しいPDFが出たらブラウザで保存し、`python3 scripts/kfc_pdf.py 保存したPDF` で `data/kfc_nutrition.json` を作り直してコミットする（PDFそのものはリポジトリに入れない。pdftotext が必要）
- `scripts/sukiya.py` … すき家。栄養成分は公式の「栄養成分一覧表」PDF、価格は公式メニューページ（店内価格）から取得。公式メニューページに無いメニューは載せません。サイズ違いは base_item_id でまとめます
- `scripts/schema.py` … 商品データの形式とチェーン表
- `scripts/check_data.py` … 更新後のデータ確認
- `.github/workflows/update-data.yml` … 週2回（火曜 2:47・金曜 7:13 日本時間）の自動更新。「Actions」タブから手動実行もできます
- `.github/workflows/deploy.yml` … GitHub Pages への反映
