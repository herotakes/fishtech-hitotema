"""記録に、漁師の確認と漁協のお墨付きを付ける（または外す）。

使い方:
    python src/certify.py R20261201-V001-02            # 漁師の確認と漁協のお墨付きを両方付ける
    python src/certify.py R20261201-V001-02 --fisher   # 漁師の確認だけ
    python src/certify.py R20261201-V001-02 --coop     # 漁協のお墨付きだけ
    python src/certify.py R20261201-V001-02 --undo     # 外す（確認前に戻す）

- docs/records/prepared/<記録ID>.json（無ければ live/<記録ID>.json）を直す。latest.json が同じ記録なら、そちらもそろえて直す
- 両方そろうと、AI が作った紹介文の印（text_generated.reviewed）も確認済みになり、画面の印が「確認済み」に変わる
- 要確認（review_notes）が残っていても付けられる（人が確かめた前提）。残っている件数は表示する
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_record import LATEST, ROOT, find_record, print_check_url  # noqa: E402
from image_sources.base import JST  # noqa: E402


def apply(record: dict, fisher: bool, coop: bool, value: bool) -> None:
    if fisher:
        record["confirmed_by_fisher"] = value
    if coop:
        record["certified_by_coop"] = value
    gen = record.get("text_generated")
    if isinstance(gen, dict):
        both = bool(record.get("confirmed_by_fisher")) and bool(record.get("certified_by_coop"))
        gen["reviewed"] = both
        if both:
            gen["reviewed_at"] = datetime.now(JST).isoformat(timespec="seconds")
        else:
            gen.pop("reviewed_at", None)


def main() -> None:
    ap = argparse.ArgumentParser(description="記録に漁師の確認と漁協のお墨付きを付ける")
    ap.add_argument("record_id", help="記録ID（例：R20261201-V001-02）")
    ap.add_argument("--fisher", action="store_true", help="漁師の確認だけ")
    ap.add_argument("--coop", action="store_true", help="漁協のお墨付きだけ")
    ap.add_argument("--undo", action="store_true", help="外す（確認前に戻す）")
    args = ap.parse_args()
    fisher, coop = (args.fisher, args.coop) if (args.fisher or args.coop) else (True, True)

    path = find_record(args.record_id)
    if path is None:
        raise SystemExit(f"記録がありません: docs/records/prepared/ にも live/ にも {args.record_id}.json が無い")
    targets = [path]
    if LATEST.exists() and json.loads(LATEST.read_text(encoding="utf-8")).get("record_id") == args.record_id:
        targets.append(LATEST)

    for p in targets:
        record = json.loads(p.read_text(encoding="utf-8"))
        apply(record, fisher, coop, not args.undo)
        p.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"書き換え: {p.relative_to(ROOT)}")

    print(f"漁師の確認：{'済' if record['confirmed_by_fisher'] else '前'}　漁協のお墨付き：{'済' if record['certified_by_coop'] else '前'}")
    left = len(record.get("review_notes") or [])
    if left and not args.undo:
        print(f"※ 要確認が {left} 件残っています（記録の review_notes）。確かめてから付けたか、見直してください")
    print_check_url(args.record_id)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
