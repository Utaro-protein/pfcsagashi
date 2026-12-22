#!/usr/bin/env python3
"""products.json を schema 2 から schema 3 に移す。

使い方: python3 scripts/migrate_v3.py --data products.json --backup backup/products.schema2.YYYY-MM-DD.json
バックアップが無ければ作ってから移行する。移行後に件数と元の値を確かめ、合わなければ書き込まない。
"""
import argparse, collections, copy, json, os, shutil, sys
from schema import CHAINS, NAME_TO_CHAIN, SCHEMA, migrate

NEW = ["business_type", "chain", "store_category", "base_item_id", "variant", "source_type", "fetched_at"]
REMOVED = ["s", "t"]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="products.json")
    ap.add_argument("--backup", required=True)
    a = ap.parse_args()
    if not os.path.exists(a.backup):
        os.makedirs(os.path.dirname(a.backup) or ".", exist_ok=True)
        shutil.copyfile(a.data, a.backup)
        print(f"バックアップを作成: {a.backup}")
    before = json.load(open(a.data, encoding="utf-8"))
    if before.get("schema", 0) >= SCHEMA:
        sys.exit(f"すでに schema {before['schema']} です。移行は不要です。")
    old = copy.deepcopy(before)
    after = migrate(before)

    errors = []
    oi, ni = old["items"], after["items"]
    if len(oi) != len(ni):
        errors.append(f"件数が変わった: {len(oi)} → {len(ni)}")
    cnt_old = collections.Counter(NAME_TO_CHAIN.get(i.get("s")) for i in oi)
    cnt_new = collections.Counter(i.get("chain") for i in ni)
    if cnt_old != cnt_new:
        errors.append(f"チェーンごとの件数が変わった: {dict(cnt_old)} → {dict(cnt_new)}")
    for o, n in zip(oi, ni):
        for k, v in o.items():
            if k in REMOVED:
                continue
            if n.get(k) != v:
                errors.append(f"{o['id']} の {k} が変わった")
        for k in NEW:
            if k not in n:
                errors.append(f"{n['id']} に {k} がない")
        for k in REMOVED:
            if k in n:
                errors.append(f"{n['id']} に {k} が残っている")
        if n["base_item_id"] != n["id"] or n["variant"] != "" or n["business_type"] != "convenience" \
                or n["store_category"] != "コンビニ" or n["source_type"] != "html" or n["fetched_at"] != o.get("first"):
            errors.append(f"{n['id']} の新しい項目の値が想定と違う")
    for k in old:
        if k != "items" and k != "schema" and old[k] != after.get(k):
            errors.append(f"全体の項目 {k} が変わった")
    if errors:
        print("移行を中止しました（書き込んでいません）:")
        for e in errors[:30]:
            print("  -", e)
        sys.exit(1)

    with open(a.data, "w", encoding="utf-8") as fh:
        json.dump(after, fh, ensure_ascii=False, separators=(",", ":"))
    print(f"移行しました: schema {old.get('schema')} → {after['schema']}")
    print(f"| チェーン | 移行前 | 移行後 |\n|---|---|---|")
    for c, info in CHAINS.items():
        print(f"| {info['name']}（{c}） | {cnt_old.get(c, 0)} | {cnt_new.get(c, 0)} |")
    print(f"| 合計 | {len(oi)} | {len(ni)} |")

if __name__ == "__main__":
    main()
