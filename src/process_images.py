"""スマホで撮ったサーモ画像を取り込み、締データ（記録のJSON）を作る。

使い方:
    python src/process_images.py --vessel V001                 # samples/thermal/ から取り込む
    python src/process_images.py --vessel V001 --estimate      # API を呼ぶ回数だけ見る
    python src/process_images.py --vessel V001 --latest        # latest.json（箱のQRの先）にもコピーする
    python src/process_images.py --vessel V001 --dry-run       # 書き出さずに結果だけ見る

出力:
    docs/records/prepared/<記録ID>.json   … 記録（画面で record.html?id=<記録ID> を開くと見られる）
    docs/frames/<記録ID>_<時刻>.jpg       … 締めた時のサーモ画像（横幅800px以下）
画像の置き方は src/image_sources/local.py を参照。温度の読み方は src/read_temp.py を参照。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_record import (FishGroup, build_record, find_vessel, frame_jpg, load_masters,  # noqa: E402
                          next_record_id, print_check_url, print_notes, write_record)
from image_sources import ImageSource, LocalFolderSource  # noqa: E402
from image_sources.base import JST  # noqa: E402
from read_temp import TempReader, parse_crop  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def make_source(name: str, path: str | None) -> ImageSource:
    """取り込み元を選ぶ。Google Drive はここに足す"""
    if name == "local":
        return LocalFolderSource(Path(path) if path else ROOT / "samples" / "thermal")
    raise SystemExit(f"取り込み元「{name}」はまだありません（今は local だけ）")


def main() -> None:
    ap = argparse.ArgumentParser(description="サーモ画像から締データ（JSON）を作る")
    ap.add_argument("--vessel", required=True, help="船ID（例：V001）")
    ap.add_argument("--source", default="local", help="取り込み元（今は local だけ）")
    ap.add_argument("--path", help="local のときの画像フォルダ（既定：samples/thermal）")
    ap.add_argument("--as-of", help="鮮度時計の基準の時刻（例：2026-12-02T05:00）。既定は最後の画像の時刻")
    ap.add_argument("--record-id", help="記録ID（既定：R<日付>-<船ID>-<連番>）")
    ap.add_argument("--latest", action="store_true", help="latest.json にもコピーする")
    ap.add_argument("--dry-run", action="store_true", help="書き出さずに結果を表示する（API は呼ぶ）")
    ap.add_argument("--estimate", action="store_true", help="API を呼ぶ回数を表示して終わる")
    ap.add_argument("--no-cache", action="store_true", help="温度の読み取り結果のキャッシュを使わない")
    ap.add_argument("--panel-crop", help="温度のパネルの位置（x,y,幅,高さ の割合。既定 0,0,0.28,0.34。none で切り抜かない）")
    args = ap.parse_args()

    masters = load_masters()
    vessel = find_vessel(masters, args.vessel)

    # 1. 取り込み
    source = make_source(args.source, args.path)
    items = sorted(source.list_images(), key=lambda i: i.taken_at)
    if not items:
        raise SystemExit("取り込む画像がありません")
    reader = TempReader(use_cache=not args.no_cache, crop=parse_crop(args.panel_crop))
    data_by_key = {item.key: source.read_bytes(item) for item in items}
    todo = len({reader.key_for(d) for d in data_by_key.values() if not reader.is_cached(d)})
    print(f"画像 {len(items)} 枚。温度の読み取りで API を呼ぶ回数：{todo} 回（ほかはキャッシュを使う）")
    if args.estimate:
        return

    # 2. 温度を読む（魚ごとのまとまりに分けながら）
    groups: dict[str, FishGroup] = {}
    for item in items:
        r = reader.read(data_by_key[item.key])
        shown = f"Cen {r.cen_c} / R1 Avg {r.r1_avg_c}" if r.status == "ok" else f"読めず（{r.status}）"
        print(f"  {item.group} / {item.name}  {item.taken_at:%m/%d %H:%M:%S}（{item.taken_at_source}）  {shown}")
        if r.message:
            print(f"    → {r.message}")
        groups.setdefault(item.group, FishGroup(item.group)).images.append((item, r))

    # 3. 組み立て
    record_id = args.record_id or next_record_id(vessel["vessel_id"], items[0].taken_at)
    as_of = datetime.fromisoformat(args.as_of).replace(tzinfo=JST) if args.as_of else items[-1].taken_at
    frame_paths, frames = {}, {}
    for g in groups.values():
        item = g.images[0][0]  # 締めた時の1枚
        try:
            data = frame_jpg(data_by_key[item.key])
        except Exception as e:
            print(f"  ※ {item.name} を画像にできませんでした（{e}）")
            continue
        rel = f"frames/{record_id}_{item.taken_at:%H%M%S}.jpg"
        frame_paths[item.key], frames[rel] = rel, data

    record = build_record(
        record_id=record_id, vessel=vessel, groups=list(groups.values()),
        brands=masters["brands"], frame_paths=frame_paths, as_of=as_of,
    )
    print(f"\nAPI を呼んだ回数：{reader.calls} 回")

    if args.dry_run:
        print(json.dumps(record, ensure_ascii=False, indent=2))
        return
    write_record(record, frames, args.latest)
    print_notes(record["review_notes"])
    print_check_url(record_id)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
