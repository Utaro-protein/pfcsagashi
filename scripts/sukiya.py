"""すき家のメニューを取得する（共通処理は pdfchain.py）

- 栄養成分: 公式の「栄養成分一覧表」PDF（表として読む）
- 価格: 公式のメニューページ（店内の価格）
写真・説明文は取らない。
"""
import html, re, unicodedata
import pdfchain
from pdfchain import norm, norm_size

CHAIN = "sukiya"
STORE_CATEGORY = "牛丼"
PDF_URL = "https://images.zensho.co.jp/materials/sukiya/allergen/nutrition.pdf"
MENU_TOP = "https://www.sukiya.jp/menu/"
BASE = "https://www.sukiya.jp"
MIN_ROWS, MIN_MENUS = 100, 50  # これより少なければ読み取り失敗とみなし、前回のデータを残す

# それだけでは食べない調味料・トッピングの行は載せない
EXCLUDE = {"スティックシュガー", "ガムシロップ", "コーヒーフレッシュ", "すき家の特製辛口ソース", "フライドにんにく",
           "青ねぎ", "味付のり", "コチュジャンだれ", "とろ～り3種チーズ", "すき家特製マヨネーズ", "おろしポン酢",
           "高菜明太マヨ", "高菜", "明太マヨ", "麻辣オイル", "白髪ねぎ（鍋用・とん汁用）", "白髪ねぎ", "食べラー白髪ねぎ",
           "カレールー"}

# PDFとメニューページで書き方が違う名前（PDFの名前 → メニューページの名前）
ALIAS = {"鮭定食": "焼鮭定食", "さば定食": "塩さば定食", "鮭・納豆定食": "焼鮭・納豆定食", "さば納豆定食": "塩さば・納豆定食",
         "山かけとろろ牛皿定食": "山かけ牛皿定食", "黒鳥龍茶": "黒烏龍茶", "オレンジジュース": "オレンジ",
         "ぶどうジュース": "白ぶどうジュース", "塩サバ": "炙り塩さば", "鮭": "焼鮭", "山かけ": "山かけ(わさび付)",
         "とろ～り3種チーズ": "とろ～り3種のチーズ"}

# ---------- メニューページ（価格） ----------
def list_menu(get, delay):
    """メニューページを読み、{照らし合わせ用の名前: {"url", "prices": {サイズ: 円}}} を返す。"""
    out = {}
    top = get(MENU_TOP, delay)
    if not top:
        return out
    cats = sorted(set(re.findall(r'href="(/menu/in/[a-z_]+/)"', top)))
    pages = []
    for cat in cats:
        s = get(BASE + cat, delay)
        if not s:
            continue
        for u in re.findall(rf'href="({re.escape(cat)}\d+/index\.html)"', s):
            if u not in pages:
                pages.append(u)
    for u in pages:
        s = get(BASE + u, delay)
        if not s:
            continue
        s = re.sub(r"(?s)<!--.*?-->", "", s)
        tm = re.search(r"<title>(.*?)</title>", s, re.S)
        if not tm:
            continue
        name = re.sub(r"\s+", " ", html.unescape(tm.group(1)).split("|")[0]).strip()
        prices = {}
        for ul in re.findall(r'(?s)<ul class="pro_page_size_list">(.*?)</ul>', s):
            for size, yen in re.findall(r'(?s)<div class="size">(.*?)</div>\s*<div class="price">\s*<span>([\d,]+)</span>', ul):
                size = unicodedata.normalize("NFKC", re.sub(r"\s+", "", html.unescape(re.sub(r"<[^>]+>", "", size))))
                prices.setdefault(norm_size(size), int(yen.replace(",", "")))
            break  # 最初の一覧だけ使う
        if name:
            out.setdefault(norm(name), {"name": name, "url": BASE + u, "prices": prices})
    return out

def link(menu):
    """カードの「公式ページ」のリンク先"""
    return menu["url"] if menu else MENU_TOP

def update(*args, **kw):
    return pdfchain.update(__import__(__name__), *args, **kw)
