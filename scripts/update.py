#!/usr/bin/env python3
"""PFCさがし 商品データ自動更新スクリプト

外食チェーンの公式サイト（栄養成分のPDF・一覧とメニューページ）を読み、products.json を作り直す。
チェーンごとの読み方は各モジュール（sukiya.py など）にある。
公式のメニューから消えた商品は「販売終了」にし、28日たったら削除する。

使い方:
  python3 update.py --data products.json [--delay 1.0] [--only sukiya,mos]

取得するのは商品名・価格・栄養成分・公式URLだけ。写真や説明文は取らない。
毎回 robots.txt を確認し、禁止されたURLは取得しない。Crawl-delay があればそれに従う。
"""
import argparse, datetime, json, subprocess, sys, tempfile, time, urllib.parse, urllib.robotparser
from schema import CHAINS, SCHEMA
import sukiya, nakau, yoshinoya, matsuya, ootoya, yayoiken, mcdonalds, kfc, mos, subway
RESTAURANTS = {"sukiya": sukiya, "nakau": nakau, "yoshinoya": yoshinoya, "matsuya": matsuya, "ootoya": ootoya, "yayoiken": yayoiken, "mcdonalds": mcdonalds, "kfc": kfc, "mos": mos, "subway": subway}

UA = "Mozilla/5.0 (compatible; PFCsagashi-updater/1.0; personal non-commercial)"
KEEP_ENDED_DAYS = 28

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

# 取得先のサイト（--only で一部だけ更新したとき、前回の robots.txt の記録のうち残すもの）
ROBOT_HOSTS = ("sukiya.jp", "zensho.co.jp", "nakau.co.jp", "yoshinoya.com", "matsuyafoods.co.jp", "ootoya.com",
               "yayoiken.com", "mcdonalds.co.jp", "kfc.co.jp", "mos.jp", "subway.co.jp")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="products.json")
    ap.add_argument("--delay", type=float, default=1.0)
    ap.add_argument("--only", default=",".join(RESTAURANTS))
    a = ap.parse_args()

    jst = datetime.timezone(datetime.timedelta(hours=9))
    today = datetime.datetime.now(jst).date()
    ts = today.isoformat()
    try:
        data = json.load(open(a.data, encoding="utf-8"))
    except FileNotFoundError:
        data = {"items": []}
    # 外食チェーンの商品だけを引き継ぐ（チェーン表にない店の商品は消す）
    items = {it["id"]: it for it in data.get("items", []) if it.get("chain") in CHAINS}
    report = {}

    sources = {k: v for k, v in data.get("sources", {}).items() if k in CHAINS}  # PDFなどの前回の状態
    for key, mod in RESTAURANTS.items():
        if key not in a.only.split(","):
            if key in (data.get("report") or {}):
                report[key] = data["report"][key]
            continue
        print(f"[{CHAINS[mod.CHAIN]['name']}] 公式の栄養成分とメニューページを取得中…", flush=True)
        prev = {k: v for k, v in items.items() if v.get("chain") == mod.CHAIN}
        new, rep = mod.update(prev, sources, get, get_file, a.delay, ts, qualify, tempfile.mkdtemp())
        for k in prev:
            items.pop(k, None)
        items.update(new)
        report[key] = rep
        print(f"  → {rep}", flush=True)

    # 要確認の判定（毎回すべての商品を確かめる）
    flagged = []
    for it in items.values():
        it.pop("r", None)   # 販売地域の項目は使わない
        it.pop("ra", None)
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

    robots = {**{h: v for h, v in (data.get("robots") or {}).items() if any(h.endswith(d) for d in ROBOT_HOSTS)}, **ROBOT_LOG}
    out = {"updated": ts, "since": data.get("since") or ts, "report": report,
           "items": sorted(items.values(), key=lambda x: (x.get("end", False), x["first"], x["id"]), reverse=False),
           "flagged": flagged, "robots": robots, "sources": sources, "chains": CHAINS, "schema": SCHEMA}
    with open(a.data, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, separators=(",", ":"))
    live = sum(1 for v in items.values() if not v.get("end"))
    print(f"完了: 掲載 {live} 件（販売終了表示 {len(items) - live} 件）", flush=True)

if __name__ == "__main__":
    main()
