"""スマホで撮ったサーモ画像を取り込み、締データ（記録のJSON）を作る。

使い方:
    python src/process_images.py --vessel V001                 # samples/thermal/ から取り込む
    python src/process_images.py --vessel V001 --latest        # latest.json（箱のQRの先）にもコピーする
    python src/process_images.py --vessel V001 --dry-run       # 書き出さずに結果だけ見る

出力:
    docs/records/prepared/<記録ID>.json   … 記録（画面で record.html?id=<記録ID> を開くと見られる）
    docs/frames/<記録ID>_<時刻>.png       … 締めた時のサーモ画像
画像の置き方は src/image_sources/local.py を参照。
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_record import FishGroup, build_record, load_masters  # noqa: E402
from image_sources import ImageSource, LocalFolderSource  # noqa: E402
from image_sources.base import JST  # noqa: E402
from read_temp import TempReader  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PREPARED = ROOT / "docs" / "records" / "prepared"
LATEST = ROOT / "docs" / "records" / "latest.json"
FRAMES = ROOT / "docs" / "frames"


def make_source(name: str, path: str | None) -> ImageSource:
    """取り込み元を選ぶ。Google Drive はここに足す"""
    if name == "local":
        return LocalFolderSource(Path(path) if path else ROOT / "samples" / "thermal")
    raise SystemExit(f"取り込み元「{name}」はまだありません（今は local だけ）")


def next_record_id(vessel_id: str, day: datetime) -> str:
    base = f"R{day:%Y%m%d}-{vessel_id}-"
    n = 1
    while (PREPARED / f"{base}{n:02d}.json").exists():
        n += 1
    return f"{base}{n:02d}"


def main() -> None:
    ap = argparse.ArgumentParser(description="サーモ画像から締データ（JSON）を作る")
    ap.add_argument("--vessel", required=True, help="船ID（例：V001）")
    ap.add_argument("--source", default="local", help="取り込み元（今は local だけ）")
    ap.add_argument("--path", help="local のときの画像フォルダ（既定：samples/thermal）")
    ap.add_argument("--as-of", help="鮮度時計の基準の時刻（例：2026-12-01T09:30）。既定は最後の画像の時刻")
    ap.add_argument("--record-id", help="記録ID（既定：R<日付>-<船ID>-<連番>）")
    ap.add_argument("--latest", action="store_true", help="latest.json にもコピーする")
    ap.add_argument("--dry-run", action="store_true", help="書き出さずに結果を表示する")
    ap.add_argument("--no-cache", action="store_true", help="温度の読み取り結果のキャッシュを使わない")
    args = ap.parse_args()

    masters = load_masters()
    vessel = next((v for v in masters["vessels"] if v["vessel_id"] == args.vessel), None)
    if not vessel:
        raise SystemExit(f"船ID「{args.vessel}」は船台帳（data/vessels.json）にありません")

    # 1. 取り込み
    source = make_source(args.source, args.path)
    items = source.list_images()
    if not items:
        raise SystemExit("取り込む画像がありません")
    print(f"画像 {len(items)} 枚を取り込みます")

    # 2. 温度を読む（魚ごとのまとまりに分けながら）
    reader = TempReader(use_cache=not args.no_cache)
    groups: dict[str, FishGroup] = {}
    data_by_key: dict[str, bytes] = {}
    for item in sorted(items, key=lambda i: i.taken_at):
        data = source.read_bytes(item)
        data_by_key[item.key] = data
        temp = reader.read(data, item.media_type)
        shown = f"{temp.avg_temp_c}℃" if temp.avg_temp_c is not None else f"読めず（{temp.status}）"
        print(f"  {item.group} / {item.name}  {item.taken_at:%m/%d %H:%M:%S}（{item.taken_at_source}）  Avg {shown}")
        if temp.message:
            print(f"    → {temp.message}")
        groups.setdefault(item.group, FishGroup(item.group)).images.append((item, temp))

    # 3. 組み立て
    first_time = min(i.taken_at for i in items)
    record_id = args.record_id or next_record_id(vessel["vessel_id"], first_time)
    as_of = datetime.fromisoformat(args.as_of).replace(tzinfo=JST) if args.as_of else max(i.taken_at for i in items)

    frame_paths = {}
    for g in groups.values():
        item = g.images[0][0]  # 締めた時の1枚
        ext = Path(item.name).suffix.lower()
        frame_paths[item.key] = f"frames/{record_id}_{item.taken_at:%H%M%S}{ext}"

    record = build_record(
        record_id=record_id, vessel=vessel, groups=list(groups.values()),
        brands=masters["brands"], frame_paths=frame_paths, as_of=as_of,
    )
    text = json.dumps(record, ensure_ascii=False, indent=2) + "\n"

    if args.dry_run:
        print(text)
        return

    # 4. 書き出し
    PREPARED.mkdir(parents=True, exist_ok=True)
    FRAMES.mkdir(parents=True, exist_ok=True)
    for key, rel in frame_paths.items():
        (ROOT / "docs" / rel).write_bytes(data_by_key[key])
    out = PREPARED / f"{record_id}.json"
    out.write_text(text, encoding="utf-8")
    print(f"\n書き出し: {out.relative_to(ROOT)}")
    if args.latest:
        shutil.copyfile(out, LATEST)
        print(f"書き出し: {LATEST.relative_to(ROOT)}（箱のQRの先）")

    if record["review_notes"]:
        print("\n要確認:")
        for n in record["review_notes"]:
            print(f"  - {n}")
    m = re.search(r'name="app-version" content="(\d+)"', (ROOT / "docs" / "record.html").read_text(encoding="utf-8"))
    v = f"&v={m.group(1)}" if m else ""
    print(f"\n画面で確かめる: python src/serve.py を起動して http://localhost:8000/record.html?id={record_id}{v}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
