"""マクドナルドのメニューを取得する

- 栄養成分: 公式の「栄養成分 一覧表」（1ページ。商品名から各商品ページへのリンクがある）
- 価格: 各商品ページの税込価格（「¥220～」の最低価格。サイズ別の価格もここにある）
セット・ハッピーセットは中身が自由に選べて決まった値がないため載せない。写真・説明文は取らない。
"""
import html, re, unicodedata
import pdfchain
from pdfchain import norm

CHAIN = "mcdonalds"
STORE_CATEGORY = "ハンバーガー"
BASE = "https://www.mcdonalds.co.jp"
NUTRITION = BASE + "/quality/allergy_Nutrition/nutrient/"
MIN_ROWS = 100  # これより少なければ読み取り失敗とみなし、前回のデータを残す

# それだけでは食べないもの（ソース・シロップ・砂糖・ドレッシングなど）と、店内用と同じ値の持ち帰り用は載せない
EXCLUDE = re.compile(r"ソース$|シロップ|シュガー|コーヒーフレッシュ|ガムシロップ|ドレッシング|ケチャップ|バターパット|リキッドレモン"
                     r"|^ミルク$|ホイップクリーム|エクストラショット|テイクアウト用|^りんご&クリーム$|シーズニング$")
SIZE = re.compile(r"^(.+?)\s*\((S|M|L|ジャンボ)\)$")
PIECES = re.compile(r"^(チキンマックナゲット®?)\s*(\d+ピース)$")
KIND = {"バーガー": "bento", "サイド": None, "ドリンク": "drink", "バリスタ": None}  # バリスタ＝マックカフェ

def _t(x):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", html.unescape(re.sub(r"<[^>]+>", "", x)))).strip()

def parse_nutrition(s):
    """[(区分, 商品名, 商品ページのURL, kcal, P, F, C)]"""
    out = []
    for kind, tr in re.findall(r"(?s)<tr data-kind='([^']*)'[^>]*>(.*?)</tr>", s):
        a = re.search(r"href='(/products/\d+/)'[^>]*>(.*?)</a>", tr)
        tds = [_t(x) for x in re.findall(r"(?s)<td[^>]*>(.*?)</td>", tr)]
        if not a or len(tds) < 6:
            continue
        v = tds[1:6]  # エネルギー, たんぱく質, 脂質, 飽和脂肪酸, 炭水化物
        if not all(re.fullmatch(r"\d+(\.\d+)?", x) for x in v):
            continue
        out.append((kind, _t(a.group(2)), BASE + a.group(1), round(float(v[0])), float(v[1]), float(v[2]), float(v[4])))
    return out

def read_prices(s):
    """商品ページの価格 {サイズ: 円}（サイズのない商品は {"": 円}）"""
    t = _t(re.sub(r"(?s)<script.*?</script>|<style.*?</style>", "", s).replace("<", " <"))
    i = t.find("今すぐ注文")
    t = t[:i] if i > 0 else t
    out = {}
    for size, yen in re.findall(r"(S|M|L|ジャンボ)サイズ ¥ ?([\d,]+)", t):
        out.setdefault(size, int(yen.replace(",", "")))
    if not out:
        m = re.search(r"単品 ¥ ?([\d,]+)", t) or re.search(r"¥ ?([\d,]+)", t)
        if m:
            out[""] = int(m.group(1).replace(",", ""))
    return out

def genre(kind, name):
    if KIND.get(kind):
        return KIND[kind]
    if re.search(r"ラテ|コーヒー|ティー|アメリカーノ|カプチーノ|エスプレッソ|モカ|チョコレート|スムージー|フラッペ", name) and kind == "バリスタ" and "ケーキ" not in name:
        return "drink"
    if re.search(r"パイ|フルーリー|ソフト|ケーキ|マカロン|スコーン|パンケーキ|ホットケーキ", name):
        return "sweet"
    if "サラダ" in name or "えだまめ" in name:
        return "salad"
    return "chicken"  # ナゲット・ポテトなどのサイド

def update(prev_items, sources, get, get_file, delay, ts, qualify, tmpdir):
    rep = {"listed": 0, "added": 0, "checked": 0, "ended": 0, "failed": 0}
    rows = parse_nutrition(get(NUTRITION, delay) or "")
    rep["checked"] = len(rows)
    if len(rows) < MIN_ROWS:
        rep["failed"] += 1
        rep["warning"] = f"栄養成分の一覧から {len(rows)} 行しか読めなかったため、前回のデータのままにしました"
        return prev_items, rep
    pages, new, order = {}, {}, {}
    def prices(url):
        if url not in pages:
            pages[url] = read_prices(get(url, delay) or "")
        return pages[url]
    base_pages = {}  # メニューごとに読んだ商品ページ（サイズの価格が別のページに分かれていることがある）
    def split(kind, name):
        m = SIZE.match(name) or PIECES.match(name)
        return (m.group(1), m.group(2)) if m else (name, "")
    drinks = {split(kd, n)[0] for kd, n, *_ in rows if kd != "バリスタ"}
    for kind, name, url, k, p, f, c in rows:
        if EXCLUDE.search(name):
            continue
        base_name, size = split(kind, name)
        if kind == "バリスタ" and base_name in drinks:
            base_name += "(マックカフェ)"  # 通常のドリンクと同じ名前のマックカフェの商品は別のメニューにする
        base = f"{CHAIN}:{norm(base_name)}"
        key = base + (f":{norm(size)}" if size else "")
        if key in new:
            continue
        if size in ("S", "M", "L", "ジャンボ"):
            # サイズ別の価格は、同じメニューの別サイズのページに並んでいることが多いので、まずそちらを見る
            seen = base_pages.setdefault(base, [])
            y = next((pages[u][size] for u in seen if size in pages[u]), 0)
            if not y and url not in seen:
                seen.append(url)
                y = prices(url).get(size, 0)
        else:
            pr = prices(url)
            y = pr.get("") or (next(iter(pr.values())) if len(pr) == 1 else 0)
        it = {"id": key, "n": base_name, "business_type": "restaurant", "chain": CHAIN, "store_category": STORE_CATEGORY,
              "base_item_id": base, "variant": size, "vo": 0, "source_type": "html", "fetched_at": ts,
              "g": genre(kind, base_name), "y": y, "k": k, "p": p, "f": f, "c": c, "r": [], "d": "", "url": url}
        new[key] = it
    # 商品ページに価格のないもの（広島県などの地域限定の商品）は載せない
    rep["no_price_skipped"] = [it["n"] + (f"（{it['variant']}）" if it["variant"] else "") for it in new.values() if not it["y"]]
    new = {k: it for k, it in new.items() if it["y"]}
    # サイズの並び（S→M→L→ジャンボ、ナゲットはピース数の少ない順）
    rank = {"S": 0, "M": 1, "L": 2, "ジャンボ": 3}
    for it in new.values():
        v = it["variant"]
        it["vo"] = rank.get(v, int(re.sub(r"\D", "", v) or 0))
        it["tags"] = qualify(it)
    out = pdfchain.merge(new, prev_items, ts, rep)
    rep["menu_pages"] = 1 + len(pages)
    sources[CHAIN] = {"url": NUTRITION, "updated_label": ts[:10], "checked": ts}
    return out, rep
