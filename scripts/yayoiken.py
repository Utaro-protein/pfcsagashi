"""やよい軒のメニューを取得する

やよい軒はメニューと価格が都道府県ごとに違うので、基準の都道府県を1つ決めて、その公式ページを読む。
- 栄養成分: 都道府県ごとの「栄養成分」の一覧表（1ページ）。定食・朝食は 白米／もち麦ごはん普通盛／大盛 ごとの値
- 価格: 同じ都道府県のメニュー一覧（税込）
持ち帰り用の「おうち定食（テイクアウト）」は載せない。写真・説明文は取らない。
"""
import html, re, unicodedata
import pdfchain
from pdfchain import norm

CHAIN = "yayoiken"
STORE_CATEGORY = "定食"
BASE = "https://www.yayoiken.com"
AREA = "13"  # 基準の都道府県（13＝東京都）。変えるときは schema.py の注意書きも直す
NUTRITION = f"{BASE}/menu_list/info/{AREA}"
MENU = f"{BASE}/menu_list/index/{AREA}"
MIN_ROWS, MIN_MENUS = 80, 60  # これより少なければ読み取り失敗とみなし、前回のデータを残す

# それだけでは食べない調味料・ほかのメニュー用の小鉢は載せない
EXCLUDE = re.compile(r"タルタルソース|^【だし茶漬用】|^ウマだしねば$|^なめ茸$|^角切山椒昆布$")
GENRE = {"定食": "bento", "丼・麺・お子様メニュー": "bento", "朝食": "bento"}

def _t(x):
    t = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", x))).strip()
    return unicodedata.normalize("NFKC", t).replace("⻨", "麦")

def parse_nutrition(s):
    """一覧表から [(見出し, 商品名, サイズ, kcal, P, F, C)] を返す。名前は複数行にまたがる（rowspan）"""
    i = s.find('data-category="eiyo"')
    if i < 0:
        return [], ""
    seg = s[i:]
    j = seg.find('data-category="', 30)
    seg = seg[:j] if j > 0 else seg
    m = re.search(r"更新日：(\d{4})/(\d{1,2})/(\d{1,2})", seg)
    label = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else ""
    out = []
    for h2, body in re.findall(r"(?s)<h2>(.*?)</h2>(.*?)(?=<h2>|$)", seg):
        h2 = _t(h2)
        if "テイクアウト" in h2:
            continue
        name = None
        for tr in re.findall(r"(?s)<tr>(.*?)</tr>", body):
            cells = [_t(c) for c in re.findall(r"(?s)<t[hd][^>]*>(.*?)</t[hd]>", tr)]
            nums = [i for i, c in enumerate(cells) if re.fullmatch(r"\d+(\.\d+)?", c)]
            if len(nums) < 4:
                continue
            n0 = nums[0]
            head = cells[:n0]
            if len(head) == 2:
                name, size = head
            elif len(head) == 1:
                if re.search(r"白米|ごはん", head[0]) and name:
                    size = head[0]  # 前の行と同じメニューの、別のごはん
                else:
                    name, size = head[0], ""
            else:
                continue
            k, p, f, c = (float(x) for x in cells[n0:n0 + 4])
            out.append((h2, name, size, round(k), p, f, c))
    return out, label

def parse_menu(s):
    """メニュー一覧から {照らし合わせ用の名前: (商品名, 円, URL)}"""
    out = {}
    for url, name, yen in re.findall(r'(?s)<a href="(https://www\.yayoiken\.com/menu_list/view/\d+/\d+)"[^>]*>.*?__title">(.*?)</p>.*?__price">([\d,]+)</span>', s):
        name = _t(name)
        if "テイクアウト" in name:
            continue
        out.setdefault(norm(name), (name, int(yen.replace(",", "")), url))
    return out

def find(menu, name):
    n = norm(name)
    if n in menu:
        return menu[n]
    loose = re.sub(r"[（(].*?[）)]", "", n)
    for k, v in menu.items():
        if re.sub(r"[（(].*?[）)]", "", k) == loose and not re.search(r"[（(]", n):
            return v
    return None

def genre(h2, name):
    if h2 in GENRE:
        return GENRE[h2]
    if re.search(r"みそ汁|豚汁|貝汁|サラダ", name):
        return "salad"
    return pdfchain.genre(name)

def build(rows, menu, ts, qualify):
    items, order, not_on_menu = {}, {}, []
    for h2, name, size, k, p, f, c in rows:
        if EXCLUDE.search(name):
            continue
        m = find(menu, name)
        if not m:
            if name not in not_on_menu:
                not_on_menu.append(name)
            continue
        size = size.replace("もち麦ごはん", "もち麦")
        base = f"{CHAIN}:{norm(name)}"
        key = base + (f":{norm(size)}" if size else "")
        if key in items:
            continue
        it = {"id": key, "n": name, "business_type": "restaurant", "chain": CHAIN, "store_category": STORE_CATEGORY,
              "base_item_id": base, "variant": size, "vo": order.get(base, 0), "source_type": "html", "fetched_at": ts,
              "g": genre(h2, name), "y": m[1], "k": k, "p": p, "f": f, "c": c, "r": [], "d": "", "url": m[2]}
        it["tags"] = qualify(it)
        items[key] = it
        order[base] = order.get(base, 0) + 1
    return items, not_on_menu

def add_prices(items, get, delay):
    """もち麦ごはんに変えたときの追加料金を商品ページから読み、そのサイズの価格に足す（読めなければ価格なし）"""
    pages = {}
    for it in items.values():
        if not it["variant"].startswith("もち麦"):
            continue
        if it["url"] not in pages:
            t = _t(get(it["url"], delay) or "")
            pages[it["url"]] = {sz: int(y) for sz, y in re.findall(r"(普通盛|大盛)\s*プラス(\d+)円", t)}
        add = pages[it["url"]].get(it["variant"].replace("もち麦", ""))
        it["y"] = it["y"] + add if add is not None else 0
    return len(pages)

def update(prev_items, sources, get, get_file, delay, ts, qualify, tmpdir):
    rep = {"listed": 0, "added": 0, "checked": 0, "ended": 0, "failed": 0}
    rows, label = parse_nutrition(get(NUTRITION, delay) or "")
    rep["checked"] = len(rows)
    if len(rows) < MIN_ROWS:
        rep["failed"] += 1
        rep["warning"] = f"栄養成分の一覧から {len(rows)} 行しか読めなかったため、前回のデータのままにしました"
        return prev_items, rep
    menu = parse_menu(get(MENU, delay) or "")
    if len(menu) < MIN_MENUS:
        rep["failed"] += 1
        rep["warning"] = f"メニュー一覧が {len(menu)} 件しか読めなかったため、前回のデータのままにしました"
        return prev_items, rep
    new, not_on_menu = build(rows, menu, label or ts, qualify)
    pages = add_prices(new, get, delay)
    for it in new.values():
        it["tags"] = qualify(it)
    rep["not_on_menu"] = not_on_menu
    out = pdfchain.merge(new, prev_items, ts, rep)
    rep["menu_pages"] = 2 + pages
    sources[CHAIN] = {"url": NUTRITION, "updated_label": label, "checked": ts}
    return out, rep
