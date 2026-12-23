"""なか卯のメニューを取得する（共通処理は pdfchain.py）

- 栄養成分: 公式の「栄養成分情報」PDF（すき家と同じゼンショーの形式）
- 価格: 公式の商品ページ（店内メニューの価格）
- 公式ページへのリンク: なか卯の「このサイトについて」で、リンク先はトップページにするよう求められているため、
  どのメニューもトップページにつなぐ
写真・説明文は取らない。
"""
import html, re, unicodedata
import pdfchain
from pdfchain import norm, norm_size

CHAIN = "nakau"
STORE_CATEGORY = "丼・うどん"
PDF_URL = "https://images.zensho.co.jp/materials/nakau/allergen/nutrition.pdf"
TOP = "https://www.nakau.co.jp/"
BASE = "https://www.nakau.co.jp"
MENU_TOP = BASE + "/jp/menu/"
MIN_ROWS, MIN_MENUS = 100, 40  # これより少なければ読み取り失敗とみなし、前回のデータを残す

# それだけでは食べない調味料・トッピングの行は載せない
EXCLUDE = {"スティックシュガー", "ガムシロップ", "コーヒーフレッシュ", "追加青ネギ", "わさびマヨ(単品)", "痺辛麻辣(単品)",
           "とろ～りチーズ(単品)", "のり(単品)"}

# PDFとメニューページで書き方が違う名前（PDFの名前 → メニューページの名前）。見つかったら足す
ALIAS = {"つけもの": "京風つけもの", "ライス": "ごはん",
         "はいからうどん＆ベーコンエッグ＋ごはん小盛": "はいからうどん ベーコンエッグ＋ごはん(小盛)",
         "冷やしはいからうどん＆ベーコンエッグ＋ごはん小盛": "冷やしはいからうどん ベーコンエッグ＋ごはん(小盛)",
         "はいからそば＆ベーコンエッグ＋ごはん小盛": "はいからそば ベーコンエッグ＋ごはん(小盛)",
         "冷やしはいからそば＆ベーコンエッグ＋ごはん小盛": "冷やしはいからそば ベーコンエッグ＋ごはん(小盛)",
         "ミルク葛アイス(ごろっと苺)": "ミルク葛アイス（ごろっと苺）シングル", "Wミルク葛アイス(ごろっと苺)": "ミルク葛アイス（ごろっと苺）ダブル",
         "こだわり卵のプリン(カスタード)": "こだわり卵のプリン"}

def list_menu(get, delay):
    """商品ページ（店内）を読み、{照らし合わせ用の名前: {"name", "url", "prices": {サイズ: 円}}} を返す。"""
    out = {}
    top = get(MENU_TOP, delay)
    if not top:
        return out
    cats = sorted(set(re.findall(r'href="(/jp/menu/category/\d+\.html)"', top)))
    pages = []
    for cat in cats:
        s = get(BASE + cat, delay)
        if not s:
            continue
        for u in re.findall(r'href="(?:https://www\.nakau\.co\.jp)?(/jp/menu/detail/in/\d+\.html)"', s):
            if u not in pages:
                pages.append(u)
    for u in pages:
        s = get(BASE + u, delay)
        if not s:
            continue
        tm = re.search(r"<title>(.*?)</title>", s, re.S)
        if not tm:
            continue
        name = re.sub(r"\s+", " ", html.unescape(tm.group(1)).split("｜")[0]).strip()
        prices = {}
        tb = re.search(r'(?s)<table class="c-product_detail_table">(.*?)</table>', s)
        if tb:
            for size, yen in re.findall(r'(?s)<p class="c-type01">(.*?)</p>\s*<p class="c-price01"><span class="c-text01">([\d,]+)</span>', tb.group(1)):
                size = unicodedata.normalize("NFKC", re.sub(r"\s+", "", html.unescape(re.sub(r"<[^>]+>", "", size))))
                prices.setdefault(norm_size(size), int(yen.replace(",", "")))
            if not prices:  # サイズのない商品（価格だけ）
                m = re.search(r'<span class="c-text01">([\d,]+)</span>', tb.group(1))
                if m:
                    prices[""] = int(m.group(1).replace(",", ""))
        if name:
            out.setdefault(norm(name), {"name": name, "url": BASE + u, "prices": prices})
    return out

def link(menu):
    """カードの「公式ページ」のリンク先（なか卯はトップページ）"""
    return TOP

def update(*args, **kw):
    return pdfchain.update(__import__(__name__), *args, **kw)
