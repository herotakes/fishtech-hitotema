"""処理の流れ 1：動画（mp4/mov）から、音声とコマを ffmpeg で取り出す。

使い方:
    python src/extract.py <動画のパス>
    python src/extract.py <動画のパス> --interval 0.5    # コマを 0.5 秒ごとに取り出す

出力（output/<動画名>/。output/ はコミットしない）:
    audio.wav            … 音声（16kHz・モノラル。文字起こし用）
    frames/t0012.04.jpg  … コマ。ファイル名の数字が「動画の先頭からの秒数」（コマの実際の時刻）
    video.json           … 動画の情報（長さ、録画の開始時刻、コマの一覧の作り方）

ffmpeg が見つからないときは、PATH か .env の FFMPEG_PATH（ffmpeg.exe のパス）を確かめる。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from image_sources.base import JST, time_from_filename  # noqa: E402
from read_temp import load_dotenv  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "output"

INSTALL_HINT = """ffmpeg が見つかりません。次のどれかで入れてください（入れたあと、ターミナルを開き直す）:
  winget install --id Gyan.FFmpeg -e --source winget
  または https://www.gyan.dev/ffmpeg/builds/ から zip を取って展開し、bin フォルダを PATH に足す
  または .env に FFMPEG_PATH=C:\\...\\bin\\ffmpeg.exe と書く"""


# ---- 共通（次の手順でも使う）----

def out_dir_for(video: Path) -> Path:
    """動画ごとの出力先：output/<動画名>/"""
    return OUTPUT / video.stem


def frame_name(t: float) -> str:
    """コマのファイル名。動画の先頭からの秒数が読めるようにする（例：12.04秒 → t0012.04.jpg）"""
    return f"t{t:07.2f}.jpg"


def find_tool(name: str) -> str:
    """ffmpeg / ffprobe の場所を探す。.env の FFMPEG_PATH → PATH → winget の入れ先 の順"""
    load_dotenv()
    if os.environ.get("FFMPEG_PATH"):
        p = Path(os.environ["FFMPEG_PATH"]).with_name(f"{name}.exe" if os.name == "nt" else name)
        if p.exists():
            return str(p)
    found = shutil.which(name)
    if found:
        return found
    # winget で入れた直後は、開いていたターミナルの PATH に入っていないことがある
    winget = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet"
    candidates = [winget / "Links" / f"{name}.exe", *sorted(winget.glob(f"Packages/*FFmpeg*/*/bin/{name}.exe"))]
    for p in candidates:
        if p.exists():
            return str(p)
    raise SystemExit(INSTALL_HINT)


def run(cmd: list[str]) -> str:
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise SystemExit(f"ffmpeg の実行に失敗しました:\n  {' '.join(cmd)}\n{r.stderr[-1500:]}")
    return r.stdout


# ---- 動画の情報 ----

def probe(video: Path) -> dict:
    out = run([find_tool("ffprobe"), "-v", "error", "-print_format", "json",
               "-show_format", "-show_streams", str(video)])
    info = json.loads(out)
    fmt = info.get("format", {})
    has_audio = any(s.get("codec_type") == "audio" for s in info.get("streams", []))
    return {
        "duration_s": round(float(fmt.get("duration", 0)), 3),
        "creation_time": (fmt.get("tags") or {}).get("creation_time"),
        "has_audio": has_audio,
    }


def recording_start(video: Path, info: dict) -> tuple[datetime | None, str]:
    """録画を始めた時刻（日本時間）と、どこから取ったか。手順8で動画内の秒数を実際の時刻にするのに使う。
    ファイル名の日時 → 動画の撮影情報（creation_time）→ ファイルの更新時刻−動画の長さ の順。
    """
    t = time_from_filename(video.name)  # 例：Screen_Recording_20261201-061432.mp4
    if t:
        return t, "filename"
    if info.get("creation_time"):
        try:
            t = datetime.fromisoformat(info["creation_time"].replace("Z", "+00:00")).astimezone(JST)
            if t.year > 2000:  # 撮影情報が空のとき 1970 年などになる
                return t, "creation_time"
        except ValueError:
            pass
    mtime = datetime.fromtimestamp(video.stat().st_mtime, JST)  # 録画を止めた時刻に近い
    return mtime - timedelta(seconds=info["duration_s"]), "file_time"


# ---- 取り出し ----

def extract(video: Path, interval: float = 1.0) -> Path:
    if not video.exists():
        raise SystemExit(f"動画がありません: {video}")
    out = out_dir_for(video)
    frames_dir = out / "frames"
    if frames_dir.exists():
        shutil.rmtree(frames_dir)  # 前の取り出しのコマが混ざらないように
    frames_dir.mkdir(parents=True)
    ffmpeg = find_tool("ffmpeg")
    info = probe(video)

    # 音声：16kHz・モノラル（Whisper が使う形）
    audio = out / "audio.wav"
    if info["has_audio"]:
        run([ffmpeg, "-y", "-v", "error", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000",
             "-c:a", "pcm_s16le", str(audio)])
    else:
        print("  ※ 動画に音声がありません（画面録画のマイク設定を確かめてください）")
        audio.unlink(missing_ok=True)

    # コマ：interval 秒の区切りを越えた最初のコマを選ぶ。選んだコマの実際の時刻を showinfo で受け取り、
    # 連番のファイルを「動画の先頭からの秒数」の名前に付け替える
    # （スマホの画面録画はコマの間隔が一定でないことがあるため、間隔から計算せず実際の時刻を使う）
    select = f"select='isnan(prev_selected_t)+gte(floor(t/{interval})-floor(prev_selected_t/{interval})\\,1)',showinfo"
    r = subprocess.run([ffmpeg, "-y", "-hide_banner", "-loglevel", "info", "-i", str(video), "-vf", select,
                        "-fps_mode", "passthrough", "-q:v", "3", "-start_number", "0", str(frames_dir / "%06d.jpg")],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise SystemExit(f"ffmpeg でコマを取り出せませんでした:\n{r.stderr[-1500:]}")
    times = [float(m) for m in re.findall(r"Parsed_showinfo.*?\bn:\s*\d+.*?pts_time:([\d.]+)", r.stderr)]
    files = sorted(frames_dir.glob("*.jpg"))
    if len(times) != len(files):
        raise SystemExit(f"コマの数（{len(files)}）と時刻の数（{len(times)}）が合いません")
    frames = []
    for p, t in zip(files, times):
        name = frame_name(t)
        p.rename(frames_dir / name)
        frames.append({"time_s": round(t, 2), "file": f"frames/{name}"})

    start, start_source = recording_start(video, info)
    meta = {
        "video": str(video.resolve()),
        "video_name": video.name,
        "duration_s": info["duration_s"],
        "recording_start": start.isoformat(timespec="seconds") if start else None,
        "recording_start_source": start_source,  # "filename" / "creation_time" / "file_time"（要確認）
        "audio": "audio.wav" if info["has_audio"] else None,
        "frame_interval_s": interval,
        "frames": frames,
        "extracted_at": datetime.now(JST).isoformat(timespec="seconds"),
    }
    (out / "video.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"  長さ {info['duration_s']} 秒、コマ {len(frames)} 枚、録画開始 {meta['recording_start']}（{start_source}）")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="動画から音声とコマを取り出す")
    ap.add_argument("video", help="動画のパス（mp4 / mov）")
    ap.add_argument("--interval", type=float, default=1.0, help="コマを取り出す間隔（秒。既定 1）")
    args = ap.parse_args()
    out = extract(Path(args.video), args.interval)
    print(f"書き出し: {out}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
