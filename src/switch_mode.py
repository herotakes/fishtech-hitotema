"""デモのモード（事前モード／ライブモード）を切り替える。箱のQRの先（docs/records/latest.json）に記録をコピーする。

使い方:
    python src/switch_mode.py status                     # 今の latest.json の中身を表示する
    python src/switch_mode.py prepared                   # 事前モード（config/demo.json の prepared_record_id）
    python src/switch_mode.py prepared R20261201-V001-01 # 事前モード（記録IDを指定）
    python src/switch_mode.py live                       # ライブモード（docs/records/live/ の一番新しい記録）
    python src/switch_mode.py live R20261212-V001-03     # ライブモード（記録IDを指定）
    python src/switch_mode.py prepared --push            # 切り替えて GitHub に反映する（ライブで失敗したときはこれだけで戻す）

- コピーする前に記録を点検する。だめなら latest.json を変えずに止める
- 上書き前の latest.json は output/latest_backup/ に時刻つきで残す
- --push は latest.json と、その記録が使う画像だけをコミットして push する（ほかのファイルは add しない）
  会場の合計（docs/records/tally.json。src/tally.py が作る）があれば、それも一緒にコミットする
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_record import DOCS, LATEST, LIVE, PREPARED, ROOT  # noqa: E402
from image_sources.base import JST  # noqa: E402

CONFIG = ROOT / "config" / "demo.json"
TALLY = DOCS / "records" / "tally.json"  # 会場の合計（tally.py）。あれば --push に含める
BACKUP = ROOT / "output" / "latest_backup"
SITE_URL = "https://herotakes.github.io/fishtech-hitotema/record.html?id=latest"
MODE_NAME = {"prepared": "事前モード", "live": "ライブモード"}


class CheckError(Exception):
    pass


# ---- 記録を選ぶ・点検する ----

def pick_record(mode: str, record_id: str | None) -> Path:
    folder = PREPARED if mode == "prepared" else LIVE
    if record_id:
        path = folder / f"{record_id}.json"
        if not path.exists():
            raise CheckError(f"記録がありません: {path.relative_to(ROOT)}")
        return path
    if mode == "prepared":
        try:
            rid = json.loads(CONFIG.read_text(encoding="utf-8"))["prepared_record_id"]
        except (OSError, ValueError, KeyError) as e:
            raise CheckError(f"{CONFIG.relative_to(ROOT)} の prepared_record_id を読めません（{e}）")
        return pick_record(mode, rid)
    records = sorted(folder.glob("*.json"), key=lambda p: p.stat().st_mtime) if folder.exists() else []
    if not records:
        raise CheckError(f"{folder.relative_to(ROOT)} に記録がありません（ライブの処理が終わっていない？）")
    return records[-1]


def frames_of(record: dict) -> list[str]:
    """記録が使う画像（docs/ からの相対パス）"""
    return [e["thermal_frame"] for e in record.get("events") or [] if e.get("thermal_frame")]


def check(path: Path, mode: str) -> dict:
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise CheckError(f"JSON として読めません: {path.relative_to(ROOT)}（{e}）")
    if not isinstance(record, dict):
        raise CheckError("記録の形がおかしい（JSON のいちばん外がオブジェクトでない）")
    missing = [k for k in ("record_id", "vessel_id", "data_mode") if not record.get(k)]
    if missing:
        raise CheckError(f"必要な項目がありません: {', '.join(missing)}")
    if record["record_id"] != path.stem:
        raise CheckError(f"ファイル名（{path.stem}）と record_id（{record['record_id']}）が違います")
    if record["data_mode"] != mode:
        raise CheckError(f"data_mode が「{record['data_mode']}」です（{mode} に切り替えようとしている）")
    lost = [f for f in frames_of(record) if not (DOCS / f).is_file()]
    if lost:
        raise CheckError("thermal_frame の画像が docs/ にありません: " + ", ".join(lost))
    return record


# ---- 表示 ----

def describe(record: dict, path: Path) -> list[str]:
    brands = []
    for e in record.get("events") or []:
        name = e.get("brand_name") or "銘柄 要確認"
        brands.append(f"{name}{str(e['count']) + '本' if e.get('count') else ''}（{e.get('action') or '締め方 要確認'}）")
    gen = (record.get("text_generated") or {}).get("generated_at")
    made = f"{gen}（紹介文を作った時刻）" if gen else \
        f"{datetime.fromtimestamp(path.stat().st_mtime, JST).isoformat(timespec='seconds')}（latest.json の更新時刻）"
    return [
        f"記録ID    ：{record.get('record_id')}",
        f"data_mode ：{record.get('data_mode')}（{MODE_NAME.get(record.get('data_mode'), '不明')}）",
        f"船ID      ：{record.get('vessel_id')}",
        f"銘柄      ：{'、'.join(brands) or 'なし'}",
        f"作った時刻：{made}",
        f"確認      ：漁師 {'済' if record.get('confirmed_by_fisher') else '前'}／漁協 {'済' if record.get('certified_by_coop') else '前'}",
    ]


def status() -> None:
    if not LATEST.exists():
        print(f"{LATEST.relative_to(ROOT)} がありません")
        return
    try:
        record = json.loads(LATEST.read_text(encoding="utf-8"))
    except ValueError as e:
        print(f"{LATEST.relative_to(ROOT)} を JSON として読めません（{e}）")
        return
    print(f"今の箱のQRの先（{LATEST.relative_to(ROOT)}）")
    for line in describe(record, LATEST):
        print("  " + line)


# ---- push ----

def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")


def push(record: dict, mode: str) -> bool:
    paths = [LATEST.relative_to(ROOT).as_posix()] + [f"docs/{f}" for f in frames_of(record)]
    if TALLY.is_file():
        paths.append(TALLY.relative_to(ROOT).as_posix())
    r = git("add", "--", *paths)
    if r.returncode != 0:
        print(f"git add に失敗しました:\n{r.stderr.strip()}")
        return False
    if git("diff", "--cached", "--quiet", "--", *paths).returncode == 0:
        print("latest.json と画像（と会場の合計）は前のコミットと同じなので、コミットしません（push だけする）")
    else:
        # パスを指定してコミットする（ほかに add 済みのファイルがあっても混ぜない）
        r = git("commit", "-q", "-m", f"{MODE_NAME[mode]}に切り替え：{record['record_id']}", "--", *paths)
        if r.returncode != 0:
            print(f"git commit に失敗しました:\n{(r.stderr or r.stdout).strip()}")
            return False
        print(f"コミット：{MODE_NAME[mode]}に切り替え：{record['record_id']}（{', '.join(paths)}）")
    r = git("push")
    if r.returncode != 0:
        err = r.stderr.strip()
        print(f"push に失敗しました（latest.json は書き換え済み）:\n{err}")
        if any(w in err for w in ("rejected", "fetch first", "non-fast-forward")):
            print("リモートの方が新しいため断られました。git pull してからもう一度実行してください")
        return False
    print("push しました")
    return True


# ---- 切り替え ----

def switch(mode: str, record_id: str | None, do_push: bool) -> int:
    try:
        path = pick_record(mode, record_id)
        record = check(path, mode)
    except CheckError as e:
        print(f"切り替えをやめました（latest.json は変えていません）：{e}")
        return 1

    if LATEST.exists():
        BACKUP.mkdir(parents=True, exist_ok=True)
        backup = BACKUP / f"latest_{datetime.now(JST):%Y%m%d-%H%M%S}.json"
        shutil.copyfile(LATEST, backup)
        print(f"バックアップ：{backup.relative_to(ROOT)}")
    shutil.copyfile(path, LATEST)
    print(f"{MODE_NAME[mode]}に切り替えました：{path.relative_to(ROOT)} → {LATEST.relative_to(ROOT)}")
    for line in describe(record, LATEST):
        print("  " + line)

    if do_push:
        ok = push(record, mode)
        if not ok:
            return 1
        print(f"\n反映まで1分前後。確かめるURL：{SITE_URL}")
    else:
        print("\n（--push を付けていないので、GitHub にはまだ反映していません）")
        print(f"push したら反映まで1分前後。確かめるURL：{SITE_URL}")
    return 0


def main() -> None:
    ap = argparse.ArgumentParser(description="デモのモード（事前／ライブ）を切り替える")
    ap.add_argument("mode", choices=["prepared", "live", "status"], help="prepared / live / status")
    ap.add_argument("record_id", nargs="?", help="記録ID（省くと prepared は config/demo.json、live は一番新しいもの）")
    ap.add_argument("--push", action="store_true", help="latest.json と画像だけをコミットして push する")
    args = ap.parse_args()
    if args.mode == "status":
        status()
        return
    sys.exit(switch(args.mode, args.record_id, args.push))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
