"""栄養成分PDF＋公式メニューページで取り込む外食チェーンの共通処理

すき家・なか卯（どちらもゼンショーの「栄養成分一覧表」PDF）で使う。
チェーンごとの違い（PDFのURL、メニューページの読み方、除く行など）は、各チェーンのモジュール
（sukiya.py / nakau.py）に書き、ここの build() / update() に渡す。

- 栄養成分: PDFの表を読む
- 価格: 公式メニューページ（店内の価格）
- 公式メニューページに今載っていないメニューは載せない
- サイズ違いは同じ base_item_id にまとめ、variant にサイズを入れる
写真・説明文は取らない。
"""
import datetime, hashlib, re, unicodedata

def norm(name):
    """名前を照らし合わせ用にそろえる（全角半角・波ダッシュ・空白の違いをなくす）"""
    t = unicodedata.normalize("NFKC", name or "")
    t = re.sub(r"[～〜~]", "～", t)
    t = re.sub(r"\s+|単品|&", "", t)
    return re.sub(r"\(\)", "", t)  # 「牛小鉢(単品)」→「牛小鉢」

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

def genre(name):
    """メニュー名からジャンルを決める（サイトの G の分類）"""
    n = norm(name)
    if re.search(r"ジュース|コーラ|コカ・コーラ|ファンタ|カルピス|茶|コーヒー|ラテ|カフェオレ|ココア|シェイク", n) and "セット" not in n:
        return "drink"
    if re.search(r"ぷりん|プリン|ショコラ|カットりんご|アイス", n):
        return "sweet"
    if re.search(r"サラダ|みそ汁|とん汁$|肉すい|つけもの", n) and not re.search(r"お食事サラダ|定食|朝食", n):
        return "salad"
    if n in ("ごはん", "ライス"):
        return "rice"
    if re.search(r"丼|重|カレー|定食|朝食|鍋|Wセット|すきすきセット|らーめん|うどん|そば|牛$|お子様|お食事サラダ", n):
        return "bento"
    return "chicken"  # たまご・からあげ・小鉢・皿などのおかず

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

def find_menu(menus, name, alias):
    name = alias.get(name, name)
    n = norm(name)
    if n in menus:
        return menus[n]
    l = loose(name)
    for v in menus.values():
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

def build(cfg, rows, menus, label, ts, qualify):
    """PDFの行を schema 3 の商品にする。cfg はチェーンのモジュール。"""
    items, not_on_menu, order = {}, set(), {}  # order: メニューごとのサイズの数（PDFの並び順を vo に入れる）
    for r in rows:
        if r["name"] in cfg.EXCLUDE:
            continue
        base = f"{cfg.CHAIN}:{norm(r['name'])}"
        key = base + (f":{r['size']}" if r["size"] else "")
        if key in items:
            continue
        # メニュー名で探し、無ければ「名前＋サイズ」で探す（なか卯の「鶏から2個」のように、数ごとに別ページのもの）
        menu = find_menu(menus, r["name"], cfg.ALIAS) or (find_menu(menus, r["name"] + r["size"], cfg.ALIAS) if r["size"] else None)
        # 公式メニューページに今載っていないもの（季節限定の終了・お子様セットの単品など）は載せない
        if menus and not menu:
            not_on_menu.add(r["name"])
            continue
        y = price_for(menu, r["size"])
        # かっこ書きだけが違う別メニュー（たまご1個／2個など）のページに当たったときは、価格を使わない
        if menu:
            mine = {x for x in re.findall(r"[（(](.*?)[）)]", norm(cfg.ALIAS.get(r["name"], r["name"]))) if x}
            theirs = {x for x in re.findall(r"[（(](.*?)[）)]", norm(menu["name"])) if x}
            if any("除" not in x for x in mine - theirs):
                y = 0
        it = {"id": key, "n": r["name"], "business_type": "restaurant", "chain": cfg.CHAIN, "store_category": cfg.STORE_CATEGORY,
              "base_item_id": base, "variant": r["size"], "vo": order.get(base, 0), "source_type": "pdf", "fetched_at": label or ts,
              "g": genre(r["name"]), "y": y,
              "k": r["k"], "p": r["p"], "f": r["f"], "c": r["c"], "r": [], "d": "",
              "url": cfg.link(menu)}
        it["tags"] = qualify(it)
        items[key] = it
        order[base] = order.get(base, 0) + 1
    return items, sorted(not_on_menu)

def update(cfg, prev_items, sources, get, get_file, delay, ts, qualify, tmpdir):
    """前回の商品（このチェーンの分）を受け取り、今回の商品と報告を返す。"""
    rep = {"listed": 0, "added": 0, "checked": 0, "ended": 0, "failed": 0}
    path = f"{tmpdir}/{cfg.CHAIN}_nutrition.pdf"
    if not get_file(cfg.PDF_URL, path, delay):
        rep["failed"] += 1
        rep["warning"] = "栄養成分PDFを取得できなかったため、前回のデータのままにしました"
        return prev_items, rep
    sha = hashlib.sha256(open(path, "rb").read()).hexdigest()
    rows, label = getattr(cfg, "parse_pdf", parse_pdf)(path)  # PDFの形がちがうチェーンは自前の読み方を使う
    rep["checked"] = len(rows)
    if len(rows) < cfg.MIN_ROWS:
        rep["warning"] = f"PDFから {len(rows)} 行しか読めなかったため、前回のデータのままにしました"
        rep["failed"] += 1
        return prev_items, rep
    menus = cfg.list_menu(get, delay)
    if len(menus) < cfg.MIN_MENUS:
        rep["warning"] = f"メニューページが {len(menus)} 件しか読めなかったため、前回のデータのままにしました"
        rep["failed"] += 1
        return prev_items, rep
    new, not_on_menu = build(cfg, rows, menus, label, ts, qualify)
    rep["not_on_menu"] = not_on_menu
    out = merge(new, prev_items, ts, rep)
    rep["menu_pages"] = len(menus)
    sources[cfg.CHAIN] = {"url": cfg.PDF_URL, "sha256": sha, "updated_label": label, "checked": ts}
    return out, rep

def merge(new, prev_items, ts, rep):
    """今回の商品に初登場日などを付け、前回あって今回ないものは「販売終了」にする。"""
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
    rep["no_price"] = sum(1 for it in new.values() if not it.get("y"))
    return out
