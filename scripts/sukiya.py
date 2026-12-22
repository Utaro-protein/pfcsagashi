"""すき家のメニューを取得する

- 栄養成分: 公式の「栄養成分一覧表」PDF（表として読む）
- 価格: 公式のメニューページ（店内の価格）
写真・説明文は取らない。

サイズ違い（ミニ・並盛・大盛…）は、同じ base_item_id にまとめ、variant にサイズを入れる。
"""
import datetime, hashlib, html, re, unicodedata

CHAIN = "sukiya"
PDF_URL = "https://images.zensho.co.jp/materials/sukiya/allergen/nutrition.pdf"
MENU_TOP = "https://www.sukiya.jp/menu/"
BASE = "https://www.sukiya.jp"

# それだけでは食べない調味料・トッピングの行は載せない
EXCLUDE = {"スティックシュガー", "ガムシロップ", "コーヒーフレッシュ", "すき家の特製辛口ソース", "フライドにんにく",
           "青ねぎ", "味付のり", "コチュジャンだれ", "とろ～り3種チーズ", "すき家特製マヨネーズ", "おろしポン酢",
           "高菜明太マヨ", "高菜", "明太マヨ", "麻辣オイル", "白髪ねぎ（鍋用・とん汁用）", "白髪ねぎ", "食べラー白髪ねぎ",
           "カレールー"}

# PDFとメニューページで書き方が違う名前（PDFの名前 → メニューページの名前）
ALIAS = {"鮭定食": "焼鮭定食", "さば定食": "塩さば定食", "鮭・納豆定食": "焼鮭・納豆定食", "さば納豆定食": "塩さば・納豆定食",
         "山かけとろろ牛皿定食": "山かけ牛皿定食", "黒鳥龍茶": "黒烏龍茶", "オレンジジュース": "オレンジ",
         "ぶどうジュース": "白ぶどうジュース", "塩サバ": "炙り塩さば", "鮭": "焼鮭", "山かけ": "山かけ(わさび付)",
         "とろ～り3種チーズ": "とろ～り3種のチーズ"}

def norm(name):
    """名前を照らし合わせ用にそろえる（全角半角・波ダッシュ・空白の違いをなくす）"""
    t = unicodedata.normalize("NFKC", name or "")
    t = re.sub(r"[～〜~]", "～", t)
    return re.sub(r"\s+|単品", "", t)

def norm_size(size):
    """サイズの書き方をそろえる（「ごはん大盛」「特盛(肉2倍ごはん大盛)」→「大盛」「特盛」など）"""
    t = unicodedata.normalize("NFKC", size or "")
    t = re.sub(r"\s+", "", t)
    t = re.sub(r"^\(肉\)|^お肉|^ごはん|^ご飯", "", t)
    t = re.sub(r"\(.*?\)$", "", t)
    if t == "並":
        t = "並盛"
    if re.fullmatch(r"1(本|個|枚)", t):
        t = ""
    return t

def loose(name):
    """かっこ書き（ドレッシング除く など）も外した名前"""
    return re.sub(r"[（(].*?[）)]", "", norm(name))

# ---------- ジャンル ----------
def genre(name):
    n = norm(name)
    if re.search(r"ジュース|コーラ|コカ・コーラ|ファンタ|カルピス|茶|コーヒー|ラテ|シェイク", n) and "セット" not in n:
        return "drink"
    if re.search(r"ぷりん|ショコラ|カットりんご", n):
        return "sweet"
    if re.search(r"サラダ|みそ汁|とん汁$", n) and not re.search(r"お食事サラダ|定食|朝食", n):
        return "salad"
    if n == "ごはん":
        return "rice"
    if re.search(r"丼|カレー|定食|朝食|鍋|Wセット|すきすきセット|らーめん|牛$|お子様|お食事サラダ", n):
        return "bento"
    return "chicken"  # たまご・からあげ・ソーセージ・小鉢・皿などのおかず

# ---------- PDF ----------
def parse_pdf(path):
    """PDFの表から (メニュー名, サイズ, kcal, P, F, C) の行を取り出す。更新日の文字も返す。"""
    import pdfplumber
    rows, label = [], ""
    with pdfplumber.open(path) as pdf:
        head = pdf.pages[0].extract_text() or ""
        m = re.search(r"更新日\s*(\d{4})年(\d{1,2})月(\d{1,2})日", head)
        if m:
            label = datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        for page in pdf.pages:
            name = None  # メニュー名は、サイズが並ぶ最初の行にだけ書かれている（ページをまたいでは続かない）
            for table in page.extract_tables():
                for r in table:
                    if len(r) < 7 or (r[0] or "").strip() == "カテゴリー" or (r[3] or "").strip() == "(kcal)":
                        continue
                    if r[1]:
                        name = r[1].replace("\n", "").strip()
                    if not name:
                        continue
                    vals = [(x or "").replace(",", "").strip() for x in r[3:7]]
                    if not all(re.fullmatch(r"\d+(\.\d+)?", v) for v in vals):
                        continue
                    size = unicodedata.normalize("NFKC", (r[2] or "").replace("\n", "").strip())
                    k, p, f, c = (float(v) for v in vals)
                    rows.append({"name": name, "size": size, "k": round(k), "p": p, "f": f, "c": c})
    return rows, label

# ---------- メニューページ（価格） ----------
def list_menu(get, delay):
    """メニューページを読み、{照らし合わせ用の名前: {"url", "prices": {サイズ: 円}}} を返す。"""
    out = {}
    top = get(MENU_TOP, delay)
    if not top:
        return out
    cats = sorted(set(re.findall(r'href="(/menu/in/[a-z_]+/)"', top)))
    pages = []
    for cat in cats:
        s = get(BASE + cat, delay)
        if not s:
            continue
        for u in re.findall(rf'href="({re.escape(cat)}\d+/index\.html)"', s):
            if u not in pages:
                pages.append(u)
    for u in pages:
        s = get(BASE + u, delay)
        if not s:
            continue
        s = re.sub(r"(?s)<!--.*?-->", "", s)
        tm = re.search(r"<title>(.*?)</title>", s, re.S)
        if not tm:
            continue
        name = re.sub(r"\s+", " ", html.unescape(tm.group(1)).split("|")[0]).strip()
        prices = {}
        for ul in re.findall(r'(?s)<ul class="pro_page_size_list">(.*?)</ul>', s):
            for size, yen in re.findall(r'(?s)<div class="size">(.*?)</div>\s*<div class="price">\s*<span>([\d,]+)</span>', ul):
                size = unicodedata.normalize("NFKC", re.sub(r"\s+", "", html.unescape(re.sub(r"<[^>]+>", "", size))))
                prices.setdefault(norm_size(size), int(yen.replace(",", "")))
            break  # 最初の一覧だけ使う
        if name:
            out.setdefault(norm(name), {"name": name, "url": BASE + u, "prices": prices})
    return out

def find_menu(menus, name):
    name = ALIAS.get(name, name)
    n = norm(name)
    if n in menus:
        return menus[n]
    l = loose(name)
    for k, v in menus.items():
        if loose(v["name"]) == l:
            return v
    return None

def price_for(menu, size):
    if not menu or not menu["prices"]:
        return 0
    pr = menu["prices"]
    size = norm_size(size)
    if size in pr:
        return pr[size]
    if len(pr) == 1:
        return next(iter(pr.values()))
    return 0

# ---------- まとめ ----------
def build(rows, menus, label, ts, qualify):
    """PDFの行を schema 3 の商品にする。"""
    items, not_on_menu, order = {}, set(), {}  # order: メニューごとのサイズの数（PDFの並び順を vo に入れる）
    for r in rows:
        if r["name"] in EXCLUDE:
            continue
        base = f"{CHAIN}:{norm(r['name'])}"
        key = base + (f":{r['size']}" if r["size"] else "")
        if key in items:
            continue
        menu = find_menu(menus, r["name"])
        # 公式メニューページに今載っていないもの（季節限定の終了・お子様セットの単品など）は載せない
        if menus and not menu:
            not_on_menu.add(r["name"])
            continue
        y = price_for(menu, r["size"])
        # かっこ書きの違う別メニュー（たまご1個／2個など）のページに当たったときは、価格を使わない
        extra = set(re.findall(r"[（(](.*?)[）)]", norm(ALIAS.get(r["name"], r["name"])))) - set(re.findall(r"[（(](.*?)[）)]", norm(menu["name"]))) if menu else set()
        if any("除" not in x for x in extra):
            y = 0
        it = {"id": key, "n": r["name"], "business_type": "restaurant", "chain": CHAIN, "store_category": "牛丼",
              "base_item_id": base, "variant": r["size"], "vo": order.get(base, 0), "source_type": "pdf", "fetched_at": label or ts,
              "g": genre(r["name"]), "y": y,
              "k": r["k"], "p": r["p"], "f": r["f"], "c": r["c"], "r": [], "d": "",
              "url": menu["url"] if menu else MENU_TOP}
        it["tags"] = qualify(it)
        items[key] = it
        order[base] = order.get(base, 0) + 1
    return items, sorted(not_on_menu)

def update(prev_items, sources, get, get_file, delay, ts, qualify, tmpdir):
    """前回の商品（このチェーンの分）を受け取り、今回の商品と報告を返す。"""
    rep = {"listed": 0, "added": 0, "checked": 0, "ended": 0, "failed": 0}
    path = f"{tmpdir}/sukiya_nutrition.pdf"
    if not get_file(PDF_URL, path, delay):
        rep["failed"] += 1
        rep["warning"] = "栄養成分PDFを取得できなかったため、前回のデータのままにしました"
        return prev_items, rep
    sha = hashlib.sha256(open(path, "rb").read()).hexdigest()
    rows, label = parse_pdf(path)
    rep["checked"] = len(rows)
    if len(rows) < 100:
        rep["warning"] = f"PDFから {len(rows)} 行しか読めなかったため、前回のデータのままにしました"
        rep["failed"] += 1
        return prev_items, rep
    menus = list_menu(get, delay)
    if len(menus) < 50:
        rep["warning"] = f"メニューページが {len(menus)} 件しか読めなかったため、前回のデータのままにしました"
        rep["failed"] += 1
        return prev_items, rep
    new, not_on_menu = build(rows, menus, label, ts, qualify)
    rep["not_on_menu"] = not_on_menu
    out = {}
    for k, it in new.items():
        old = prev_items.get(k)
        it["first"] = old.get("first", ts) if old else ts
        it["last"] = ts
        it["end"] = False
        if not old:
            rep["added"] += 1
        out[k] = it
    for k, it in prev_items.items():
        if k not in out:
            it = dict(it)
            if not it.get("end"):
                it["end"] = True
                rep["ended"] += 1
            out[k] = it
    rep["listed"] = len(new)
    rep["menu_pages"] = len(menus)
    rep["no_price"] = sum(1 for it in new.values() if not it.get("y"))
    sources[CHAIN] = {"url": PDF_URL, "sha256": sha, "updated_label": label, "checked": ts}
    return out, rep
