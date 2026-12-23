"""ケンタッキーの栄養成分表PDF（公式サイトからブラウザで保存したもの）を data/kfc_nutrition.json に変換する

PDFは robots.txt で自動取得が禁止された場所にあるため、定期更新では取りに行かない。
新しいPDFが出たら手で保存し、次を実行して data/kfc_nutrition.json をコミットする。
    python3 scripts/kfc_pdf.py 保存したPDF
PDFそのものは公式資料の再配布になるのでリポジトリに入れない。必要な値（kcal・PFC）だけを残す。
pdftotext（poppler-utils）が必要。
"""
import json, os, re, subprocess, sys, unicodedata

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "kfc_nutrition.json")
NUM = r"(\d+(?:\.\d+)?|-)"
ROW = re.compile(r"^\s(\S.*?)\s{2,}((?:(?:\d+(?:\.\d+)?|-)\s+){5,})")
SIZE_ROW = re.compile(r"^\s{10,}(S|M|L)\s+((?:(?:\d+(?:\.\d+)?|-)\s+){4,})")
TAIL = re.compile(r"\s+(S|M|L|BOX|1杯|1個|1本)$")

def _fit(k, p, f, c):
    return abs(4 * p + 9 * f + 4 * c - k)

def pick(nums, size_col):
    """数字の並びから kcal, P, F, C を選ぶ。重量の列があるかどうかは、PFCから計算したkcalに近いほうで決める"""
    cands = [nums[0:4]] if size_col else []
    cands.append(nums[1:5])
    cands = [tuple(map(float, x)) for x in cands if "-" not in x]
    if not cands:
        return None
    if size_col and _fit(*cands[0]) <= max(20, 0.2 * cands[0][0]):
        return cands[0]  # 「ペプシコーラ S 100 …」のように重量の列がない
    return min(cands, key=lambda x: _fit(*x))

def parse(text):
    items, last = [], None
    for line in text.splitlines():
        line = unicodedata.normalize("NFKC", line)
        m = SIZE_ROW.match(line)
        if m and last:
            v = pick(m.group(2).split(), True)
            if v:
                items.append({"n": last, "size": m.group(1), "k": v[0], "p": v[1], "f": v[2], "c": v[3]})
            continue
        m = ROW.match(line)
        if not m:
            continue
        name = re.sub(r"\s+", " ", m.group(1).strip())
        size, nums = "", m.group(2).split()
        t = TAIL.search(name)
        if t:
            # 「ペプシコーラ S」「ホットコーヒー 1杯」のように、名前の後ろにサイズが付いている行
            name, size = name[:t.start()].strip(), t.group(1)
        v = pick(nums, bool(t))
        last = name
        if not v:
            continue
        items.append({"n": name, "size": size if size in ("S", "M", "L", "BOX") else "",
                      "k": v[0], "p": v[1], "f": v[2], "c": v[3]})
    return items

def main(pdf):
    text = subprocess.run(["pdftotext", "-layout", pdf, "-"], capture_output=True, text=True, check=True).stdout
    ja = text.split("Nutrition Facts")[0]  # 後半は同じ内容の英語版
    m = re.search(r"(\d{4})/(\d{1,2})/(\d{1,2})現在", ja)
    as_of = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else ""
    items = parse(ja)
    if len(items) < 30 or not as_of:
        sys.exit(f"読み取れたのが {len(items)} 行（日付: {as_of or 'なし'}）でした。PDFの形式が変わった可能性があります")
    json.dump({"as_of": as_of, "source": "https://www.kfc.co.jp/food-information", "items": items},
              open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"{as_of}現在の {len(items)} 行を {os.path.normpath(OUT)} に書きました")

if __name__ == "__main__":
    main(sys.argv[1])
