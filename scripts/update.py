#!/usr/bin/env python3
"""PFCさがし 商品データ自動更新スクリプト

3社の公式サイトの商品一覧を読み、まだ確認していない商品だけ詳細ページを開いて
栄養成分を取り出し、条件（高たんぱく・低脂質・低カロリー）に合う商品を products.json に入れる。
一覧から消えた商品は「販売終了」にし、28日たったら削除する。

使い方:
  python3 update.py --data products.json [--delay 1.0] [--max-detail 1500] [--only sej,fam,law]

取得するのは商品名・価格・発売日・販売地域・栄養成分・公式URLだけ。写真や説明文は取らない。
毎回 robots.txt を確認し、禁止されたURLは取得しない。Crawl-delay があればそれに従う。
"""
import argparse, datetime, html, json, re, subprocess, sys, time, urllib.parse, urllib.robotparser
from schema import CHAINS, SITE_TO_CHAIN, SCHEMA, migrate
import sukiya, nakau, yoshinoya, matsuya, ootoya, yayoiken, mcdonalds, kfc, mos, subway, tempfile
RESTAURANTS = {"sukiya": sukiya, "nakau": nakau, "yoshinoya": yoshinoya, "matsuya": matsuya, "ootoya": ootoya, "yayoiken": yayoiken, "mcdonalds": mcdonalds, "kfc": kfc, "mos": mos, "subway": subway}  # 栄養成分PDF＋公式メニューページで取り込む外食チェーン

UA = "Mozilla/5.0 (compatible; PFCsagashi-updater/1.0; personal non-commercial)"
STORES = {"sej": "セブン-イレブン", "fam": "ファミリーマート", "law": "ローソン"}
KEEP_ENDED_DAYS = 28
KEEP_SKIP_DAYS = 90

# ---------- robots.txt ----------
# 更新のたびに各サイトの robots.txt を読み、禁止（Disallow）されたURLは取得しない。
# Crawl-delay の指定があれば、それより速くは取得しない。
ROBOT_TOKEN = "PFCsagashi-updater"  # robots.txt の User-agent と照らし合わせる名前
ROBOTS = {}     # host -> RobotFileParser（読めなかったときは None = そのサイトは今回取得しない）
ROBOT_LOG = {}  # host -> 結果（products.json と実行ログに残す）

def _curl(url):
    r = subprocess.run(["curl", "-sS", "-L", "--max-time", "40", "-A", UA, "-w", "\n%{http_code}", url],
                       capture_output=True)
    body, _, code = r.stdout.decode("utf-8", "ignore").rpartition("\n")
    return r.returncode, code, body

def robots_for(host):
    if host in ROBOTS:
        return ROBOTS[host]
    rc, code, body = 1, "", ""
    for attempt in range(3):
        rc, code, body = _curl(f"https://{host}/robots.txt")
        if rc == 0 and not code.startswith("5"):
            break
        time.sleep(3 * (attempt + 1))
    _last[0] = time.time()
    text = body.lstrip("\ufeff \r\n")
    rp = urllib.robotparser.RobotFileParser()
    if rc == 0 and code == "200" and not text.startswith("<"):
        rp.parse(text.splitlines())
        state = "あり"
    elif rc == 0 and (code.startswith("4") or code == "200"):
        rp.parse([])  # robots.txt が無い（404 など）＝ 制限なし
        state = "なし"
    else:
        rp = None     # サーバーエラー・接続できない ＝ 安全のため今回は取得しない
        state = "読めず（今回は取得しない）"
    cd = None
    if rp:
        cd = rp.crawl_delay(ROBOT_TOKEN)
        rr = rp.request_rate(ROBOT_TOKEN)
        if rr and rr.requests:
            cd = max(cd or 0, rr.seconds / rr.requests)
    ROBOTS[host] = rp
    ROBOT_LOG[host] = {"robots": state, "http": code, "crawl_delay": cd, "blocked": 0, "blocked_urls": []}
    print(f"  robots.txt {host}: {state}（HTTP {code}）" + (f" Crawl-delay {cd}秒" if cd else ""), flush=True)
    return rp

def allowed(url):
    host = urllib.parse.urlsplit(url).netloc
    rp = robots_for(host)
    ok = rp is not None and rp.can_fetch(ROBOT_TOKEN, url)
    if not ok:
        log = ROBOT_LOG[host]
        log["blocked"] += 1
        if len(log["blocked_urls"]) < 20:
            log["blocked_urls"].append(url)
        if rp is not None:
            print(f"  - robots.txt で禁止のため取得しません: {url}", flush=True)
    return ok

def get_file(url, path, delay):
    """PDFなどのファイルを path に保存する（robots.txt と取得間隔を守る）。成功したら True。"""
    if not allowed(url):
        return False
    cd = ROBOT_LOG[urllib.parse.urlsplit(url).netloc]["crawl_delay"]
    wait = max(delay, cd or 0) - (time.time() - _last[0])
    if wait > 0:
        time.sleep(wait)
    _last[0] = time.time()
    for attempt in range(3):
        r = subprocess.run(["curl", "-sS", "-L", "--max-time", "120", "-A", UA, "-o", path, "-w", "%{http_code}", url],
                           capture_output=True)
        code = r.stdout.decode().strip()
        if r.returncode == 0 and code == "200":
            return True
        time.sleep(3 * (attempt + 1))
    print(f"  ! 取得失敗 {url} (code={code})", file=sys.stderr)
    return False

def blocked_count(host_part):
    return sum(v["blocked"] for h, v in ROBOT_LOG.items() if host_part in h)

# ---------- 共通 ----------
_last = [0.0]
def get(url, delay):
    if not allowed(url):
        return None
    cd = ROBOT_LOG[urllib.parse.urlsplit(url).netloc]["crawl_delay"]
    delay = max(delay, cd or 0)
    wait = delay - (time.time() - _last[0])
    if wait > 0:
        time.sleep(wait)
    _last[0] = time.time()
    for attempt in range(3):
        rc, code, body = _curl(url)
        if rc == 0 and code == "200":
            return body
        if code == "404":
            return None
        time.sleep(3 * (attempt + 1))
    print(f"  ! 取得失敗 {url} (code={code})", file=sys.stderr)
    return None

def clean(s):
    s = re.sub(r"(?s)<(script|style)[^>]*>.*?</\1>", "", s)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()

def z2h(s):
    return s.translate(str.maketrans("０１２３４５６７８９．，", "0123456789.,"))

def num(s):
    try:
        return float(z2h(s).replace(",", ""))
    except Exception:
        return None

REG_STD = ["北海道", "東北", "関東", "甲信越", "北陸", "東海", "関西", "中国", "四国", "九州", "沖縄"]
REG_ALIAS = {"近畿": "関西", "甲信": "甲信越", "新潟": "甲信越", "長野": "甲信越", "山梨": "甲信越",
             "hokkaido": "北海道", "tohoku": "東北", "kanto": "関東", "koshinetsu": "甲信越", "tokai": "東海",
             "hokuriku": "北陸", "kansai": "関西", "kinki": "関西", "chugoku": "中国", "shikoku": "四国",
             "kyushu": "九州", "okinawa": "沖縄"}
# 都道府県 → サイトの11地域（セブンは都道府県単位で書くことがある）
PREF = {"北海道": "北海道",
        **{k: "東北" for k in ["青森", "岩手", "宮城", "秋田", "山形", "福島"]},
        **{k: "関東" for k in ["茨城", "栃木", "群馬", "埼玉", "千葉", "東京", "神奈川"]},
        **{k: "甲信越" for k in ["新潟", "山梨", "長野"]},
        **{k: "北陸" for k in ["富山", "石川", "福井"]},
        **{k: "東海" for k in ["岐阜", "静岡", "愛知", "三重"]},
        **{k: "関西" for k in ["滋賀", "京都", "大阪", "兵庫", "奈良", "和歌山"]},
        **{k: "中国" for k in ["鳥取", "島根", "岡山", "広島", "山口"]},
        **{k: "四国" for k in ["徳島", "香川", "愛媛", "高知"]},
        **{k: "九州" for k in ["福岡", "佐賀", "長崎", "熊本", "大分", "宮崎", "鹿児島"]},
        "沖縄": "沖縄"}
# ローソンの地域名（中部・中四国はまとめた呼び方）
REG_GROUP = {"中部": ["甲信越", "北陸", "東海"], "中四国": ["中国", "四国"], "中国四国": ["中国", "四国"]}

def reg_token(t):
    """1つの地域名・都道府県名を、サイトの地域のリストにする。分からなければ []。"""
    t = t.strip()
    if t == "chugoku_shikoku":
        return ["中国", "四国"]
    t = REG_ALIAS.get(t, t)
    t = re.sub(r"(地方|地域|地区|エリア)$", "", t)
    t = REG_ALIAS.get(t, t)
    if t in REG_GROUP:
        return REG_GROUP[t]
    if t in REG_STD:
        return [t]
    m = re.fullmatch(r"(.+?)(都|府|県)", t)
    if m and m.group(1) in PREF:
        return [PREF[m.group(1)]]
    return [PREF[t]] if t in PREF else []

def regions(text_or_list):
    toks = text_or_list if isinstance(text_or_list, list) else re.split(r"[、,，・\s/]+", text_or_list or "")
    out = []
    for t in toks:
        if not t.strip():
            continue
        if "全国" in t:
            return []
        for r in reg_token(t):
            if r not in out:
                out.append(r)
    return [] if len(out) >= len(REG_STD) else out  # 全地域なら全国扱い

def has_pref(text):
    """都道府県単位の書き方を含むか（地域にまとめると広がってしまうので、元の表記も残す）。"""
    return any(re.fullmatch(r".+?(都|府|県)", t.strip()) for t in re.split(r"[、,，・\s/]+", text or ""))

def law_regions(note):
    """ローソンの注意書きから販売地域を読む。戻り値は (地域リスト, 表示用の文)。"""
    m = re.search(r"※?([^※。]*?)地域のローソン(?:、ナチュラルローソン)?(?:のみ|だけ)の?お取り?扱い", note)
    if m:
        r = regions(m.group(1))
        if r:
            return r, f"{m.group(1)}地域のみ"
    m = re.search(r"※?([^※。]*?)地域のローソン(?:、ナチュラルローソン)?では(?:お)?取り?扱いしておりません", note)
    if m:
        ex = regions(m.group(1))
        if ex:
            return [r for r in REG_STD if r not in ex], f"{m.group(1)}地域では取り扱いなし"
    return [], ""

def nutrition(text):
    """詳細ページの本文テキストから kcal, P, F, C を取り出す。"""
    t = z2h(text)
    i = t.find("熱量")
    if i < 0:
        i = t.find("エネルギー")
    if i < 0:
        return None
    seg = t[i:i + 600]
    def f(pat):
        m = re.search(pat + r"\s*[：:]?\s*(\d[\d,]*(?:\.\d+)?)", seg)  # 1,114 のようなカンマ付きも読む
        return float(m.group(1).replace(",", "")) if m else None
    k = f(r"(?:熱量|エネルギー)")
    p = f(r"(?:たんぱく質|タンパク質|蛋白質)")
    fat = f(r"脂質")
    c = f(r"炭水化物")
    sugar, fib = f(r"糖質"), f(r"食物繊維")
    if k is None or p is None:  # 表形式: 見出しが並び、そのあとに数値が並ぶ
        labels, last = [], 0
        for m in re.finditer(r"(熱量|エネルギー|たんぱく質|タンパク質|蛋白質|脂質|炭水化物|糖質|食物繊維|食塩相当量|ナトリウム)", seg[:300]):
            if m.group(1) in labels:
                break  # 見出しの並びが終わった（後ろの別の商品の文字は見ない）
            labels.append(m.group(1))
            last = m.start()
        rest = re.sub(r"^[^）)]*[）)]", "", seg[last:])  # 最後の見出しの単位を飛ばす
        nums = [x.replace(",", "") for x in re.findall(r"\d[\d,]*(?:\.\d+)?", rest)]
        if len(nums) < len(labels):
            return None
        vals = dict(zip(labels, map(float, nums)))
        k = vals.get("熱量", vals.get("エネルギー"))
        p = vals.get("たんぱく質", vals.get("タンパク質", vals.get("蛋白質")))
        fat, c, sugar, fib = vals.get("脂質"), vals.get("炭水化物"), vals.get("糖質"), vals.get("食物繊維")
    if c is None and sugar is not None:
        c = sugar + (fib or 0)
    if None in (k, p, fat, c) or k <= 0:
        return None
    return {"k": round(k), "p": round(p, 1), "f": round(fat, 1), "c": round(c, 1)}

# ---------- ジャンル判定 ----------
DRINK = r"ヨーグルト|ドリンク|ミルク|牛乳|豆乳|飲料|スムージー|ラテ|プロテイン.*(ml|ｍｌ|ML)|オイコス|ザバス|ギリシャ"
PROTEIN = r"サラダチキン|チキン|鶏|ささみ|たまご|玉子|卵|焼鳥|焼き鳥|ハム|ソーセージ|豆腐|納豆|さば|サバ|鮭|ツナ|いか|たこ|ほっけ|枝豆"
SWEET = r"プリン|ゼリー|ケーキ|アイス|チョコ|ロール|シュー|パフェ|大福|もち|餅|ムース|タルト|ドーナツ|バー$|クッキー|わらび|団子|だんご|羊羹|ようかん"
SOUP = r"スープ|汁|サラダ"
def genre(name, base):
    if re.search(DRINK, name):
        return "drink"
    if re.search(r"サラダチキン|サラダフィッシュ|チキンバー|ゆで卵|ゆでたまご", name):
        return "chicken"
    if base in ("rice", "bento", "sweet", "salad"):
        return base
    if re.search(SWEET, name):
        return "sweet"
    if re.search(SOUP, name):
        return "salad"
    if re.search(PROTEIN, name):
        return "chicken"
    return base or "chicken"

def qualify(it):
    """バッジの判定。すべての商品を載せ、条件に合うものにだけバッジを付ける。"""
    k, p, f, g = it["k"], it["p"], it["f"], it["g"]
    tags = []
    if p >= 10 and p * 4 >= 0.20 * k and f * 9 <= 0.4 * k:  # P比率20%以上・脂質比率40%以下
        tags.append("高たんぱく")
    if k > 0 and (f <= 5 or (f * 9 <= 0.20 * k and f <= 10)):  # 脂質5g以下、または脂質比率20%以下かつ10g以下
        tags.append("低脂質")
    if (g == "sweet" and k <= 200 and f <= 10) or (g in ("salad", "chicken", "drink") and k <= 200 and f <= 8):
        tags.append("低カロリー")
    return tags

# ---------- セブン-イレブン ----------
SEJ_CATS = {"onigiri": "rice", "sushi": "rice", "bread": "rice", "sandwich": "rice", "bento": "bento",
            "men": "bento", "pasta": "bento", "gratin": "bento", "dailydish": "chicken", "salad": "salad",
            "sweets": "sweet", "ice_cream": "sweet", "hotsnack": "chicken", "oden": "chicken",
            "chukaman": "bento", "7premium": "", "7premium/bread": "rice", "7premium/daily_dish": "chicken",
            "7premium/dairy": "drink", "7premium/drink": "drink", "7premium/fresh": "chicken",
            "7premium/frozen_foods": "", "7premium/process": "", "7premium/confectionery": "sweet"}
SEJ_BASE = "https://www.sej.co.jp/products/a/"

def sej_parse(s, base, out):
    for m in re.finditer(r'<div class="list_inner -item-code-(\d+)">(.*?)<!-- list_inner -->', s, re.S):
        code, b = m.group(1), m.group(2)
        nm = re.search(r'item_ttl">(.*?)</div>', b, re.S)
        pm = re.search(r"税込([\d,.]+)円", z2h(b))
        rm = re.search(r'item_region">(.*?)</div>', b, re.S)
        lm = re.search(r'item_launch">(.*?)</div>', b, re.S)
        out.setdefault(code, {"code": code, "n": clean(nm.group(1)) if nm else "", "base": base,
            "y": round(num(pm.group(1))) if pm else None,
            "r": regions(clean(rm.group(1)).replace("販売地域：", "")) if rm else [],
            "ra": (lambda t: t if has_pref(t) else "")(clean(rm.group(1)).replace("販売地域：", "").strip()) if rm else "",
            "d": clean(lm.group(1)) if lm else "",
            "url": f"https://www.sej.co.jp/products/a/item/{code}/"})

def sej_pages(path, base, out, delay):
    """path（例: dailydish/ や cat/010010010000000/）の一覧を100件ずつ最後まで読む。"""
    page, seen = 1, set()
    while page and page not in seen:
        seen.add(page)
        s = get(f"{SEJ_BASE}{path}{page}/l100/", delay)
        if not s:
            return
        sej_parse(s, base, out)
        nxt = re.search(rf'href="/products/a/{re.escape(path)}(\d+)/l100/">［次へ］', s)
        page = int(nxt.group(1)) if nxt else None

def sej_list(delay):
    """入口ページ → 細かい分類（/cat/番号/）までたどって全商品を集める。
    地域別ページは分類番号を見つけるためだけに使い、一覧は全地域版を読む。"""
    out, cats = {}, {}
    for cat, base in SEJ_CATS.items():
        paged = False
        for suffix in ("", "kanto/"):
            s = get(f"{SEJ_BASE}{cat}/{suffix}", delay)
            if not s:
                continue
            sej_parse(s, base, out)
            for code in re.findall(r'href="/products/a/cat/(\d+)/', s):
                cats.setdefault(code, base)
            if not suffix and re.search(rf'href="/products/a/{re.escape(cat)}/\d+/l\d+/"', s):
                paged = True
        if paged:
            sej_pages(f"{cat}/", base, out, delay)
    for code, base in cats.items():
        sej_pages(f"cat/{code}/", base, out, delay)
    return out

def sej_detail(e, delay):
    s = get(e["url"], delay)
    if not s:
        return None
    t = clean(s)
    nu = nutrition(t[t.find("栄養成分"):] if "栄養成分" in t else t)
    if nu and not e["n"]:
        m = re.search(r"<title>(.*?)[｜|]", s, re.S)
        e["n"] = clean(m.group(1)) if m else ""
    return nu

# ---------- ファミリーマート ----------
FAM_CATS = {"omusubi": "rice", "sushi": "rice", "bread": "rice", "sandwich": "rice", "obento": "bento",
            "pasta": "bento", "noodle": "bento", "salad": "salad", "sidedishes": "chicken", "deli": "chicken",
            "friedfoods": "chicken", "oden": "chicken", "chukaman": "bento", "dessert": "sweet",
            "baked_sweets": "sweet", "ice": "sweet", "chilleddaily": "", "famimaru": "", "frozen_foods": "",
            "snack": "", "drink": "drink"}
# ファミマが栄養成分を公式サイトに載せているのは、ホットスナック類と新商品だけ
FAM_NUTRI_CATS = {"friedfoods", "chukaman", "oden"}
def fam_list(delay):
    out = {}
    for cat, base in FAM_CATS.items():
        s = get(f"https://www.family.co.jp/goods/{cat}.html", delay)
        if not s:
            continue
        for m in re.finditer(r'<li class="ly-mod-layout-clm">(.*?)</li>', s, re.S):
            b = m.group(1)
            lm = re.search(r'href="(https://www\.family\.co\.jp/goods/[a-z_]+/(\d+)\.html)"', b)
            if not lm:
                continue
            url, code = lm.group(1), lm.group(2)
            nm = re.search(r'ly-mod-infoset3-name">(.*?)</p>', b, re.S)
            pm = re.search(r"税込\s*([\d,]+)\s*円", z2h(clean(b)))
            am = re.search(r'salesArea&#034;:\[(.*?)\]', b)
            ra = regions(re.findall(r"&#034;([a-z_]+)&#034;", am.group(1))) if am else []
            if not am:
                nm2 = re.search(r"発売地域：([^<]+)", b)
                ra = regions(nm2.group(1)) if nm2 else []
            out.setdefault(code, {"code": code, "n": clean(nm.group(1)) if nm else "", "base": base,
                                  "y": int(pm.group(1).replace(",", "")) if pm else None, "r": ra, "d": "", "url": url,
                                  "soon": "newGoodsTermKind" in b,
                                  "nutri": cat in FAM_NUTRI_CATS or "newGoodsTermKind" in b})
    return out

def fam_detail(e, delay):
    s = get(e["url"], delay)
    if not s:
        return None
    t = clean(s)
    dm = re.search(r"発売日：\s*(\d{4}年\d{1,2}月\d{1,2}日)", t)
    if dm:
        e["d"] = dm.group(1)
    return nutrition(t)

# ---------- ローソン ----------
LAW_CATS = {"rice": "rice", "sushi": "rice", "bakery": "rice", "sandwich": "rice", "bento": "bento",
            "chilledbento": "bento", "noodle": "bento", "pasta": "bento", "gratin": "bento", "konamono": "bento",
            "salad": "salad", "soup": "salad", "fry": "chicken", "oden": "chicken", "chukaman": "bento",
            "machikadochubo": "bento", "dessert": "sweet", "gateau": "sweet", "select/icecreem": "sweet",
            "chilled": "", "kenkosnack": "", "select": "", "select/osozai": "chicken"}
def law_list(delay):
    out = {}
    for cat, base in LAW_CATS.items():
        pages = [f"https://www.lawson.co.jp/recommend/original/{cat}/"]
        done = set()
        while pages:
            u = pages.pop(0)
            if u in done or len(done) > 12:
                continue
            done.add(u)
            s = get(u, delay)
            if not s:
                continue
            if len(done) == 1:  # 1階層だけ下位ページもたどる
                for sub in sorted(set(re.findall(rf'href="(/recommend/original/{re.escape(cat)}/[a-z0-9_/]+(?:\.html|/))"', s))):
                    if "detail" not in sub:
                        pages.append("https://www.lawson.co.jp" + sub)
            for m in re.finditer(r'<li><a href="(/recommend/original/detail/(\d+_\d+)\.html)">(.*?)</a></li>', s, re.S):
                url, code, b = m.groups()
                nm = re.search(r'<p class="ttl">(.*?)</p>', b, re.S)
                pm = re.search(r'class="price"><span>([\d,]+)</span>', b)
                note = clean(b)
                ra, _ = law_regions(note)  # ローソンは地域単位の書き方なので、表示は地域リストから作る
                out.setdefault(code, {"code": code, "n": clean(nm.group(1)) if nm else "", "base": base,
                                      "y": int(pm.group(1).replace(",", "")) if pm else None, "r": ra, "d": "",
                                      "url": "https://www.lawson.co.jp" + url})
    return out

def law_detail(e, delay):
    s = get(e["url"], delay)
    if not s:
        return None
    t = clean(s)
    dm = re.search(r"(\d{1,2}月\d{1,2}日)発売", t)
    if dm:
        e["d"] = dm.group(1) + "発売"
    pm = re.search(r"標準価格\s*([\d,]+)\s*円", t)
    if pm and not e.get("y"):
        e["y"] = int(pm.group(1).replace(",", ""))
    i = t.find("栄養成分")
    return nutrition(t[i:] if i >= 0 else t)

LISTERS = {"sej": (sej_list, sej_detail), "fam": (fam_list, fam_detail), "law": (law_list, law_detail)}

# ---------- 本体 ----------
# P×4＋F×9＋C×4 と表示カロリーの差がこれ以上ある商品は「要確認」にしてサイトに出さない
CHK_RATIO, CHK_KCAL = 0.20, 20

def kcal_gap(it):
    """(計算kcal, 差) を返す。成分がそろっていなければ None。"""
    k, p, f, c = (it.get(x) for x in ("k", "p", "f", "c"))
    if None in (k, p, f, c) or not k:
        return None
    calc = 4 * p + 9 * f + 4 * c
    return calc, calc - k

def needs_check(it):
    g = kcal_gap(it)
    return bool(g) and abs(g[1]) >= CHK_KCAL and abs(g[1]) >= CHK_RATIO * it["k"]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="products.json")
    ap.add_argument("--delay", type=float, default=1.0)
    ap.add_argument("--max-detail", type=int, default=1500)
    ap.add_argument("--recheck-skipped", action="store_true", help="対象外にした商品も読み直す（条件変更時）")
    ap.add_argument("--only", default="sej,fam,law,sukiya,nakau,yoshinoya,matsuya,ootoya,yayoiken,mcdonalds,kfc,mos,subway")
    a = ap.parse_args()

    jst = datetime.timezone(datetime.timedelta(hours=9))
    today = datetime.datetime.now(jst).date()
    ts = today.isoformat()
    try:
        data = json.load(open(a.data, encoding="utf-8"))
    except FileNotFoundError:
        data = {"items": [], "skip": {}}
    if data.get("schema", 0) < SCHEMA:  # 古い形式なら先に新しい形式へ移す
        migrate(data)
    items = {it["id"]: it for it in data.get("items", [])}
    skip = data.get("skip", {})
    retry = data.get("retry", {})  # 成分が未掲載（発売前など）の商品は次回以降に再確認
    MAX_RETRY = 4
    if a.recheck_skipped:
        skip = {}
    detail_budget = a.max_detail
    report = {}

    sources = data.get("sources", {})  # PDFなど、まとめて公開されているデータの前回の状態
    # ---------- 外食チェーン ----------
    for key, mod in RESTAURANTS.items():
        if key not in a.only.split(","):
            continue
        print(f"[{CHAINS[mod.CHAIN]['name']}] 公式の栄養成分とメニューページを取得中…", flush=True)
        prev = {k: v for k, v in items.items() if v.get("chain") == mod.CHAIN}
        new, rep = mod.update(prev, sources, get, get_file, a.delay, ts, qualify, tempfile.mkdtemp())
        for k in prev:
            items.pop(k, None)
        items.update(new)
        report[key] = rep
        print(f"  → {rep}", flush=True)

    for st in a.only.split(","):
        if st not in LISTERS:
            continue
        lister, detailer = LISTERS[st]
        print(f"[{STORES[st]}] 一覧を取得中…", flush=True)
        host = {"sej": "sej.co.jp", "fam": "family.co.jp", "law": "lawson.co.jp"}[st]
        b0 = blocked_count(host)
        listed = lister(a.delay)
        list_blocked = blocked_count(host) - b0
        prev = sum(1 for it in items.values() if it["id"].startswith(st + ":") and not it.get("end"))
        rep = {"listed": len(listed), "added": 0, "checked": 0, "ended": 0, "failed": 0}
        seen = set()
        for code, e in listed.items():
            key = f"{st}:{code}"
            seen.add(key)
            if key in items:
                it = items[key]
                it.update(last=ts, end=False)
                # 計算と合わない商品は、公式ページを読み直して成分を取り直す
                if needs_check(it) and detail_budget > 0:
                    detail_budget -= 1
                    rep["rechecked"] = rep.get("rechecked", 0) + 1
                    nu = detailer(e, a.delay)
                    if nu:
                        it.update(nu)
                        it["fetched_at"] = ts
                it["tags"] = qualify(it)
                if e.get("y"):
                    it["y"] = e["y"]
                if e.get("r") is not None:
                    it["r"] = e["r"]
                if e.get("ra"):
                    it["ra"] = e["ra"]
                else:
                    it.pop("ra", None)
                continue
            if key in skip:
                skip[key] = ts
                continue
            # ファミマは中食の成分を公式サイトに載せていない。成分の載っていない商品は読みに行かない
            if st == "fam" and not e.get("nutri"):
                skip[key] = ts
                retry.pop(key, None)
                continue
            if detail_budget <= 0:
                continue
            detail_budget -= 1
            rep["checked"] += 1
            nu = detailer(e, a.delay)
            if not nu:
                rep["failed"] += 1
                retry[key] = retry.get(key, 0) + 1
                if retry[key] >= MAX_RETRY or (st == "fam" and not e.get("soon")):
                    skip[key] = ts
                    retry.pop(key)
                continue
            retry.pop(key, None)
            g = genre(e["n"], e["base"])
            chain = SITE_TO_CHAIN[st]
            it = {"id": key, "n": e["n"], "business_type": CHAINS[chain]["business_type"], "chain": chain,
                  "store_category": CHAINS[chain]["store_category"], "base_item_id": key, "variant": "",
                  "source_type": "html", "fetched_at": ts, "g": g, "y": e.get("y") or 0,
                  **nu, "r": e.get("r") or [], **({"ra": e["ra"]} if e.get("ra") else {}), "d": e.get("d", ""), "url": e["url"], "first": ts, "last": ts, "end": False}
            if it["n"]:
                it["tags"] = qualify(it)
                items[key] = it
                rep["added"] += 1
            else:
                skip[key] = ts
            if rep["checked"] % 50 == 0:
                print(f"  詳細 {rep['checked']}件確認 / 追加 {rep['added']}件", flush=True)
        # 一覧が取れなかった・極端に減ったときは、サイト側の変更とみなして販売終了にしない
        if list_blocked:
            print(f"  ! 一覧ページの一部（{list_blocked}件）が robots.txt で禁止・または読めませんでした。販売終了の判定を見送ります。", flush=True)
            rep["warning"] = "robots.txt により一覧の一部を取得しなかったため販売終了判定を見送り"
        elif len(listed) == 0 or (prev > 20 and len(listed) < prev * 0.5):
            print(f"  ! 一覧が {len(listed)} 件しか取れませんでした。販売終了の判定を見送ります。", flush=True)
            rep["warning"] = "一覧の取得数が少ないため販売終了判定を見送り"
        else:
            for it in items.values():
                if it["id"].startswith(st + ":") and it["id"] not in seen and not it.get("end"):
                    it["end"] = True
                    rep["ended"] += 1
        report[st] = rep
        print(f"  → {rep}", flush=True)

    # 要確認の判定（毎回すべての商品を確かめる）
    flagged = []
    for it in items.values():
        if needs_check(it):
            it["chk"] = True
            calc, diff = kcal_gap(it)
            if not it.get("end"):
                flagged.append({"id": it["id"], "s": CHAINS[it["chain"]]["name"], "n": it["n"], "k": it["k"],
                                "calc": round(calc), "diff": round(diff), "url": it["url"]})
        else:
            it.pop("chk", None)
    print(f"要確認（表示kcalと P×4＋F×9＋C×4 の差が{round(CHK_RATIO*100)}%以上かつ{CHK_KCAL}kcal以上）: {len(flagged)}件", flush=True)
    for x in flagged:
        print(f"  - [{x['s']}] {x['n']}  表示 {x['k']}kcal / 計算 {x['calc']}kcal（差 {x['diff']:+d}）  {x['url']}", flush=True)

    cutoff = (today - datetime.timedelta(days=KEEP_ENDED_DAYS)).isoformat()
    items = {k: v for k, v in items.items() if not (v.get("end") and v.get("last", ts) < cutoff)}
    skip_cut = (today - datetime.timedelta(days=KEEP_SKIP_DAYS)).isoformat()
    skip = {k: v for k, v in skip.items() if v >= skip_cut}

    out = {"updated": ts, "since": data.get("since") or ts, "report": report,
           "items": sorted(items.values(), key=lambda x: (x.get("end", False), x["first"], x["id"]), reverse=False),
           "skip": dict(sorted(skip.items())), "retry": retry, "flagged": flagged, "robots": ROBOT_LOG,
           "sources": sources, "chains": CHAINS, "schema": SCHEMA}
    with open(a.data, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, separators=(",", ":"))
    live = sum(1 for v in items.values() if not v.get("end"))
    print(f"完了: 掲載 {live} 件（販売終了表示 {len(items) - live} 件）、確認済み対象外 {len(skip)} 件", flush=True)

if __name__ == "__main__":
    main()
