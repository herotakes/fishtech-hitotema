"""data/ の元データから、表示画面（docs/）が読むデータを docs/data/ に書き出す。

使い方: python src/build_site_data.py

- vessels.json, fishing_methods.json : そのままコピー（JSONとして読み直して検証）
- brands.json : 銘柄マスタCSVから画面で使う列だけを取り出す。銘柄CDは文字列
- catch_mock.json : 漁獲量ダッシュボード（catch.html・catch_live.html）の数字。形を確かめてコピーする
  （船の district が地区に無い・魚種の銘柄CDが銘柄マスタに無い・kg_per_piece が正の数でないときは止める）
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


def check_catch(catch: dict, vessels: list[dict], brands: list[dict]) -> None:
    """ダッシュボードの数字の形を確かめる。おかしければ止める。"""
    for key in ("is_mock", "year", "unit", "source", "hub", "species", "districts", "other"):
        if key not in catch:
            raise SystemExit(f"catch_mock.json: {key!r} がありません")
    names = [d["district"] for d in catch["districts"]]
    if len(set(names)) != len(names):
        raise SystemExit("catch_mock.json: 地区の名前が重なっています")
    if catch["hub"] not in names:
        raise SystemExit(f"catch_mock.json: hub {catch['hub']!r} が districts にありません")
    known_cds = {b["brand_cd"] for b in brands}
    keys = []
    for sp in catch["species"]:
        keys.append(sp["key"])
        kg = sp.get("kg_per_piece")
        if not isinstance(kg, (int, float)) or isinstance(kg, bool) or kg <= 0:
            raise SystemExit(f"catch_mock.json: 魚種 {sp['label']} の kg_per_piece（1本あたりの目安の重さ）が正の数ではありません")
        for cd in sp["brand_cds"]:
            if not isinstance(cd, str) or cd not in known_cds:
                raise SystemExit(f"catch_mock.json: 魚種 {sp['label']} の銘柄CD {cd!r} が銘柄マスタにありません")
    for d in catch["districts"] + [catch["other"]]:
        label = d.get("district") or d.get("label")
        for k in keys:
            if not isinstance(d["values"].get(k), (int, float)):
                raise SystemExit(f"catch_mock.json: {label} の {k} の数字がありません")
    for v in vessels:
        dist = v.get("district")
        if dist is not None and dist not in names:
            raise SystemExit(f"{v['vessel_id']}: 地区 {dist!r} が catch_mock.json の districts にありません")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    methods = load_json("fishing_methods.json")
    vessels = load_json("vessels.json")

    known = {m["fishing_method_cd"] for m in methods}
    for v in vessels:
        for cd in v.get("fishing_method_cds", []):
            if cd not in known:
                raise SystemExit(f"{v['vessel_id']}: 漁CD {cd!r} が fishing_methods.json にありません")

    brands = build_brands()
    catch = load_json("catch_mock.json")
    check_catch(catch, vessels, brands)

    write_json(OUT / "fishing_methods.json", methods)
    write_json(OUT / "vessels.json", vessels)
    write_json(OUT / "brands.json", brands)
    write_json(OUT / "catch_mock.json", catch)


if __name__ == "__main__":
    main()
