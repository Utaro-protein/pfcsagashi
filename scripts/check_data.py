"""更新後の products.json を確かめる。問題があれば終了コード1で止め、コミットさせない。"""
import json, sys

path = sys.argv[1] if len(sys.argv) > 1 else "products.json"
with open(path, encoding="utf-8") as f:
    d = json.load(f)
items = d.get("items") or []
report = d.get("report") or {}
names = {"sej": "セブン-イレブン", "fam": "ファミリーマート", "law": "ローソン"}
ok = True
print(f"更新日時: {d.get('updated')}  掲載: {len(items)}件")
for k, n in names.items():
    r = report.get(k) or {}
    print(f"  {n}: 一覧 {r.get('listed', 0)}件 / 追加 {r.get('added', 0)}件 / 販売終了 {r.get('ended', 0)}件 / 取得失敗 {r.get('failed', 0)}件")
    if not r.get("listed"):
        print(f"  ! {n} の一覧が取得できていません", file=sys.stderr)
        ok = False
if len(items) < 500:
    print(f"  ! 掲載件数が少なすぎます（{len(items)}件）", file=sys.stderr)
    ok = False
sys.exit(0 if ok else 1)
