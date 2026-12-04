"""締データ（記録のJSON）を組み立てる。画像から作る処理（process_images.py）と動画から作る処理（process_video.py）で共通に使う。

形式は docs/records/latest.json（画面が読んでいる形）に合わせる。既存のキー名は変えない。
船の情報・漁法は船台帳（data/vessels.json）から、銘柄は銘柄マスタから引く。
分からないところは null にして review_notes に「要確認」として残す（処理は止めない）。
"""
from __future__ import annotations

import csv
import json
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from io import BytesIO
from pathlib import Path

from image_sources import ImageItem
from read_temp import PanelReading, summarize

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
DOCS = ROOT / "docs"
PREPARED = DOCS / "records" / "prepared"  # 事前モードの記録（コミットする）
LIVE = DOCS / "records" / "live"          # ライブモードの記録（来場者の記録。コミットしない）
LATEST = DOCS / "records" / "latest.json"
FRAMES = DOCS / "frames"
FRAME_WIDTH = 800  # 画面に出す画像の横幅（px）


# ---- マスタ ----

def load_masters() -> dict:
    vessels = json.loads((DATA / "vessels.json").read_text(encoding="utf-8"))
    methods = json.loads((DATA / "fishing_methods.json").read_text(encoding="utf-8"))
    with open(DATA / "brand_master_2025.csv", encoding="utf-8-sig", newline="") as f:
        brands = [{"brand_cd": r["銘柄CD"].strip(), "display_name": r["表示名"].strip(), "name": r["銘柄名"].strip()}
                  for r in csv.DictReader(f)]
    return {"vessels": vessels, "methods": methods, "brands": brands}


def find_vessel(masters: dict, vessel_id: str) -> dict:
    vessel = next((v for v in masters["vessels"] if v["vessel_id"] == vessel_id), None)
    if not vessel:
        raise SystemExit(f"船ID「{vessel_id}」は船台帳（data/vessels.json）にありません")
    return vessel


def fishing_method_for(vessel: dict) -> tuple[str | None, str]:
    """漁法の決め方（設計メモ 3.）：船台帳の漁CDが1つだけなら自動、それ以外は要確認"""
    cds = vessel.get("fishing_method_cds") or []
    if len(cds) == 1:
        return str(cds[0]), "vessel"
    return None, "unknown"


def method_name(masters: dict, cd: str | None) -> str | None:
    return next((m["name"] for m in masters["methods"] if m["fishing_method_cd"] == cd), None) if cd else None


# ---- 共通の部品 ----

def iso(t: datetime | None) -> str | None:
    return t.isoformat(timespec="seconds") if t else None


def next_record_id(vessel_id: str, day: datetime) -> str:
    base = f"R{day:%Y%m%d}-{vessel_id}-"
    n = 1
    while any((d / f"{base}{n:02d}.json").exists() for d in (PREPARED, LIVE)):
        n += 1
    return f"{base}{n:02d}"


def frame_jpg(data: bytes, width: int = FRAME_WIDTH) -> bytes:
    """画面に出す画像にする：横幅を width px 以下にして JPEG にする"""
    from PIL import Image
    with Image.open(BytesIO(data)) as img:
        img = img.convert("RGB")
        if img.width > width:
            img = img.resize((width, round(img.height * width / img.width)), Image.LANCZOS)
        out = BytesIO()
        img.save(out, "JPEG", quality=85)
        return out.getvalue()


def record_shell(*, record_id: str, vessel: dict, events: list[dict], trip_start: datetime | None,
                 trip_end: datetime | None, as_of: datetime | None, notes: list[str], data_mode: str = "prepared",
                 thermal_settings: dict | None = None, intro=None) -> dict:
    """記録の外枠。キーの並びは docs/records/latest.json に合わせる"""
    method_cd, method_source = fishing_method_for(vessel)
    if method_source == "unknown":
        notes.insert(0, "漁法：船台帳の漁CDが1つに決まらないため要確認（漁協が確定する）")
    return {
        "record_id": record_id,
        "vessel_id": vessel["vessel_id"],
        "data_mode": data_mode,
        "trip_start": iso(trip_start),
        "trip_end": iso(trip_end),
        "sea_area": None,
        "fishing_method_cd": method_cd,
        "fishing_method_source": method_source,
        "fisher_comment": None,
        "events": events,
        "freshness": {
            "type": "推定",
            "label": "鮮度時計",
            "basis": "締め方・締めた時刻・温度・経過時間から推定",
            "as_of": iso(as_of),
        },
        "text_for_buyers": intro.text_for_buyers if intro else None,
        "text_for_shops": intro.text_for_shops if intro else None,
        "text_for_consumers": None,
        "text_generated": intro.generated if intro else None,  # AI が作った文の印（reviewed は certify.py で true になる）
        "thermal_settings": thermal_settings or {"emissivity": None, "distance_m": None},
        "confirmed_by_fisher": False,
        "certified_by_coop": False,
        "review_notes": notes,
    }


def record_dir(data_mode: str | None) -> Path:
    """記録の置き場所：data_mode が live なら docs/records/live/、それ以外は docs/records/prepared/"""
    return LIVE if data_mode == "live" else PREPARED


def find_record(record_id: str) -> Path | None:
    """記録IDから記録のファイルを探す（prepared/ → live/ の順）"""
    return next((p for p in (d / f"{record_id}.json" for d in (PREPARED, LIVE)) if p.exists()), None)


def write_record(record: dict, frames: dict[str, bytes], latest: bool) -> Path:
    """記録と画像を docs/ に書き出す。frames：{"frames/…jpg": 中身}。記録は data_mode で prepared/ か live/ に置く"""
    folder = record_dir(record.get("data_mode"))
    folder.mkdir(parents=True, exist_ok=True)
    for rel, data in frames.items():
        path = DOCS / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    out = folder / f"{record['record_id']}.json"
    out.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\n書き出し: {out.relative_to(ROOT)}")
    for rel in frames:
        print(f"書き出し: docs/{rel}")
    if latest:
        shutil.copyfile(out, LATEST)
        print(f"書き出し: {LATEST.relative_to(ROOT)}（箱のQRの先）")
    return out


def print_check_url(record_id: str) -> None:
    m = re.search(r'name="app-version" content="(\d+)"', (DOCS / "record.html").read_text(encoding="utf-8"))
    v = f"&v={m.group(1)}" if m else ""
    print(f"\n画面で確かめる: python src/serve.py を起動して http://localhost:8000/record.html?id={record_id}{v}")


def print_notes(notes: list[str]) -> None:
    if notes:
        print(f"\n要確認（{len(notes)}件）:")
        for n in notes:
            print(f"  - {n}")


# ---- 画像から作る（process_images.py）----

@dataclass
class FishGroup:
    """魚ごとのフォルダ1つ分。最初の1枚が締めた時、残りが冷えていく様子"""
    name: str
    images: list[tuple[ImageItem, PanelReading]] = field(default_factory=list)


def parse_group_name(name: str, brands: list[dict]) -> dict:
    """フォルダ名から銘柄・締め方・本数を読む（試験用）。例：ブリ_神経締め_3
    合わないところは None（要確認）。漁師が声で言う内容の代わりではなく、声と組み合わせるまでの仮の入れ方。
    """
    parts = [p for p in re.split(r"[_\s]+", name) if p]
    brand = next((b for b in brands if parts and b["display_name"] == parts[0]), None)
    action = parts[1] if len(parts) > 1 and brand else None
    count = int(parts[2]) if len(parts) > 2 and brand and parts[2].isdigit() else None
    return {"brand": brand, "action": action, "count": count}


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
    events = []
    all_times: list[datetime] = []
    for g in sorted(groups, key=lambda g: g.images[0][0].taken_at):
        first_item, first_reading = g.images[0]
        info = parse_group_name(g.name, brands)
        all_times += [item.taken_at for item, _ in g.images]

        label = f"「{g.name}」"
        if not info["brand"]:
            notes.append(f"{label}：銘柄が分からないため要確認（フォルダ名を「ブリ_神経締め_3」の形にすると読み取る）")
        if not info["action"]:
            notes.append(f"{label}：締め方が分からないため要確認")
        if info["count"] is None:
            notes.append(f"{label}：本数が分からないため要確認")

        kill = summarize([first_reading])
        for reason in kill.reasons:
            notes.append(f"{label} {first_item.name}（締めた時）：{reason}ため要確認")
        cooling = []
        for item, reading in g.images:
            s = kill if item is first_item else summarize([reading])
            if item is not first_item:
                for reason in s.reasons:
                    notes.append(f"{label} {item.name}（冷えていく様子）：{reason}ため要確認")
            if s.temp_c is not None:
                cooling.append({"time": iso(item.taken_at), "surface_temp_c": s.temp_c, "temp_source": s.temp_source})
        for item, _ in g.images:
            if item.taken_at_source == "file_time":
                notes.append(f"{label} {item.name}：撮影時刻をファイルの更新時刻から取ったため要確認")

        events.append({
            "time": iso(first_item.taken_at),
            "action": info["action"],
            "brand_cd": info["brand"]["brand_cd"] if info["brand"] else None,
            "brand_name": info["brand"]["display_name"] if info["brand"] else None,
            "count": info["count"],
            "fish_surface_temp_c": kill.temp_c,
            "temp_source": kill.temp_source,
            "r1_avg_temp_c": kill.r1_avg_c,
            "transcript": None,  # 声はまだ組み合わせていない
            "thermal_frame": frame_paths.get(first_item.key),
            "cooling": cooling,
            "source_images": [
                {"name": item.name, "taken_at_source": item.taken_at_source, **reading.to_dict()}
                for item, reading in g.images
            ],
        })

    notes.append("放射率・距離の設定値が記録されていないため要確認")
    start, end = (min(all_times), max(all_times)) if all_times else (None, None)
    return record_shell(record_id=record_id, vessel=vessel, events=events, trip_start=start, trip_end=end,
                        as_of=as_of, notes=notes)
