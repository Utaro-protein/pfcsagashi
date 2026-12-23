"""吉野家のメニューを取得する（共通処理は pdfchain.py）

- 栄養成分: 公式の「メニュー全情報 栄養成分・アレルギー物質一覧」PDF（日本語のページだけ読む）
- 価格: 公式の商品ページ（店内価格・税込）
写真・説明文は取らない。
"""
import datetime, html, re, unicodedata
import pdfchain
from pdfchain import norm, norm_size

CHAIN = "yoshinoya"
STORE_CATEGORY = "牛丼"
PDF_URL = "https://www.yoshinoya.com/pdf/allergy/"
BASE = "https://www.yoshinoya.com"
MENU_TOP = BASE + "/menu/"
MIN_ROWS, MIN_MENUS = 100, 40  # これより少なければ読み取り失敗とみなし、前回のデータを残す

# それだけでは食べない調味料・トッピング・オプションの行は載せない
EXCLUDE = {"タルタルソース", "パック酢", "パックラー油", "トマトケチャップ", "ふりかけ（たまごふりかけ）", "ねぎラー油", "チーズ",
           "鬼おろしポン酢（単品）", "肉味噌ねぎ", "明太高菜マヨ（マヨソース含む）", "のり", "ねぎだく", "紅生姜",
           "ガムシロップ", "スティックシュガー", "コーヒーフレッシュ",
           "お新香セット",  # 朝牛セットに足す分（牛丼を含まない値）で、同じ名前の商品ページの「お新香セット」とは中身が違う
           "焙煎ごまドレッシング", "ノンオイル和風ドレッシング",
           "マヨソース", "ウスターソース", "しょうゆ", "山椒", "和からし", "テイクアウト用 七味", "テイクアウト用 紅生姜",
           # ジュースは公式の値が100mlあたりで、1杯分ではないので載せない
           "コカ・コーラ", "カルピス", "カルピスソーダ", "煌（ファン）", "ファンタメロンソーダ", "ミニッツメイドオレンジ"}

# PDFと商品ページで書き方が違う名前（PDFの名前 → 商品ページの名前）。見つかったら足す
ALIAS = {"豚汁": "とん汁", "とろろ": "特製とろろ", "スタミナ超特盛丼（マヨソースを含む）": "スタミナ超特盛丼",
         "焼魚定食（鮭）": "焼魚定食", "特朝定食（鮭）": "特朝定食", "納豆（タレ・カラシ・ネギ含む）": "納豆",
         "牛スンドゥブチゲ御膳": "牛スンドゥブチゲ鍋膳", "牛スンドゥブチゲ(単品)": "牛スンドゥブチゲ鍋（単品）"}

NUM = re.compile(r"\d+(\.\d+)?")

def _num(c):
    t = re.sub(r"[\s,]", "", (c or ""))
    return t if NUM.fullmatch(t) else None

def _cell(c):
    return (c or "").replace("\n", "|").strip()

def parse_pdf(path):
    """PDFの表から (メニュー名, サイズ, kcal, P, F, C) の行を取り出す。日本語のページだけ読む。
    表の列の位置はページ・段ごとに少しずつ違うので、「数字が5つ並ぶ列」を見つけて、その左をサイズ・名前とする。"""
    import pdfplumber
    rows, label = [], ""
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            text = page.extract_text() or ""
            if "栄 養 成 分" not in text and "栄養成分" not in text.split("\n", 3)[-1][:200]:
                continue
            if "メニュー別・栄養成分" not in text:
                continue
            m = re.search(r"(\d{4})年(\d{1,2})月(\d{1,2})日現在", text)
            if m and not label:
                label = datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
            for table in page.extract_tables():
                name = None
                for r in table:
                    # 地域限定・テイクアウト専門・沖縄限定の段に入ったら、その表は終わり
                    if any(re.search(r"地\|?域\|?限|テ\|イ\|ク|沖\|縄", _cell(c)) for c in r[:3]):
                        break
                    n = next((i for i in range(1, len(r) - 4) if all(_num(c) for c in r[i:i + 5])), None)
                    if n is None:
                        continue
                    size = _cell(r[n - 1])
                    for i in range(n - 2, max(n - 4, 0), -1):  # 名前は数字の2〜3つ左
                        c = _cell(r[i])
                        if c and "|" not in c.split("※")[0].rstrip("|") and len(c) > 1:
                            name = re.split(r"[|※]", c)[0].strip()
                            break
                    if not name:
                        continue
                    if "※" in size or "|" in size or re.search(r"\d\s*(ml|㎖|g|ｇ)$", size):
                        if re.search(r"\d\s*(ml|㎖|g|ｇ)$", size):
                            continue  # 100mlあたり・g単位の値は1食分ではないので使わない
                        size = ""
                    size = unicodedata.normalize("NFKC", size)
                    size = re.sub(r"^[一二三四五]", lambda m: str("一二三四五".index(m.group()) + 1), size) if size.endswith("人前") else size
                    if re.fullmatch(r"1(個|杯|皿|P|袋|パック|個包装)", size):
                        size = ""
                    k, p, f, c = (float(_num(x)) for x in r[n:n + 4])
                    rows.append({"name": name, "size": size, "k": round(k), "p": p, "f": f, "c": c})
    return rows, label

def list_menu(get, delay):
    """商品ページを読み、{照らし合わせ用の名前: {"name", "url", "prices": {サイズ: 円}}} を返す。"""
    out = {}
    top = get(MENU_TOP, delay)
    if not top:
        return out
    cats = sorted(set(re.findall(r'href="https://www\.yoshinoya\.com/menu/([a-z0-9_-]+)/?"', top)))
    pages = []
    for cat in cats:
        s = get(f"{MENU_TOP}{cat}/", delay)
        if not s:
            continue
        for u in re.findall(rf'href="(https://www\.yoshinoya\.com/menu/{re.escape(cat)}/[a-z0-9_-]+/)"', s):
            if u not in pages:
                pages.append(u)
    for u in pages:
        s = get(u, delay)
        if not s:
            continue
        tm = re.search(r"<title>(.*?)</title>", s, re.S)
        if not tm:
            continue
        name = re.sub(r"\s+", " ", html.unescape(tm.group(1)).split("|")[0]).strip()
        prices = {}
        eat = re.search(r'(?s)<div class="tab__contents__unit tab__contents__eatin[^"]*"[^>]*>(.*?)</ul>', s)
        block = eat.group(1) if eat else s
        for lab, yen in re.findall(r'(?s)<div class="menu__label">(.*?)</div>.*?<span class="menu__price__taxin">([\d,]+)</span>', block):
            lab = unicodedata.normalize("NFKC", re.sub(r"\s+", "", html.unescape(re.sub(r"<[^>]+>", "", lab))))
            prices.setdefault(norm_size(lab), int(yen.replace(",", "")))
        if not prices:
            m = re.search(r'<span class="menu__price__taxin">([\d,]+)</span>', block)
            if m:
                yen = int(m.group(1).replace(",", ""))
                # 値段がひとつだけのページは「並盛」の値段。注意書きにある増量（ご飯増量・肉2倍盛など）は差額を足す
                prices[""] = prices["並盛"] = yen
                note = unicodedata.normalize("NFKC", html.unescape(re.sub(r"<[^>]+>", "", s)))
                for size, add in re.findall(r"※([^※\s()]+?)にできます\(店内:税込(\d+)円", note):
                    prices.setdefault(norm_size(size), yen + int(add))
                for add, size in re.findall(r"\+?[\d,]+円\(店内:税込([\d,]+)円[^)]*\)で([^※\s()]+?)に変更", note):
                    prices.setdefault(norm_size(size), yen + int(add.replace(",", "")))
        if name:
            out.setdefault(norm(name), {"name": name, "url": u, "prices": prices})
    return out

def link(menu):
    return menu["url"] if menu else MENU_TOP

def update(*args, **kw):
    return pdfchain.update(__import__(__name__), *args, **kw)
