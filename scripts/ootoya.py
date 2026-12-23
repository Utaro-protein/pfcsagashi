"""大戸屋のメニューを取得する

大戸屋はメニューと価格が店舗ごとに違うので、基準の店舗を1つ決めて、その店舗の公式ページを読む。
- 栄養成分: 店舗の「栄養成分情報」の一覧表（1ページ）。炭水化物は 糖質＋食物繊維。定食は白ご飯の場合の値
- 価格: 同じ店舗のメニュー一覧（税込）
持ち帰り用の「弁当」は載せない。写真・説明文は取らない。
"""
import html, re, unicodedata
import pdfchain
from pdfchain import norm

CHAIN = "ootoya"
STORE_CATEGORY = "定食"
BASE = "https://www.ootoya.com"
STORE = "27186"  # 基準の店舗（大戸屋ごはん処 池袋東口店）。変えるときは schema.py の注意書きも直す
NUTRITION = f"{BASE}/menu_list/info/nutrition/{STORE}"
MENU = f"{BASE}/menu_list/index/{STORE}"
MIN_ROWS, MIN_MENUS = 60, 60  # これより少なければ読み取り失敗とみなし、前回のデータを残す

TABS = {"定食": "bento", "サイド": None, "麺セット": "bento", "キッズ・デザート": None}  # 「弁当」のタブは読まない
# それだけでは食べないもの・定食の小鉢の変更用の行は載せない
EXCLUDE = re.compile(r"^<変更>|^〈変更〉|^大戸屋節$")
# 同じメニューのサイズ違いとしてまとめるもの（名前 → (メニュー名, サイズ)）
SIZE = [(re.compile(r"^〈おかず増量〉(.+)$"), lambda m: (m.group(1), "おかず増量")),
        (re.compile(r"^(ご飯|五穀ご飯) (.+)$"), lambda m: (m.group(1), m.group(2)))]

def _t(x):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", x))).strip()

def parse_nutrition(s):
    """一覧表から [(タブ名, 商品名, kcal, P, F, C)] を返す"""
    tabs = dict(re.findall(r'aria-controls="(tabpanel\d+)"[^>]*>\s*([^<]+?)\s*<', s))
    out = []
    for pid, body in re.findall(r'(?s)id="(tabpanel\d+)"(.*?)(?=id="tabpanel\d+"|$)', s):
        tab = tabs.get(pid, "")
        if tab not in TABS:
            continue
        for tr in re.findall(r"(?s)<tr>(.*?)</tr>", body):
            th = re.search(r"(?s)<th>(.*?)</th>", tr)
            tds = [_t(x) for x in re.findall(r"(?s)<td>(.*?)</td>", tr)]
            if not th or len(tds) < 5:
                continue
            nums = [re.sub(r"\s*(kcal|g)$", "", x) for x in tds[:5]]
            if not all(re.fullmatch(r"\d+(\.\d+)?", x) for x in nums):
                continue
            k, p, f, sugar, fiber = (float(x) for x in nums)
            out.append((tab, _t(th.group(1)), round(k), p, f, round(sugar + fiber, 1)))
    return out

def parse_menu(s):
    """メニュー一覧から {照らし合わせ用の名前: (商品名, 円, URL)}（同じ名前は先に出た店内のほうを使う）"""
    out = {}
    for url, name, yen in re.findall(r'(?s)<a class="c-card-01" href="([^"]+)">.*?c-card-01__title">(.*?)</h3>\s*(?:<p class="c-card-01__price">([\d,]+))?', s):
        name = _t(name)
        out.setdefault(norm(name), (name, int(yen.replace(",", "")) if yen else 0, url))
    return out

def genre(tab, name):
    if TABS.get(tab):
        return TABS[tab]
    if name in ("ご飯", "五穀ご飯"):
        return "rice"
    if re.search(r"味噌汁|みそ汁|けんちん汁", name):
        return "salad"
    if tab == "キッズ・デザート":
        return "bento" if "お子様" in name else "sweet"
    return pdfchain.genre(name)

def build(rows, menu, ts, qualify):
    items, order, not_on_menu = {}, {}, []
    bases = {SIZE[0][0].match(n).group(1) for _, n, *_ in rows if SIZE[0][0].match(n)}  # おかず増量のあるメニュー
    for tab, name, k, p, f, c in rows:
        if EXCLUDE.search(name):
            continue
        m = menu.get(norm(name))
        if not m:
            not_on_menu.append(name)  # この店舗のメニュー一覧にないもの
            continue
        base_name, size = name, ""
        for rx, fn in SIZE:
            mm = rx.match(name)
            if mm:
                base_name, size = fn(mm)
                break
        if not size and name in bases:
            size = "通常"
        base = f"{CHAIN}:{norm(base_name)}"
        key = base + (f":{norm(size)}" if size else "")
        if key in items:
            continue
        it = {"id": key, "n": base_name, "business_type": "restaurant", "chain": CHAIN, "store_category": STORE_CATEGORY,
              "base_item_id": base, "variant": size, "vo": order.get(base, 0), "source_type": "html", "fetched_at": ts,
              "g": genre(tab, base_name), "y": m[1], "k": k, "p": p, "f": f, "c": c, "r": [], "d": "", "url": m[2]}
        it["tags"] = qualify(it)
        items[key] = it
        order[base] = order.get(base, 0) + 1
    # 「通常」のほうが後に出てきたときも、通常→おかず増量の順に並べる
    for it in items.values():
        if it["variant"] == "通常":
            it["vo"] = 0
        elif it["variant"] == "おかず増量":
            it["vo"] = 1
    return items, not_on_menu

def update(prev_items, sources, get, get_file, delay, ts, qualify, tmpdir):
    rep = {"listed": 0, "added": 0, "checked": 0, "ended": 0, "failed": 0}
    s = get(NUTRITION, delay)
    rows = parse_nutrition(s or "")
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
    new, not_on_menu = build(rows, menu, ts, qualify)
    rep["not_on_menu"] = not_on_menu
    out = pdfchain.merge(new, prev_items, ts, rep)
    rep["menu_pages"] = 2
    sources[CHAIN] = {"url": NUTRITION, "updated_label": ts[:10], "checked": ts}
    return out, rep
