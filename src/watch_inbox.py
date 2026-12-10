"""ライブモード：inbox を監視し、届いた動画を処理して箱のQRの先（latest.json）に公開する。

使い方:
    python src/watch_inbox.py                       # 監視を始める（Ctrl+C で止める）
    python src/watch_inbox.py --no-push             # GitHub に上げずに latest.json まで（リハーサル用）
    python src/watch_inbox.py --once <動画のパス>   # 1本だけ処理する（USB で PC に移したときの予備）
    python src/watch_inbox.py --vessel V002         # 船ID（既定は config/demo.json の live_vessel_id。無ければ V001）
    python src/watch_inbox.py --no-tally            # 会場の合計（tally.json）に足さない（OFF にするとき）
    python src/watch_inbox.py --no-landings         # 水揚げを探さない。今までどおり「その他」だけ（OFF にするとき）
    python src/watch_inbox.py --no-place            # 発話から水揚げした地区を探さない。地区はいつも船台帳の district（OFF にするとき）

- inbox の場所は .env の INBOX_DIR（例：G:\\マイドライブ\\fish-demo\\inbox）
- 3秒ごとに見る（Google ドライブのフォルダなので OS の通知は使わない）。対象は .mp4
- 起動したときにすでにある動画は処理しない。処理した動画は output/watch_state.json に残し、二度処理しない
  （失敗した動画も「失敗」として残し、自動ではやり直さない。直したら --once でやり直す）
- 大きさが --settle 秒（既定10）変わらず、開けるようになったら、output/<動画名>/ に丸ごとコピーしてから処理する
  （ストリーミングのドライブは、大きさが先に見えて中身があとから降りてくることがあるため。
    コピーは元のファイル名のまま置く。ファイル名の日時が録画の開始時刻になり、出力先も output/<動画名>/ になるため）
- inbox の動画は消したり動かしたりしない（ドライブの同期で消えてしまうため）
- 処理は既存のスクリプトを順に呼ぶ：run_step1.py → process_video.py --mode live → tally.py <記録ID>
  → switch_mode.py live <記録ID> --push（tally.json も一緒に push される）
  tally.py が失敗しても、ログに残して latest.json の更新と push は続ける
  水揚げだけの記録（締めも「その他」も無い）は latest.json を変えず、tally.py <記録ID> --push で会場の合計だけを公開する
  （--as-of・--cooling は付けない。確認（certify）も付けない。画面には「確認前」と出る）
- 失敗したら latest.json は変えずに、その動画はやめて監視を続ける。子の出力は全部 output/<動画名>/watch.log に残す
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_record import LATEST, LIVE, ROOT  # noqa: E402
from claude_client import load_dotenv  # noqa: E402
from process_video import NO_KILL_MESSAGE, load_segments  # noqa: E402

SRC = ROOT / "src"
OUTPUT = ROOT / "output"
STATE = OUTPUT / "watch_state.json"
CONFIG = ROOT / "config" / "demo.json"
POLL_S = 3
COPY_TRIES = 3
PREPARED_HINT = "事前モードに戻すなら：python src/switch_mode.py prepared --push"

# PC の画面に出す段階（完了を除く）
STAGES = ["動画が届きました", "同期の完了を待っています", "動画を取り込んでいます", "声を文字にしています",
          "温度を読んでいます", "紹介文を作っています", "会場の合計に足しています", "公開しています"]


class StageFailed(Exception):
    def __init__(self, stage: str, message: str):
        super().__init__(message)
        self.stage = stage


def now() -> str:
    return datetime.now().strftime("%H:%M:%S")


def say(text: str = "") -> None:
    print(text, flush=True)


# ---- 処理済みの記録 ----

def load_state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"videos": {}}


def save_state(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def mark(state: dict, video: Path, status: str, **extra) -> None:
    state["videos"][video.name.lower()] = {"name": video.name, "status": status,
                                           "at": datetime.now().isoformat(timespec="seconds"), **extra}
    save_state(state)


# ---- 監視 ----

def is_target(p: Path) -> bool:
    n = p.name
    return p.suffix.lower() == ".mp4" and not n.startswith("~") and not n.lower().endswith(".tmp") and p.is_file()


def list_videos(inbox: Path) -> list[Path]:
    try:
        return [p for p in inbox.iterdir() if is_target(p)]
    except OSError:
        return []


def size_of(p: Path) -> int | None:
    try:
        return p.stat().st_size
    except OSError:
        return None


def can_open(p: Path) -> bool:
    try:
        with open(p, "rb") as f:
            f.read(1024)
        return True
    except OSError:
        return False


def wait_settled(video: Path, settle: float) -> bool:
    """大きさが settle 秒変わらず、開けるようになるまで待つ。ファイルが消えたら False"""
    last, since = None, time.time()
    while True:
        size = size_of(video)
        if size is None:
            return False
        if size != last:
            if last is not None:
                say(f"    {now()}  大きさが変わりました：{size:,} バイト")
            last, since = size, time.time()
        elif size > 0 and time.time() - since >= settle and can_open(video):
            say(f"    大きさ {size:,} バイトで {settle:g} 秒変わらず、開けることを確かめました")
            return True
        time.sleep(min(POLL_S, settle) if settle > 0 else 0.5)


def copy_in(video: Path) -> Path:
    """output/<動画名>/<元のファイル名> に丸ごとコピーする。大きさが合わなければ OSError"""
    dest = OUTPUT / video.stem / video.name
    if dest.resolve() == video.resolve():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    shutil.copy2(video, part)
    want, got = size_of(video), size_of(part)
    if want != got:
        part.unlink(missing_ok=True)
        raise OSError(f"コピーの大きさが合いません（元 {want} バイト、コピー {got} バイト）")
    os.replace(part, dest)
    return dest


# ---- 進み具合の表示 ----

class Progress:
    def __init__(self, video: Path):
        self.video = video
        self.t0 = time.time()
        self.current: str | None = None
        self.started = 0.0
        self.times: list[tuple[str, float]] = []

    def stage(self, name: str) -> None:
        self.end_stage()
        self.current, self.started = name, time.time()
        n = STAGES.index(name) + 1
        say()
        say("=" * 60)
        say(f"  [{n}/{len(STAGES)}] {name}    （{now()}）")
        say("=" * 60)

    def end_stage(self) -> None:
        if self.current:
            sec = time.time() - self.started
            self.times.append((self.current, sec))
            say(f"  └ {self.current}：{sec:.0f} 秒")
            self.current = None

    def summary(self) -> None:
        self.end_stage()
        say("-" * 60)
        for name, sec in self.times:
            say(f"  {name:<16}{sec:6.0f} 秒")
        say(f"  {'合計':<16}{time.time() - self.t0:6.0f} 秒")
        say("-" * 60)


# ---- 子のスクリプトを呼ぶ ----

# 画面に出さない行（細かすぎる・同じことを watch_inbox が出す）
HIDE = [re.compile(p) for p in (
    r"^\d\. ", r"^書き出し", r"^\s*モデル .* を読み込みます", r"^API を呼ぶ回数", r"^API を呼んだ回数",
    r"^画面で確かめる", r"^\s*$", r"^\(--push", r"^（--push", r"^push したら", r"^反映まで", r"^結果:",
)]


def run_child(prog: Progress, args: list[str], log, markers: dict[str, str] | None = None) -> list[str]:
    """子のスクリプトを動かし、出力を1行ずつ表示（大事な行だけ）・ログに残す。markers の行が来たら段階を進める"""
    cmd = [sys.executable, "-u", str(SRC / args[0]), *args[1:]]
    log.write(f"\n$ {' '.join(cmd)}\n")
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
    p = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         encoding="utf-8", errors="replace", env=env)
    lines: list[str] = []
    for raw in p.stdout:
        line = raw.rstrip("\n")
        lines.append(line)
        log.write(line + "\n")
        log.flush()
        for prefix, stage in (markers or {}).items():
            if line.startswith(prefix) and prog.current != stage:
                prog.stage(stage)
        if not any(h.search(line) for h in HIDE):
            say("    " + line.strip())
    p.wait()
    if p.returncode != 0:
        tail = [l for l in lines if l.strip()][-6:]
        raise StageFailed(prog.current or "", "\n".join(tail) or f"終了コード {p.returncode}")
    return lines


def record_id_from(lines: list[str]) -> str | None:
    for line in lines:
        m = re.search(r"records[\\/]live[\\/](R[^\\/\s]+)\.json", line)
        if m:
            return m.group(1)
    newest = sorted(LIVE.glob("*.json"), key=lambda p: p.stat().st_mtime) if LIVE.exists() else []
    return newest[-1].stem if newest else None


def latest_mode() -> str | None:
    try:
        return json.loads(LATEST.read_text(encoding="utf-8")).get("data_mode")
    except (OSError, ValueError, AttributeError):
        return None


# ---- 1本を処理する ----

def process(video: Path, args, state: dict, wait: bool) -> bool:
    prog = Progress(video)
    prog.stage("動画が届きました")
    say(f"    {video.name}（{(size_of(video) or 0):,} バイト）")
    switched = False
    try:
        # 同期の完了を待つ → コピー（失敗したら待つところに戻る。3回まで）
        local = None
        for attempt in range(1, COPY_TRIES + 1):
            prog.stage("同期の完了を待っています")
            if wait or attempt > 1:
                if attempt > 1:
                    say(f"    少し待ってからやり直します（{attempt}/{COPY_TRIES} 回目）")
                    time.sleep(max(args.settle, POLL_S))
                if not wait_settled(video, args.settle):
                    raise StageFailed(prog.current, "動画が見つからなくなりました（inbox から消えた？）")
            elif not can_open(video):
                raise StageFailed(prog.current, "動画を開けません")
            prog.stage("動画を取り込んでいます")
            try:
                local = copy_in(video)
                say(f"    取り込み先：{local.relative_to(ROOT)}")
                break
            except OSError as e:
                say(f"    取り込みに失敗しました：{e}")
        if local is None:
            raise StageFailed("動画を取り込んでいます", f"{COPY_TRIES} 回やっても取り込めませんでした")

        log_path = local.parent / "watch.log"
        with open(log_path, "a", encoding="utf-8") as log:
            log.write(f"\n===== {datetime.now().isoformat(timespec='seconds')} {video} =====\n")
            prog.stage("声を文字にしています")
            run_child(prog, ["run_step1.py", str(local)], log)
            # 声が1つも無ければここで止める（API を呼ばずに済む）。締めの言葉が無くても、魚の名前があれば
            # process_video.py が締め方「その他」で記録を作る。魚の名前も無ければ process_video.py が止める
            if not load_segments(local.parent):
                raise StageFailed(prog.current, NO_KILL_MESSAGE + "（声が聞き取れていません）")

            prog.stage("温度を読んでいます")
            pv = ["process_video.py", str(local.parent), "--vessel", args.vessel, "--mode", "live"]
            lines = run_child(prog, pv + (["--no-landings"] if args.no_landings else []) + (["--no-place"] if args.no_place else []),
                              log, markers={"5. ": "紹介文を作っています"})
            record_id = record_id_from(lines)
            if not record_id:
                raise StageFailed(prog.current, "記録ID が分かりません（docs/records/live/ に記録がありません）")

            # 水揚げだけの記録（events が空）は箱のQRの先にしない（空の画面になるため）。会場の合計だけを公開する
            landing_only = not _events_of(record_id)
            if not args.no_tally:
                prog.stage("会場の合計に足しています")
                tl = ["tally.py", record_id] + (["--push"] if landing_only and not args.no_push else [])
                try:
                    run_child(prog, tl, log)
                except StageFailed as e:  # 失敗しても公開は続ける
                    say("    !! 会場の合計に足せませんでした（公開は続けます）")
                    for line in str(e).splitlines():
                        say(f"       {line}")
                    log.write(f"[tally.py の失敗] {e}\n")
            if landing_only:
                prog.summary()
                if args.no_tally:
                    say(f"完了：{record_id} は水揚げだけの記録です。latest.json は変えていません"
                        "（--no-tally のため会場の合計にも足していません）")
                else:
                    say(f"完了：{record_id} は水揚げだけの記録なので、会場の合計にだけ足しました（latest.json は変えていません）"
                        + ("（--no-push のため GitHub には上げていません）" if args.no_push else "。1分ほどでダッシュボードに反映"))
                mark(state, video, "done", record_id=record_id, landing_only=True, seconds=round(time.time() - prog.t0))
                return True

            prog.stage("公開しています")
            sw = ["switch_mode.py", "live", record_id] + ([] if args.no_push else ["--push"])
            try:
                run_child(prog, sw, log)
            except StageFailed:
                switched = latest_mode() == "live" and _latest_id() == record_id
                raise
        prog.summary()
        if args.no_push:
            say(f"完了：latest.json を {record_id} にしました（--no-push のため GitHub には上げていません）")
            say("  画面で確かめる：python src/serve.py を起動して http://localhost:8000/record.html?id=latest")
        else:
            say("完了：箱のQRを読んでください（1分ほどで反映）")
        mark(state, video, "done", record_id=record_id, seconds=round(time.time() - prog.t0))
        return True
    except StageFailed as e:
        prog.end_stage()
        say()
        say(f"!! 失敗しました：「{e.stage}」の段階")
        for line in str(e).splitlines():
            say(f"   {line}")
        if switched:
            say("   latest.json はこの動画の記録に書き換え済みですが、GitHub への push に失敗しました")
            say(f"   {PREPARED_HINT}")
        elif latest_mode() == "live":
            say("   latest.json は変えていません（前のライブの記録を表示しています）")
            say(f"   {PREPARED_HINT}")
        else:
            say("   latest.json は変えていません。事前モードのままです。戻す必要はありません")
        say(f"   やり直すとき：python src/watch_inbox.py --once \"{video}\"")
        mark(state, video, "failed", stage=e.stage, error=str(e).splitlines()[-1] if str(e) else "")
        return False


def _events_of(record_id: str) -> list:
    try:
        return json.loads((LIVE / f"{record_id}.json").read_text(encoding="utf-8")).get("events") or []
    except (OSError, ValueError, AttributeError):
        return [None]  # 読めなければ今までどおり switch_mode.py に任せる（そこで点検して止まる）


def _latest_id() -> str | None:
    try:
        return json.loads(LATEST.read_text(encoding="utf-8")).get("record_id")
    except (OSError, ValueError, AttributeError):
        return None


# ---- 起動 ----

def default_vessel() -> str:
    try:
        return json.loads(CONFIG.read_text(encoding="utf-8")).get("live_vessel_id") or "V001"
    except (OSError, ValueError):
        return "V001"


def watch(args) -> None:
    load_dotenv()
    inbox_s = os.environ.get("INBOX_DIR", "").strip()
    if not inbox_s:
        raise SystemExit(".env に INBOX_DIR（例：INBOX_DIR=G:\\マイドライブ\\fish-demo\\inbox）を書いてください")
    inbox = Path(inbox_s)
    if not inbox.is_dir():
        raise SystemExit(f"INBOX_DIR のフォルダがありません：{inbox}（パソコン版 Google ドライブが動いているか確かめてください）")

    state = load_state()
    existing = list_videos(inbox)
    for v in existing:
        if v.name.lower() not in state["videos"]:
            mark(state, v, "existing")
    say(f"監視を始めます：{inbox}")
    say(f"  船ID {args.vessel}、{'push しない（リハーサル）' if args.no_push else 'GitHub に push する'}、"
        f"同期の完了を {args.settle:g} 秒待つ。起動時にあった動画 {len(existing)} 本は処理しません")
    say("  止めるときは Ctrl+C")
    waiting_shown = False
    while True:
        new = [v for v in list_videos(inbox) if v.name.lower() not in state["videos"]]
        if new:
            new.sort(key=lambda p: p.stat().st_mtime if p.exists() else 0)
            process(new[0], args, state, wait=True)
            waiting_shown = False
            continue
        if not waiting_shown:
            say(f"\n{now()}  次の動画を待っています…（{inbox}）")
            waiting_shown = True
        time.sleep(POLL_S)


def main() -> None:
    ap = argparse.ArgumentParser(description="inbox を監視し、届いた動画を処理してライブモードで公開する")
    ap.add_argument("--once", metavar="動画", help="この動画を1本だけ処理して終わる（USB で移したときなど）")
    ap.add_argument("--vessel", default=default_vessel(), help="船ID（既定は config/demo.json の live_vessel_id。無ければ V001）")
    ap.add_argument("--no-push", action="store_true", help="GitHub に上げずに latest.json まで（リハーサル用）")
    ap.add_argument("--no-tally", action="store_true", help="会場の合計（docs/records/tally.json）に足さない")
    ap.add_argument("--no-landings", action="store_true", help="水揚げを探さない（process_video.py に --no-landings を渡す）")
    ap.add_argument("--no-place", action="store_true",
                    help="発話から水揚げした地区を探さない（process_video.py に --no-place を渡す）")
    ap.add_argument("--settle", type=float, default=10.0, help="大きさが何秒変わらなければ同期が終わったとみなすか（既定 10）")
    args = ap.parse_args()
    try:
        if args.once:
            video = Path(args.once)
            if not video.is_file():
                raise SystemExit(f"動画がありません：{video}")
            sys.exit(0 if process(video, args, load_state(), wait=False) else 1)
        watch(args)
    except KeyboardInterrupt:
        say("\n止めました")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
