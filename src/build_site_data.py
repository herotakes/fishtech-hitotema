"""data/ の元データから、表示画面（docs/）が読むデータを docs/data/ に書き出す。

使い方: python src/build_site_data.py

- vessels.json, fishing_methods.json : そのままコピー（JSONとして読み直して検証）
- brands.json : 銘柄マスタCSVから画面で使う列だけを取り出す。銘柄CDは文字列
"""
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "data"
OUT = ROOT / "docs" / "data"


def write_json(path: Path, obj) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"書き出し: {path.relative_to(ROOT)}")


def load_json(name: str):
    return json.loads((SRC / name).read_text(encoding="utf-8"))


def build_brands() -> list[dict]:
    brands = []
    with open(SRC / "brand_master_2025.csv", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            brands.append({
                "brand_cd": str(row["銘柄CD"]).strip(),
                "display_name": row["表示名"].strip(),
                "peak_months": row["水揚げの多い月"].strip(),
                "main_methods": row["主な漁法"].strip(),
            })
    return brands


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    methods = load_json("fishing_methods.json")
    vessels = load_json("vessels.json")

    known = {m["fishing_method_cd"] for m in methods}
    for v in vessels:
        for cd in v.get("fishing_method_cds", []):
            if cd not in known:
                raise SystemExit(f"{v['vessel_id']}: 漁CD {cd!r} が fishing_methods.json にありません")

    write_json(OUT / "fishing_methods.json", methods)
    write_json(OUT / "vessels.json", vessels)
    write_json(OUT / "brands.json", build_brands())


if __name__ == "__main__":
    main()
