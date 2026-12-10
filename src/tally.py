"""会場の合計（足し上げ）：記録（JSON）1つの魚を docs/records/tally.json に足す。漁獲量ダッシュボード（catch_live.html）が読む。

使い方:
    python src/tally.py R20261212-V001-03            # 記録を足す（live/ → prepared/ の順に探す。JSON のパスでもよい）
    python src/tally.py R20261212-V001-03 --dry-run  # 書かずに、足すものを表示する
    python src/tally.py R20261212-V001-03 --push     # 足して、tally.json だけをコミットして push する
    python src/tally.py --reset --push               # 空にする（本番の朝に使う）

足すもの:
- 締めの記録（events。kind "kill"）：締めのときに言った本数。本数が null なら「1本」として足し、count_assumed: true を付ける
  締め方「その他」（締めたかどうか要確認。量を言わなかった魚）は足さない
- 水揚げ（landings。kind "landing"）：言った量と単位（"本" / "kg"。それ以外の単位や量が無いものも残すが、画面の合計には入れない）
- 同じ記録IDは二度足さない（締めた魚を最後に言い直したものは、別の記録として足される。会場の注意書きで案内する）
- 地区：記録の events／landings の district・district_source（声から "spoken"／船台帳から "vessel"）をそのまま書く。
  前に作った記録で district が無ければ、船台帳の district（"vessel"）
- キロへの換算（「本」→ kg）は画面でする（data/catch_mock.json の species の kg_per_piece）。ここでは言ったままの量を残す
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_record import DATA, DOCS, LIVE, PREPARED, ROOT  # noqa: E402
from image_sources.base import JST  # noqa: E402

TALLY = DOCS / "records" / "tally.json"
OTHER_KIND = "その他"  # process_video.py と同じ
LANDING_ACTION = "水揚げ"


def now_iso() -> str:
    return datetime.now(JST).isoformat(timespec="seconds")


def empty() -> dict:
    return {"updated_at": now_iso(), "records": [], "items": []}


def load_tally() -> dict:
    if not TALLY.exists():
        return empty()
    try:
        t = json.loads(TALLY.read_text(encoding="utf-8"))
    except ValueError as e:
        raise SystemExit(f"{TALLY.relative_to(ROOT)} が JSON として読めません（{e}）。--reset で作り直せます")
    if not isinstance(t, dict) or not isinstance(t.get("records"), list) or not isinstance(t.get("items"), list):
        raise SystemExit(f"{TALLY.relative_to(ROOT)} の形がおかしい（records・items が無い）。--reset で作り直せます")
    return t


def find_record(arg: str) -> dict:
    p = Path(arg)
    candidates = [p] if p.suffix == ".json" else [LIVE / f"{arg}.json", PREPARED / f"{arg}.json"]
    for c in candidates:
        if c.is_file():
            return json.loads(c.read_text(encoding="utf-8"))
    raise SystemExit(f"記録が見つかりません: {arg}（docs/records/live/ と prepared/ を探しました）")


def items_of(record: dict) -> list[dict]:
    vessels = {v["vessel_id"]: v for v in json.loads((DATA / "vessels.json").read_text(encoding="utf-8"))}
    vessel = vessels.get(record.get("vessel_id")) or {}
    base = {"record_id": record["record_id"], "vessel_id": record.get("vessel_id")}

    def place(x: dict) -> dict:
        # 水揚げした地区：記録にあればそれ（声から／船台帳から）。前に作った記録で無ければ船台帳の district
        if "district" in x:
            return {"district": x.get("district"), "district_source": x.get("district_source") or "vessel"}
        return {"district": vessel.get("district"), "district_source": "vessel"}

    items = []
    for e in record.get("events") or []:
        if e.get("action") == OTHER_KIND:
            continue  # 締めたかどうか要確認のため足さない
        count = e.get("count")
        items.append({**base, **place(e), "kind": "kill", "action": e.get("action"), "brand_cd": e.get("brand_cd"),
                      "brand_heard": e.get("brand_heard"), "quantity": count if count else 1, "unit": "本",
                      "count_assumed": not count, "time": e.get("time")})
    for la in record.get("landings") or []:
        items.append({**base, **place(la), "kind": "landing", "action": LANDING_ACTION, "brand_cd": la.get("brand_cd"),
                      "brand_heard": la.get("brand_heard"), "quantity": la.get("quantity"), "unit": la.get("unit"),
                      "count_assumed": False, "time": la.get("time")})
    return items


def describe(item: dict) -> str:
    q = item["quantity"]
    amount = f"{q}{'キロ' if item['unit'] == 'kg' else item['unit'] or ''}" if q is not None else "量 要確認"
    if item["count_assumed"]:
        amount = "1本（本数 要確認）"
    src = "声から" if item.get("district_source") == "spoken" else "船台帳"
    return (f"  {(item['time'] or '')[11:16]}  {item['action'] or '締め方 要確認'}  "
            f"{item['brand_heard'] or item['brand_cd'] or '魚 要確認'}  {amount}  {item.get('district') or '地区 未登録'}（{src}）")


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")


def push(message: str) -> bool:
    path = TALLY.relative_to(ROOT).as_posix()
    r = git("add", "--", path)
    if r.returncode != 0:
        print(f"git add に失敗しました:\n{r.stderr.strip()}")
        return False
    if git("diff", "--cached", "--quiet", "--", path).returncode == 0:
        print("tally.json は前のコミットと同じなので、コミットしません（push だけする）")
    else:
        r = git("commit", "-q", "-m", message, "--", path)  # tally.json だけをコミットする
        if r.returncode != 0:
            print(f"git commit に失敗しました:\n{(r.stderr or r.stdout).strip()}")
            return False
        print(f"コミット：{message}（{path}）")
    r = git("push")
    if r.returncode != 0:
        err = r.stderr.strip()
        print(f"push に失敗しました（tally.json は書き換え済み）:\n{err}")
        if any(w in err for w in ("rejected", "fetch first", "non-fast-forward")):
            print("リモートの方が新しいため断られました。git pull してからもう一度実行してください")
        return False
    print("push しました")
    return True


def write(t: dict) -> None:
    TALLY.parent.mkdir(parents=True, exist_ok=True)
    TALLY.write_text(json.dumps(t, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"書き出し: {TALLY.relative_to(ROOT)}（記録 {len(t['records'])} 件・魚 {len(t['items'])} 件）")


def main() -> int:
    ap = argparse.ArgumentParser(description="記録の魚を会場の合計（docs/records/tally.json）に足す")
    ap.add_argument("record", nargs="?", help="記録ID（または記録の JSON のパス）")
    ap.add_argument("--reset", action="store_true", help="tally.json を空にする（本番の朝に使う）")
    ap.add_argument("--dry-run", action="store_true", help="書かずに、足すものを表示する")
    ap.add_argument("--push", action="store_true", help="tally.json だけをコミットして push する")
    args = ap.parse_args()

    if args.reset:
        if args.record:
            ap.error("--reset のときは記録IDを付けない")
        if args.dry_run:
            print("（--dry-run のため空にしていません）")
            return 0
        write(empty())
        return 0 if not args.push or push("会場の合計を空にする") else 1
    if not args.record:
        ap.error("記録ID を付けるか、--reset を付ける")

    record = find_record(args.record)
    t = load_tally()
    rid = record["record_id"]
    if rid in t["records"]:
        print(f"{rid} はもう足してあります（二度足さない）")
        return 0 if not args.push or push(f"会場の合計：{rid}") else 1
    items = items_of(record)
    print(f"{rid} から足すもの：{len(items)} 件" + ("" if items else "（締め・水揚げとも無い）"))
    for it in items:
        print(describe(it))
    skipped = sum(1 for e in record.get("events") or [] if e.get("action") == OTHER_KIND)
    if skipped:
        print(f"  （締め方「{OTHER_KIND}」の {skipped} 件は、締めたかどうか要確認のため足さない）")
    if args.dry_run:
        print("（--dry-run のため書き出していません）")
        return 0
    t["records"].append(rid)
    t["items"].extend(items)
    t["updated_at"] = now_iso()
    write(t)
    return 0 if not args.push or push(f"会場の合計：{rid}") else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
