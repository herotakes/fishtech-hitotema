"""取り込んだ画像と読み取った温度から、締データ（記録のJSON）を組み立てる。

形式は samples/catch_record_sample.json（画面が読んでいる形）に合わせる。
船の情報・漁法は船台帳（data/vessels.json）から、銘柄は銘柄マスタから引く。
分からないところは null にして review_notes に「要確認」として残す（処理は止めない）。
"""
from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from image_sources import ImageItem
from read_temp import TempReading

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"


# ---- マスタ ----

def load_masters() -> dict:
    vessels = json.loads((DATA / "vessels.json").read_text(encoding="utf-8"))
    methods = json.loads((DATA / "fishing_methods.json").read_text(encoding="utf-8"))
    with open(DATA / "brand_master_2025.csv", encoding="utf-8-sig", newline="") as f:
        brands = [{"brand_cd": r["銘柄CD"].strip(), "display_name": r["表示名"].strip()} for r in csv.DictReader(f)]
    return {"vessels": vessels, "methods": methods, "brands": brands}


def fishing_method_for(vessel: dict) -> tuple[str | None, str]:
    """漁法の決め方（設計メモ 3.）：船台帳の漁CDが1つだけなら自動、それ以外は要確認"""
    cds = vessel.get("fishing_method_cds") or []
    if len(cds) == 1:
        return str(cds[0]), "vessel"
    return None, "unknown"


# ---- 魚ごとのまとまり ----

@dataclass
class FishGroup:
    """魚ごとのフォルダ1つ分。最初の1枚が締めた時、残りが冷えていく様子"""
    name: str
    images: list[tuple[ImageItem, TempReading]] = field(default_factory=list)


def parse_group_name(name: str, brands: list[dict]) -> dict:
    """フォルダ名から銘柄・締め方・本数を読む（試験用）。例：ブリ_神経締め_3
    合わないところは None（要確認）。漁師が声で言う内容の代わりではなく、声と組み合わせるまでの仮の入れ方。
    """
    parts = [p for p in re.split(r"[_\s]+", name) if p]
    brand = next((b for b in brands if parts and b["display_name"] == parts[0]), None)
    action = parts[1] if len(parts) > 1 and brand else None
    count = int(parts[2]) if len(parts) > 2 and brand and parts[2].isdigit() else None
    return {"brand": brand, "action": action, "count": count}


# ---- 組み立て ----

def iso(t: datetime) -> str:
    return t.isoformat(timespec="seconds")


def build_record(
    *,
    record_id: str,
    vessel: dict,
    groups: list[FishGroup],
    brands: list[dict],
    frame_paths: dict[str, str],
    as_of: datetime | None,
) -> dict:
    notes: list[str] = []
    method_cd, method_source = fishing_method_for(vessel)
    if method_source == "unknown":
        notes.append("漁法：船台帳の漁CDが1つに決まらないため要確認（漁協が確定する）")

    events = []
    all_times: list[datetime] = []
    for g in sorted(groups, key=lambda g: g.images[0][0].taken_at):
        first_item, first_temp = g.images[0]
        info = parse_group_name(g.name, brands)
        all_times += [item.taken_at for item, _ in g.images]

        label = f"「{g.name}」"
        if not info["brand"]:
            notes.append(f"{label}：銘柄が分からないため要確認（フォルダ名を「ブリ_神経締め_3」の形にすると読み取る）")
        if not info["action"]:
            notes.append(f"{label}：締め方が分からないため要確認")
        if info["count"] is None:
            notes.append(f"{label}：本数が分からないため要確認")
        for item, temp in g.images:
            if temp.avg_temp_c is None:
                reason = {"no_avg": "画面に Avg が表示されていない", "no_api_key": "APIキーが無く読み取っていない"}.get(temp.status, temp.message or temp.status)
                notes.append(f"{label} {item.name}：温度を読めないため要確認（{reason}）")
            if item.taken_at_source == "file_time":
                notes.append(f"{label} {item.name}：撮影時刻をファイルの更新時刻から取ったため要確認")

        event = {
            "time": iso(first_item.taken_at),
            "action": info["action"],
            "brand_cd": info["brand"]["brand_cd"] if info["brand"] else None,
            "brand_name": info["brand"]["display_name"] if info["brand"] else None,
            "count": info["count"],
            "fish_surface_temp_c": first_temp.avg_temp_c,
            "transcript": None,  # 声はまだ組み合わせていない
            "thermal_frame": frame_paths.get(first_item.key),
            "cooling": [
                {"time": iso(item.taken_at), "surface_temp_c": temp.avg_temp_c}
                for item, temp in g.images if temp.avg_temp_c is not None
            ],
            "source_images": [
                {"name": item.name, "taken_at_source": item.taken_at_source,
                 "temp_status": temp.status, "temp_region": temp.region, "seen_text": temp.seen_text}
                for item, temp in g.images
            ],
        }
        events.append(event)

    start, end = (min(all_times), max(all_times)) if all_times else (None, None)
    return {
        "record_id": record_id,
        "vessel_id": vessel["vessel_id"],
        "data_mode": "prepared",
        "trip_start": iso(start) if start else None,
        "trip_end": iso(end) if end else None,
        "sea_area": None,
        "fishing_method_cd": method_cd,
        "fishing_method_source": method_source,
        "fisher_comment": None,
        "events": events,
        "freshness": {
            "type": "推定",
            "label": "鮮度時計",
            "basis": "締め方・締めた時刻・温度・経過時間から推定",
            "as_of": iso(as_of) if as_of else None,
        },
        "text_for_buyers": None,
        "text_for_shops": None,
        "text_for_consumers": None,
        "confirmed_by_fisher": False,
        "certified_by_coop": False,
        "review_notes": notes,
    }
