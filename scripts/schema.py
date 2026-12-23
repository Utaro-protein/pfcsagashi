"""PFCさがし 商品データの形式（schema 3）

コンビニに加えて、将来は外食チェーン（牛丼・定食・ハンバーガーなど）も同じ形で入れる。

商品1件の項目
  id              商品ID。コンビニは "sej:091816"、すき家は "sukiya:牛丼:並盛"（メニュー名:サイズ）
  n               商品名
  business_type   業態: "convenience"（コンビニ） / "restaurant"（外食）
  chain           チェーン: "seven" / "familymart" / "lawson" / "sukiya" / "nakau" / "yoshinoya" / "matsuya" / "ootoya" / "yayoiken" / "mcdonalds" / "kfc" / "mos" / "subway"
  store_category  店の種類: "コンビニ" / "牛丼" / "定食" / "ハンバーガー" など
  base_item_id    ベースのメニューID。サイズ違い・トッピング違いを同じIDでまとめる（コンビニは id と同じ）
  variant         バリエーション: "並盛" / "大盛" / "チーズトッピング" など（コンビニは ""）
  vo              同じ base_item_id の中での並び順（公式の表の順。コンビニはなし）
  source_type     データ取得元の形式: "html" / "pdf" / "image" など
  fetched_at      栄養成分を公式から読んだ日（YYYY-MM-DD）
  g               ジャンル: rice / bento / chicken / salad / sweet / drink
  y               価格（税込・円。0は不明）
  k, p, f, c      カロリー（kcal）・たんぱく質・脂質・炭水化物（g）
  r, ra           販売地域（11地域のリスト。空は全国）と、公式の都道府県単位の表記
  d               発売日（公式の表記のまま）
  url             公式の商品ページ
  first, last     初めて取り込んだ日・最後に公式の一覧で見かけた日
  end, chk        販売終了の可能性・要確認（サイトに出さない）
  tags            バッジ

ファイル全体には chains（チェーン表）を持つ。表示名・注意書き（note）などはここから引く。
sources には、PDFなどまとめて公開されているデータの取得元と、前回の更新日・ハッシュを残す。
"""

SCHEMA = 3

# チェーン表。外食チェーンを足すときはここに1行加える
CHAINS = {
    "seven":      {"name": "セブン-イレブン",  "business_type": "convenience", "store_category": "コンビニ"},
    "familymart": {"name": "ファミリーマート", "business_type": "convenience", "store_category": "コンビニ"},
    "lawson":     {"name": "ローソン",         "business_type": "convenience", "store_category": "コンビニ"},
    "sukiya":     {"name": "すき家",           "business_type": "restaurant",  "store_category": "牛丼",
                   "note": "店舗によって、お取り扱いメニューや価格が異なる場合があります。価格は店内の価格です。"},
    "nakau":      {"name": "なか卯",           "business_type": "restaurant",  "store_category": "丼・うどん",
                   "note": "店舗によって、お取り扱いメニューや価格が異なる場合があります。価格は店内の価格です。公式サイトへのリンクは、なか卯のお願いによりトップページにつながります。"},
    "yoshinoya":  {"name": "吉野家",           "business_type": "restaurant",  "store_category": "牛丼",
                   "note": "店舗によって、お取り扱いメニューや価格が異なる場合があります。価格は店内の価格です。地域限定メニューは載せていません。"},
    "matsuya":    {"name": "松屋",             "business_type": "restaurant",  "store_category": "牛めし・定食",
                   "note": "店舗によって、お取り扱いメニューや価格が異なる場合があります。牛めし・定食などの栄養成分は、店内でつくみそ汁を含んだ値です。"},
    "ootoya":     {"name": "大戸屋",           "business_type": "restaurant",  "store_category": "定食",
                   "note": "店舗によって、お取り扱いメニューや価格が異なります。メニューと価格は大戸屋ごはん処 池袋東口店（店内）のものです。定食の栄養成分は白ご飯の場合の値です。"},
    "yayoiken":   {"name": "やよい軒",         "business_type": "restaurant",  "store_category": "定食",
                   "note": "店舗によって、お取り扱いメニューや価格が異なります。メニューと価格は東京都の店舗（店内）のものです。定食の白米はおかわり自由で、もち麦ごはんの価格は変更料金込みです。"},
    "mcdonalds":  {"name": "マクドナルド",     "business_type": "restaurant",  "store_category": "ハンバーガー",
                   "note": "店舗によって、お取り扱いメニューや価格が異なります。価格は公式サイトに載っている単品の最低価格（「¥220～」の220円）で、店舗によっては高くなります。セットは載せていません。"},
    "kfc":        {"name": "ケンタッキー",     "business_type": "restaurant",  "store_category": "フライドチキン",
                   "note": "栄養成分は公式の栄養成分表（PDF）の値で、新しい表が出るまで更新されません。価格は公式サイトのメニューの税込価格です（一部店舗では価格が異なります）。セット・パックは載せていません。"},
    "mos":        {"name": "モスバーガー",     "business_type": "restaurant",  "store_category": "ハンバーガー",
                   "note": "価格は公式サイトの税込価格です（店内飲食とお持ち帰りは同じ価格。モスカフェなど一部価格が異なる店舗があります）。セット・パックは載せていません。"},
    "subway":     {"name": "サブウェイ",       "business_type": "restaurant",  "store_category": "サンドイッチ",
                   "note": "栄養成分は公式の栄養情報（PDF）の値で、サンドイッチはレギュラーサイズ・おすすめのパン／ドレッシング／野菜の場合です。パンやトッピングを変えると値が変わります。サラダにはドレッシングが入っていません。フットロング・セットは載せていません。"},
}

# 取得スクリプトの中の記号（id の頭の部分）→ chain
SITE_TO_CHAIN = {"sej": "seven", "fam": "familymart", "law": "lawson"}
# 古い形式の「s」（表示名）→ chain
NAME_TO_CHAIN = {v["name"]: k for k, v in CHAINS.items()}

def chain_info(chain):
    return CHAINS[chain]

def migrate_item(it):
    """古い形式（schema 2 以前）の商品を schema 3 にする。すでに新しい形式ならそのまま。"""
    if "chain" not in it:
        chain = NAME_TO_CHAIN.get(it.get("s")) or SITE_TO_CHAIN.get(it["id"].split(":")[0])
        if not chain:
            raise ValueError(f"チェーンが分かりません: {it['id']} / {it.get('s')}")
        it["chain"] = chain
    info = CHAINS[it["chain"]]
    it.setdefault("business_type", info["business_type"])
    it.setdefault("store_category", info["store_category"])
    it.setdefault("base_item_id", it["id"])
    it.setdefault("variant", "")
    it.setdefault("source_type", "html")
    it.setdefault("fetched_at", it.get("first") or "")
    it.pop("s", None)
    it.pop("t", None)
    return it

def migrate(data):
    """ファイル全体を schema 3 にする。"""
    data["items"] = [migrate_item(it) for it in data.get("items", [])]
    data["chains"] = CHAINS
    data["schema"] = SCHEMA
    return data
