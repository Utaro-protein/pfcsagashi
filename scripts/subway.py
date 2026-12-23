"""サブウェイのメニューを取得する

- 栄養成分: 公式の栄養情報PDF（/documents/pdf/eiyo.pdf）。サンドイッチはレギュラー・おすすめのパン／ドレッシング／野菜の値
- 価格: メニューのカテゴリページ（税込）。「¥270～」のようにサイズ別の価格が一覧にないものは商品ページを読む
名前の付け合わせは、一覧に出ているカロリーとPDFのカロリーが一致するものだけにする（違えば載せずに報告）。
フットロングはPDFに値がないので載せない。セット・パーティトレイ・トッピング単体も載せない。
"""
import html, os, re, unicodedata
import pdfchain
from pdfchain import norm

CHAIN = "subway"
STORE_CATEGORY = "サンドイッチ"
BASE = "https://subway.co.jp"
PDF = BASE + "/documents/pdf/eiyo.pdf"
CATEGORIES = {"sandwich": "sandwich", "salad": "salad", "sidemenu": "side", "drink": "drink", "snacksand": "sweets"}
MIN_ROWS = 60
# PDFの見出し → 区分（載せない見出しは None）
SECTIONS = {"サンドイッチ": "sandwich", "サラダ": "salad", "サイドメニュー": "side", "スイーツサンド": "sweets",
            "クッキー": "side", "コールドドリンク": "drink", "ホットドリンク": "drink", "フロートドリンク": "drink"}
SIZE_RANK = {"": 0, "S": 0, "M": 1, "L": 2}
ALIAS = {"アイスカフェラテ": "アイスカフェオレ", "オレンジジュース100%": "オレンジジュース", "あんこマスカルポーネプレーン": "あんこマスカルポーネ"}

def _n(x):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", html.unescape(x or ""))).strip()

def key(name):
    """名前の表記ゆれ（＆・／・空白・かっこ・B.M.T）をそろえる"""
    k = re.sub(r"[\s&＆・/／()（）.]", "", _n(name))
    return ALIAS.get(k, k)

def parse_pdf(text):
    """{(区分, 名前のキー, サイズ): (名前, kcal, P, F, C)}"""
    out, sec = {}, None
    for line in text.splitlines():
        line = _n(line)
        m = re.match(r"^【(.+?)】", line)
        if m:
            sec = SECTIONS.get(m.group(1))
            continue
        m = re.match(r"^(\S.*?)\s+(\d+(?:\.\d+)?)\s+(\d+(?:\.\d+)?)\s+(\d+(?:\.\d+)?)\s+(\d+(?:\.\d+)?)\s+\d", line)
        if not m or not sec:
            continue
        name, size = m.group(1), ""
        s = re.search(r"\s*\((S|M|L)\)$", name)
        if s:
            name, size = name[:s.start()], s.group(1)
        k, p, f, c = map(float, m.group(2, 3, 4, 5))
        out.setdefault((sec, key(name), size), (name, k, p, f, c))
    return out

def parse_category(s):
    """[(名前, 商品ページのURL, {サイズ: 円}, 一覧のkcal, 価格に「～」があるか)]"""
    out = []
    for card in re.findall(r'(?s)<div class="card" data-href="(/menu/[^"]+)">(.*?)</li>', s):
        href, b = card
        nm = re.search(r'(?s)<h2 class="name">(.*?)</h2>', b)
        if not nm:
            continue
        prices, tilde = {}, False
        for label, yen in re.findall(r'(?s)<dt class="label">(.*?)</dt>\s*<dd class="price">(.*?)</dd>', b):
            label, yen = _n(re.sub(r"<[^>]+>", "", label)), _n(re.sub(r"<[^>]+>", "", yen))
            tilde |= "~" in yen
            m = re.search(r"([\d,]+)", yen)
            sz = re.sub(r"[()]", "", label)
            if m and "セット" not in sz:
                prices["" if sz in ("レギュラー", "単品") else sz] = int(m.group(1).replace(",", ""))
        if not prices:
            m = re.search(r'(?s)<div class="prices">.*?([\d,]+)\s*(~?)', _n(re.sub(r"<(?!div)[^>]+>", " ", b)))
            if m:
                prices[""] = int(m.group(1).replace(",", ""))
                tilde = bool(m.group(2))
        kc = re.search(r"<li>(\d+)kcal</li>", b)
        out.append((_n(re.sub(r"<[^>]+>", "", nm.group(1))), BASE + href, prices, int(kc.group(1)) if kc else None, tilde))
    return out

def parse_item(s):
    """商品ページのサイズ別価格 {サイズ: 円}"""
    out = {}
    for label, yen in re.findall(r'(?s)<p class="label">(.*?)</p>\s*<p class="price">.*?<span class="number">([\d,]+)</span>', s):
        sz = re.sub(r"[()]", "", _n(label))
        if "セット" not in sz:
            out["" if sz in ("レギュラー", "単品") else sz] = int(yen.replace(",", ""))
    return out

GENRE = {"sandwich": "rice", "salad": "salad", "drink": "drink", "sweets": "sweet"}

def genre(cat, name):
    if cat == "side":
        if re.search(r"スープ", name):
            return "salad"
        if re.search(r"チョコチップ|マカダミア", name):
            return "sweet"
        return "chicken"
    return GENRE[cat]

def update(prev_items, sources, get, get_file, delay, ts, qualify, tmpdir):
    rep = {"listed": 0, "added": 0, "checked": 0, "ended": 0, "failed": 0}
    path = os.path.join(tmpdir, "subway_eiyo.pdf")
    rows = {}
    if get_file(PDF, path, delay):
        import pdfplumber
        with pdfplumber.open(path) as pdf:
            text = "\n".join(page.extract_text() or "" for page in pdf.pages)
        rows = parse_pdf(text)
        m = re.search(r"(\d{4})年(\d{1,2})月(\d{1,2})日更新", unicodedata.normalize("NFKC", text))
        label = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else ts[:10]
    if len(rows) < MIN_ROWS:
        rep["failed"] += 1
        rep["warning"] = f"栄養情報PDFから {len(rows)} 行しか読めなかったため、前回のデータのままにしました"
        return prev_items, rep
    new, unmatched, pages = {}, [], 0
    for slug, cat in CATEGORIES.items():
        for name, url, prices, kc, tilde in parse_category(get(f"{BASE}/menu/category/{slug}/", delay) or ""):
            rep["checked"] += 1
            if re.search(r"セット", name):
                continue
            if tilde or not prices:
                prices = parse_item(get(url, delay) or "") or prices
                pages += 1
            nm = re.sub(r"[／/]", " ", name)
            if cat == "side" and re.search(r"チョコチップ$|マカダミア$", nm):
                nm += "クッキー"
            for size, y in prices.items():
                if size == "フットロング":
                    continue
                row = rows.get((cat, key(nm), size)) or rows.get((cat, key(name), size))
                if not row:
                    unmatched.append(name + (f"（{size}）" if size else ""))
                    continue
                _, k, p, f, c = row
                if kc is not None and size in ("", "S") and abs(k - kc) > 1:
                    unmatched.append(f"{name}（一覧 {kc}kcal・PDF {k:g}kcal）")
                    continue
                base = f"{CHAIN}:{cat}:{key(name)}"
                k_ = base + (f":{size}" if size else "")
                new[k_] = {"id": k_, "n": nm, "business_type": "restaurant", "chain": CHAIN,
                           "store_category": STORE_CATEGORY, "base_item_id": base, "variant": size,
                           "vo": SIZE_RANK.get(size, 0), "source_type": "pdf+html", "fetched_at": ts,
                           "g": genre(cat, name), "y": y, "k": round(k), "p": p, "f": f, "c": c,
                           "r": [], "d": "", "url": url}
    rep["unmatched"] = unmatched
    if len(new) < 30:
        rep["failed"] += 1
        rep["warning"] = f"メニューと栄養情報を {len(new)} 品しか付け合わせられなかったため、前回のデータのままにしました"
        return prev_items, rep
    # サンドイッチとサラダは同じ名前なので、サラダには「サラダ」と付ける
    for it in new.values():
        if it["base_item_id"].startswith(f"{CHAIN}:salad:") and not it["n"].endswith("サラダ"):
            it["n"] += "サラダ"
        it["tags"] = qualify(it)
    out = pdfchain.merge(new, prev_items, ts, rep)
    rep["menu_pages"] = len(CATEGORIES) + pages
    sources[CHAIN] = {"url": PDF, "updated_label": label, "checked": ts}
    return out, rep
