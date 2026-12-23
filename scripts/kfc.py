"""ケンタッキーのメニューを取得する

- 栄養成分: data/kfc_nutrition.json（公式の栄養成分表PDFを scripts/kfc_pdf.py で変換したもの）
  PDFは robots.txt で自動取得が禁止された /api/ の下にあるため、定期更新では取りに行かない。
- 価格: 公式のメニューページ（/menu）に埋め込まれたメニュー一覧（商品コード・名前・税込価格）
セット・パック・バーレルは決まった1品の値がないため載せない。PDFにない商品、価格のない商品も載せない。
"""
import json, os, re, unicodedata
import pdfchain
from pdfchain import norm

CHAIN = "kfc"
STORE_CATEGORY = "フライドチキン"
BASE = "https://www.kfc.co.jp"
MENU = BASE + "/menu"
NUTRITION_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "kfc_nutrition.json")
MIN_MENUS = 30  # これより少なければ読み取り失敗とみなし、前回のデータを残す

# メニューの名前 → 栄養成分表の名前（＋ソースなど一緒に付いてくるもの）
ALIAS = {
    "ポテトS": ("フライドポテト", "S"), "ポテトL": ("フライドポテト", "L"), "ポテトBOX": ("フライドポテト", "BOX"),
    "コールスローS": ("コールスロー", "S"), "コールスローM": ("コールスロー", "M"),
    "ガリマヨ厚切りベーコンチキンバーガー": ("背徳バーガーズ ガリマヨ厚切りベーコンチキンバーガー", ""),
    "マッケンチーズチキンバーガー": ("背徳バーガーズ マッケンチーズチキンバーガー", ""),
    "スモークチキンハーフ スタンダード": ("スモークチキン スタンダード", ""),
    "スモークチキンハーフ パストラミ": ("スモークチキン パストラミ", ""),
}
WITH = {"五穀味鶏胸肉ロースト ホワイトソース付き": ("五穀味鶏 胸肉ロースト", "(ホワイトソース)")}
# 栄養成分表でサイズ別になっているドリンク（価格はメニューの「Sドリンク」「Mドリンク」「Lドリンク」）
DRINK_PRICE = {"S": "Sドリンク", "M": "Mドリンク", "L": "Lドリンク"}
NOTE = "栄養成分は公式の栄養成分表（PDF）の値で、新しい表が出るまで更新されません。価格は公式サイトのメニューの税込価格です（一部店舗では価格が異なります）。セット・パックは載せていません。"
SIZE_RANK = {"S": 0, "M": 1, "L": 2, "BOX": 3}

def _n(x):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", x)).strip()

def read_menu(s):
    """[(商品コード, 名前, 税込価格)]（同じ商品が複数のカテゴリに出てくるので重複は除く）"""
    s = s.replace('\\"', '"')
    out, seen = [], set()
    for cd, name, price in re.findall(r'"menuCd":"(\w+)","menuName":"([^"]+)".*?"price":(\d+)', s):
        if cd not in seen:
            seen.add(cd)
            out.append((cd, _n(name), int(price)))
    return out

def genre(name):
    if re.search(r"バーガー|ツイスター", name):
        return "bento"
    if re.search(r"コーラ|エール|ソーダ|オレンジ|レモネード|茶|ティー|コーヒー", name):
        return "drink"
    if "コールスロー" in name:
        return "salad"
    if "ビスケット" in name:
        return "rice"
    if re.search(r"パイ$|ケーキ", name) and "ポットパイ" not in name:
        return "sweet"
    return "chicken"

def update(prev_items, sources, get, get_file, delay, ts, qualify, tmpdir):
    rep = {"listed": 0, "added": 0, "checked": 0, "ended": 0, "failed": 0}
    nut = json.load(open(NUTRITION_FILE, encoding="utf-8"))
    table = {}
    for i in nut["items"]:
        name, size = _n(i["n"]), i["size"]
        m = re.match(r"^(.*[^\sA-Za-z])([SML])$", name)
        if m and not size:
            name, size = m.group(1), m.group(2)  # 「コールスローS」
        table[(norm(name), size)] = dict(i, n=name)
    menus = read_menu(get(MENU, delay) or "")
    rep["checked"] = len(menus)
    if len(menus) < MIN_MENUS:
        rep["failed"] += 1
        rep["warning"] = f"メニューページから {len(menus)} 品しか読めなかったため、前回のデータのままにしました"
        return prev_items, rep
    by_name = {name: (cd, y) for cd, name, y in menus}
    new, used = {}, set()

    def add(base_name, size, row, y, cd, extra=None):
        k, p, f, c = row["k"], row["p"], row["f"], row["c"]
        if extra:
            k, p, f, c = k + extra["k"], p + extra["p"], f + extra["f"], c + extra["c"]
        base = f"{CHAIN}:{norm(base_name)}"
        key = base + (f":{norm(size)}" if size else "")
        if key in new:
            return
        new[key] = {"id": key, "n": base_name, "business_type": "restaurant", "chain": CHAIN,
                    "store_category": STORE_CATEGORY, "base_item_id": base, "variant": size,
                    "vo": SIZE_RANK.get(size, 0), "source_type": "pdf+html", "fetched_at": ts,
                    "g": genre(base_name), "y": y, "k": round(k), "p": round(p, 1), "f": round(f, 1), "c": round(c, 1),
                    "r": [], "d": "", "url": f"{BASE}/menu/{cd}"}

    for cd, name, y in menus:
        if re.search(r"セット|パック|バーレル|BOX$", name) and name not in ALIAS:
            continue
        if name in WITH:
            a, b = WITH[name]
            row, extra = table.get((norm(a), "")), table.get((norm(b), ""))
            if row and extra:
                add(name, "", row, y, cd, extra)
                used |= {(norm(a), ""), (norm(b), "")}
            continue
        nm, size = ALIAS.get(name, (re.sub(r"\s*[1１]ピース$", "", name), ""))
        row = table.get((norm(nm), size))
        if row:
            add(nm if size else name.replace("１ピース", "").replace("1ピース", "").strip() or nm, size, row, y, cd)
            used.add((norm(nm), size))
    for (n_, size), row in table.items():
        if size in DRINK_PRICE and DRINK_PRICE[size] in by_name:
            cd, y = by_name[DRINK_PRICE[size]]
            add(_n(row["n"]), size, row, y, cd)
            used.add((n_, size))
    rep["pdf_unmatched"] = [_n(r["n"]) + (f"（{s}）" if s else "") for (n_, s), r in table.items()
                            if (n_, s) not in used and not r["n"].startswith("(")]
    for it in new.values():
        it["tags"] = qualify(it)
    out = pdfchain.merge(new, prev_items, ts, rep)
    rep["menu_pages"] = 1
    from schema import CHAINS
    y, mo, d = nut["as_of"].split("-")
    CHAINS[CHAIN]["note"] = NOTE.replace("栄養成分表（PDF）", f"栄養成分表（PDF・{y}年{int(mo)}月{int(d)}日現在）")
    sources[CHAIN] = {"url": BASE + "/food-information", "updated_label": nut["as_of"], "checked": ts}
    return out, rep
