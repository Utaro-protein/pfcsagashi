"""松屋のメニューを取得する

松屋は商品ページごとに、サイズ別の価格（税込）と栄養成分が書かれているので、PDFは使わずページだけを読む。
- 栄養成分: 商品ページの「栄養成分」（定食・牛めしなどは、店内でつく みそ汁 を含んだ値）
- 価格: 同じページの価格（税込）
写真・説明文は取らない。共通の処理（ジャンル分け・前回との突き合わせ）は pdfchain.py を使う。
"""
import html, re, unicodedata
import pdfchain
from pdfchain import norm, norm_size

CHAIN = "matsuya"
STORE_CATEGORY = "牛めし・定食"
BASE = "https://www.matsuyafoods.co.jp"
MENU_TOP = BASE + "/matsuya/menu/"
MIN_MENUS = 40  # これより少なければ読み取り失敗とみなし、前回のデータを残す

# それだけでは食べない調味料・トッピングは載せない（名前に含まれていたら除く）
# ＜選べるサイド＞などはセットの中の選択肢で、単品と同じ値なので重ねて載せない。お酒と、何人分もまとめたセットも載せない
EXCLUDE = re.compile(r"ドレッシング|ソース$|ふりかけ|紅しょうが|七味|ガリ|ごまだれ|^追加|^大盛券|マヨネーズ|^青ネギ$|^鬼おろし$|^たっぷりチーズ$"
                     r"|＜選べる|<選べる|ビール|サワー|ジョッキ|ハイボール|酒|\d個セット$")

def genre(name):
    n = norm(name)
    if re.search(r"ティー|茶|マミー|コーラ|ジュース", n) and "セット" not in n:
        return "drink"
    if re.search(r"ゼリー", n):
        return "sweet"
    if re.search(r"みそ汁|豚汁", n) and "定食" not in n:
        return "salad"
    if re.search(r"牛めし|丼|カレ|定食|セット|チゲ", n):
        return "bento"
    return pdfchain.genre(name)

def _text(x):
    return unicodedata.normalize("NFKC", re.sub(r"\s+", "", html.unescape(re.sub(r"<[^>]+>", "", x))))

def _g(t, label):
    m = re.search(label + r"/([\d.]+)", t)
    return float(m.group(1)) if m else None

def read_item(s):
    """商品ページから (名前, [(サイズ, 円)], [(サイズ, kcal, P, F, C)], みそ汁込みか) を取り出す"""
    m = re.search(r'<h1 class="ttl">(.*?)</h1>', s, re.S)
    if not m:
        return None
    name = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", m.group(1)))).strip()
    prices = []
    pm = re.search(r'(?s)<ul class="ul-text">(.*?)</ul>', s)
    if pm:
        for th, yen in re.findall(r'(?s)(?:<p class="th">(.*?)</p>\s*)?<p class="td"><span class="clr">([\d,]+)</span>', pm.group(1)):
            prices.append((_text(th), int(yen.replace(",", ""))))
    nut = []
    nm = re.search(r'(?s)<div class="nourishment">(.*?)</div>', s)
    if nm:
        for li in re.findall(r"(?s)<li>(.*?)</li>", nm.group(1)):
            hm = re.search(r'(?s)<h3 class="txt">(.*?)</h3>', li)
            t = _text(li)
            k, p, f, c = _g(t, "カロリー"), _g(t, "たんぱく質"), _g(t, "脂質"), _g(t, "炭水化物")
            if None in (k, p, f, c):
                continue
            nut.append((_text(hm.group(1)) if hm else "", round(k), p, f, c))
    miso = "みそ汁も含まれて" in s
    return name, prices, nut, miso

def size_key(size):
    t = norm_size(size)
    t = re.sub(r"^あたま", "アタマの", t)
    return t

def list_pages(get, delay):
    top = get(MENU_TOP, delay)
    if not top:
        return []
    cats = sorted(set(re.findall(r'href="(/matsuya/menu/[a-z0-9_]+/index\.html)"', top)))
    pages = []
    for cat in cats:
        s = get(BASE + cat, delay)
        if not s:
            continue
        for u in re.findall(r'href="https://www\.matsuyafoods\.co\.jp/menu/\.\./(matsuya/menu/[a-z0-9_]+/[A-Za-z0-9_]+\.html)"', s):
            u = BASE + "/" + u
            if u not in pages:
                pages.append(u)
    return pages

def update(prev_items, sources, get, get_file, delay, ts, qualify, tmpdir):
    rep = {"listed": 0, "added": 0, "checked": 0, "ended": 0, "failed": 0}
    pages = list_pages(get, delay)
    new, seen, no_nut = {}, set(), []
    for u in pages:
        s = get(u, delay)
        if not s:
            continue
        r = read_item(s)
        if not r:
            continue
        name, prices, nut, miso = r
        base = f"{CHAIN}:{norm(name)}"
        if base in seen:
            continue  # 同じ商品が別のカテゴリーにも載っている
        seen.add(base)
        rep["checked"] += 1
        if EXCLUDE.search(norm(name)):
            continue
        if not nut:
            no_nut.append(name)
            continue
        # 名前のない値が2つ以上あるページ（何の違いか書かれていない）は、最初のものだけ使う
        nut = [x for i, x in enumerate(nut) if x[0] or not any(not y[0] for y in nut[:i])]
        pr = {size_key(a): y for a, y in prices}
        for vo, (size, k, p, f, c) in enumerate(nut):
            if len(nut) == 1:
                size = ""
            elif not size:
                size = "通常"  # 「ダブル」「単品」などと並ぶ、名前のないふつうのサイズ
            key = base + (f":{size}" if size else "")
            if key in new:
                continue
            y = pr.get(size_key("" if size == "通常" else size)) or (prices[0][1] if len(prices) == 1 else 0)
            it = {"id": key, "n": name, "business_type": "restaurant", "chain": CHAIN, "store_category": STORE_CATEGORY,
                  "base_item_id": base, "variant": size, "vo": vo, "source_type": "html", "fetched_at": ts,
                  "g": genre(name), "y": y, "k": k, "p": p, "f": f, "c": c, "r": [],
                  "d": "", "url": u}  # みそ汁込みのことは、チェーンの注意書きに書く
            it["tags"] = qualify(it)
            new[key] = it
    rep["menu_pages"] = len(seen)
    rep["no_nutrition"] = no_nut
    if len(seen) < MIN_MENUS:
        rep["warning"] = f"商品ページが {len(seen)} 件しか読めなかったため、前回のデータのままにしました"
        rep["failed"] += 1
        return prev_items, rep
    out = pdfchain.merge(new, prev_items, ts, rep)
    sources[CHAIN] = {"url": MENU_TOP, "updated_label": ts[:10], "checked": ts}
    return out, rep
