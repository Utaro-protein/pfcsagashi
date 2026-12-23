"""更新後の products.json を確かめる。問題があれば終了コード1で止め、コミットさせない。"""
import json, sys

path = sys.argv[1] if len(sys.argv) > 1 else "products.json"
with open(path, encoding="utf-8") as f:
    d = json.load(f)
items = d.get("items") or []
report = d.get("report") or {}
names = {"sej": "セブン-イレブン", "fam": "ファミリーマート", "law": "ローソン", "sukiya": "すき家", "nakau": "なか卯", "yoshinoya": "吉野家", "matsuya": "松屋", "ootoya": "大戸屋", "yayoiken": "やよい軒", "mcdonalds": "マクドナルド", "kfc": "ケンタッキー", "mos": "モスバーガー", "subway": "サブウェイ"}
ok = True
print(f"更新日時: {d.get('updated')}  掲載: {len(items)}件")
for k, n in names.items():
    r = report.get(k) or {}
    print(f"  {n}: 一覧 {r.get('listed', 0)}件 / 追加 {r.get('added', 0)}件 / 販売終了 {r.get('ended', 0)}件 / 取得失敗 {r.get('failed', 0)}件")
    if r.get("warning"):
        print(f"  ! {n}: {r['warning']}")
    if k in ("sukiya", "nakau", "yoshinoya", "matsuya", "ootoya", "yayoiken", "mcdonalds", "kfc", "mos", "subway"):
        # 外食はPDF・メニューページが読めなくても前回のデータを残すので、更新は止めない
        if r.get("not_on_menu"):
            print(f"    公式メニューページに無いため載せなかったメニュー: {len(r['not_on_menu'])}件（{'、'.join(r['not_on_menu'][:10])}…）")
        if r.get("no_price"):
            print(f"    価格が分からないサイズ: {r['no_price']}件")
        continue
    if not r.get("listed"):
        print(f"  ! {n} の一覧が取得できていません", file=sys.stderr)
        ok = False
rb = d.get("robots") or {}
if rb:
    print("\n| サイト | robots.txt | Crawl-delay | 禁止のため取得しなかったURL |\n|---|---|---|---|")
    for h, v in rb.items():
        print(f"| {h} | {v.get('robots')}（HTTP {v.get('http')}） | {v.get('crawl_delay') or '指定なし'} | {v.get('blocked', 0)}件 |")
        for u in v.get("blocked_urls") or []:
            print(f"|  | {u} |  |  |")
flagged = d.get("flagged") or []
print(f"\n要確認で非表示: {len(flagged)}件（表示kcalと P×4＋F×9＋C×4 の差が20%以上かつ20kcal以上）")
if flagged:
    print("\n| お店 | 商品 | 表示kcal | 計算kcal | 差 |\n|---|---|---|---|---|")
    for x in flagged:
        n = x["n"].replace("|", "｜")
        print(f"| {x['s']} | [{n}]({x['url']}) | {x['k']} | {x['calc']} | {x['diff']:+d} |")
if len(items) < 500:
    print(f"  ! 掲載件数が少なすぎます（{len(items)}件）", file=sys.stderr)
    ok = False
sys.exit(0 if ok else 1)
