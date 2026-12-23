"""モスバーガーのメニューを取得する

公式サイトのメニュー画面が読み込んでいるカテゴリ別の一覧データ（/data/menu/menu_category/N.json）に、
税込価格（店内・持ち帰り同一）・栄養成分・サイズ別の価格と栄養成分がそろっている。写真・説明文は取らない。
セット・パック、ソース類、100gあたりの値しかない冷凍品は載せない。
"""
import json, re, unicodedata
import pdfchain
from pdfchain import norm

CHAIN = "mos"
STORE_CATEGORY = "ハンバーガー"
BASE = "https://www.mos.jp"
NAVI = BASE + "/data/menu/mst_navi.json"
CATEGORY = BASE + "/data/menu/menu_category/{}.json"
SKIP_CATEGORY = {"11", "32"}  # モスワイワイセット（セット）、低アレルゲンメニュー（専用の注文が必要）
MIN_ITEMS = 50
SIZE = {1: "S", 2: "M", 3: "L", 4: "プチ"}
SIZE_RANK = {"プチ": -1, "S": 0, "M": 1, "L": 2}
EXCLUDE = re.compile(r"セット|(?<!紙)パック|ソース$|^和風ドレッシング|ジャム$|ハラペーニョ|冷凍|【テイクアウト限定】")

def _n(x):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", x or "")).strip()

def nutrition(lst):
    v = {}
    for x in lst or []:
        m = re.match(r"([\d.]+)", x.get("quantity") or "")
        if m:
            v[x["name"]] = float(m.group(1))
    if all(k in v for k in ("エネルギー", "たんぱく質", "脂質", "炭水化物")):
        return v["エネルギー"], v["たんぱく質"], v["脂質"], v["炭水化物"]
    return None

def genre(cat, name):
    if cat == "9" or re.search(r"ケーキ|パンケーキ|おしるこ|シェイク", name):
        return "sweet" if "シェイク" not in name else "drink"
    if cat == "34" or re.search(r"ジンジャーエール|コーヒー|ティー|ジュース", name):
        return "salad" if re.search(r"スープ|ポタージュ|チャウダー", name) else "drink"
    if re.search(r"スープ|ポタージュ|チャウダー|サラダ", name):
        return "salad"
    if re.search(r"チキン$|ナゲット|ポテト|オニオンフライ|オニポテ", name) and cat == "7":
        return "chicken"
    if re.search(r"トースト", name):
        return "rice"
    return "bento"  # バーガー・ドッグ・菜摘・朝モス

def update(prev_items, sources, get, get_file, delay, ts, qualify, tmpdir):
    rep = {"listed": 0, "added": 0, "checked": 0, "ended": 0, "failed": 0}
    try:
        cats = [c["id"] for c in json.loads(get(NAVI, delay) or "[]")]
    except ValueError:
        cats = []
    new, seen = {}, set()
    # 限定メニュー（26）の商品は他のカテゴリにも出てくるので、ジャンルを決めやすい他のカテゴリから先に読む
    for cat in sorted(cats, key=lambda c: c == "26"):
        if cat in SKIP_CATEGORY:
            continue
        try:
            menus = json.loads(get(CATEGORY.format(cat), delay) or "[]")
        except ValueError:
            rep["failed"] += 1
            continue
        for m in menus:
            rep["checked"] += 1
            name = _n(m.get("name"))
            if m["id"] in seen or EXCLUDE.search(name):
                continue
            seen.add(m["id"])
            url = f"{BASE}/menu/detail/?menu_id={m['id']}&c_id={cat}"
            base = f"{CHAIN}:{m['id']}"
            rows = []
            if m.get("group"):
                for g in m["group"].values():
                    rows.append((SIZE.get(g.get("size"), ""), g.get("price"), nutrition(g.get("nutrition"))))
            else:
                rows.append(("", m.get("price"), nutrition(m.get("nutrition"))))
            for size, y, v in rows:
                if not v or not y:
                    continue
                key = base + (f":{norm(size)}" if size else "")
                k, p, f, c = v
                new[key] = {"id": key, "n": name, "business_type": "restaurant", "chain": CHAIN,
                            "store_category": STORE_CATEGORY, "base_item_id": base, "variant": size,
                            "vo": SIZE_RANK.get(size, 0), "source_type": "json", "fetched_at": ts,
                            "g": genre(cat, name), "y": int(y), "k": round(k), "p": p, "f": f, "c": c,
                            "r": [], "d": "", "url": url}
    if len(new) < MIN_ITEMS:
        rep["failed"] += 1
        rep["warning"] = f"メニューの一覧から {len(new)} 品しか読めなかったため、前回のデータのままにしました"
        return prev_items, rep
    for it in new.values():
        it["tags"] = qualify(it)
    out = pdfchain.merge(new, prev_items, ts, rep)
    rep["menu_pages"] = 1 + len(cats) - len(SKIP_CATEGORY)
    sources[CHAIN] = {"url": BASE + "/menu/nutrition/", "updated_label": ts[:10], "checked": ts}
    return out, rep
