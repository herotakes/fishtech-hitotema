"""処理の流れ 4〜8：作業1の出力（output/<動画名>/events.json とコマ）から、画面が読む記録のJSONを1本作る。

使い方（先に python src/run_step1.py <動画> を実行しておく）:
    python src/process_video.py <動画> --vessel V001 --estimate        # API を呼ぶ回数だけ見る
    python src/process_video.py <動画> --vessel V001 --as-of 2026-12-02T05:00
    python src/process_video.py <動画> --vessel V001 --latest           # latest.json（箱のQRの先）にもコピーする
    python src/process_video.py <動画> --vessel V001 --dry-run          # 書き出さずに結果だけ見る（API は呼ぶ）
<動画> の代わりに output/<動画名> を渡してもよい。

流れ:
    4. 締めの発話の1〜4秒後のコマから、左上のパネルの温度を読む（Cen が主、R1 Avg が補助。中央値）
       --cooling を付けたときだけ、締めの後、次の締めか「終わり」まで一定の間隔（既定10秒）で Cen を読み、
       冷えていく様子（cooling）にする。締めの発話から5秒（手や包丁が映り込む）と、
       次の発話の直前5秒（次の魚が十字に入る）は使わない
    5. 発話から銘柄・本数を取り出す（Claude API。銘柄マスタの候補から選ばせる）。漁法は船台帳から
       締めの言葉が1つも無いときは、全部の発話から魚の名前を1回の問い合わせで探し、見つかればその発話の
       言い始めを締めた時刻とみなして、締め方「その他」（要確認）の締めを1つ作る。魚の名前も無ければ止める
       水揚げ：締め方の言葉は無いが、魚の名前と量（「イワシ 30キロ」「アジ 20本」）がある発話は、記録の landings に
       入れる（温度は読まない。events には入れない）。締めの文のほかに数字があるときだけ API に1回問い合わせる。
       締めの言葉が無い動画では、量のある発話を水揚げにし、残りの発話に魚の名前があれば今までどおり「その他」にする。
       --no-landings で水揚げを探さない（今までどおり）
       水揚げした地区：締め・水揚げの文に漁港名か市町名があれば、その地区（district_source "spoken"）。
       無ければ船台帳の district（"vessel"）。AI は使わず Python で照らし合わせる（src/place_names.py）。
       --no-place でいつも船台帳の district にする
    6. 仲卸・お店向けの紹介文を作る（Claude API。記録の事実だけから。AI が作った印を残す）
    7. 記録のJSONに書き出す（docs/records/prepared/<記録ID>.json、締めた時の画像は docs/frames/）
    8. 録画の開始時刻＋動画内の秒数で実際の時刻にする（開始時刻は --start で上書きできる）
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from ai_text import (CACHE_PATH as AI_CACHE, _NUMERAL as NUMERAL, extract_brands, find_fish,  # noqa: E402
                     find_landings, write_intro)
from build_record import (find_vessel, fishing_method_for, frame_jpg, iso, load_masters, method_name,  # noqa: E402
                          next_record_id, print_check_url, print_notes, record_shell, write_record)
from claude_client import ClaudeJSON  # noqa: E402
from extract import out_dir_for  # noqa: E402
from image_sources.base import JST  # noqa: E402
from place_names import load_index, resolve as resolve_place  # noqa: E402
from read_temp import PanelReading, TempReader, crop_thermal, parse_crop, summarize  # noqa: E402


# 締めの言葉が無く、魚の名前だけ聞こえたときの締め方
OTHER_KIND = "その他"
NO_KILL_MESSAGE = "締めが見つかりませんでした。魚の名前と締め方（例：「ブリ、神経締め」）を言って、もう一度撮ってください"


def load_segments(out: Path) -> list[dict]:
    """文字起こしの発話（id・始まりの秒数・文字）。文字が空のものは除く"""
    try:
        tr = json.loads((out / "transcript.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [{"id": s["id"], "start": s["start"], "text": s["text"]} for s in tr.get("segments", []) if s["text"].strip()]


def locate_heard(segment: dict, heard: str | None) -> tuple[float, str]:
    """発話の中で、聞こえた言葉（魚の名前と量）を言い始めた秒数と、それを含む1文。
    Whisper が続けて話した言葉を1つの発話にまとめることがあるため、単語ごとの秒数で探す。見つからなければ発話の始まりと全体"""
    import re
    from detect_events import _SENTENCE_END, char_times
    text, times = char_times(segment)
    whole = (segment["start"], segment["text"].strip())
    if not heard or not times:
        return whole
    keys = [heard.strip()] + [x for x in re.split(r"[、,，\s]+", heard.strip()) if x]
    pos = next((text.find(k) for k in keys if k and text.find(k) >= 0), -1)
    if pos < 0:
        return whole
    a = max((m.end() for m in _SENTENCE_END.finditer(text, 0, pos)), default=0)
    m = _SENTENCE_END.search(text, pos)
    return times[pos][0], text[a:m.end() if m else len(text)].strip()


def has_number_outside(segments: list[dict], kill_texts: list[str]) -> bool:
    """締めの文を除いた発話に、数字（量の候補）があるか。無ければ水揚げを探さない（API を呼ばない）"""
    import unicodedata
    for s in segments:
        text = s["text"]
        for k in kill_texts:
            if k:
                text = text.replace(k, " ")
        if NUMERAL.search(unicodedata.normalize("NFKC", text)):
            return True
    return False


def place_label(item: dict) -> str:
    src = {"spoken": "声から", "vessel": "船台帳"}.get(item.get("district_source"), "")
    return f"{item.get('district') or '地区 未登録'}（{src}）"


def parse_time(text: str) -> datetime:
    t = datetime.fromisoformat(text)
    return t if t.tzinfo else t.replace(tzinfo=JST)


def load_step1(arg: str) -> tuple[Path, dict, dict]:
    p = Path(arg)
    out = p if p.is_dir() else out_dir_for(p)
    ev_path, vid_path = out / "events.json", out / "video.json"
    if not ev_path.exists() or not vid_path.exists():
        raise SystemExit(f"{out} に events.json・video.json がありません（先に python src/run_step1.py <動画> を実行）")
    return out, json.loads(ev_path.read_text(encoding="utf-8")), json.loads(vid_path.read_text(encoding="utf-8"))


def nearest(frames: list[dict], t: float, within: float) -> dict | None:
    f = min(frames, key=lambda f: abs(f["time_s"] - t), default=None)
    return f if f and abs(f["time_s"] - t) <= within else None


# 冷えていく様子に使わない時間（秒）
COOLING_SKIP_AFTER_S = 5.0   # 締めの発話から：手や包丁が映り込むため
COOLING_SKIP_BEFORE_S = 5.0  # 次の発話（次の締め・「終わり」）の直前：次の魚が十字に入るため


# 締めた時の温度を読むコマ：締めの発話（締め方の言葉を言い始めた秒数）の何秒後から何秒後まで
KILL_FROM_S = 1.0
KILL_TO_S = 4.0


def plan_frames(kills: list[dict], frames: list[dict], next_starts: list[float],
                kill_from: float, kill_to: float, interval: float | None,
                skip_after: float = COOLING_SKIP_AFTER_S, skip_before: float = COOLING_SKIP_BEFORE_S) -> list[dict]:
    """締めごとに、温度を読むコマを決める。next_starts：締めごとの、次の発話（次の締めか「終わり」）の始まりの秒数

    締めた時の温度：締めの発話の kill_from〜kill_to 秒後のコマ（中央値を使う）
    冷えていく様子：interval が None なら読まない（既定）。interval 秒ごとのコマを読むが、
                    締めの発話から skip_after 秒と、次の発話の直前 skip_before 秒は使わない
    """
    plans = []
    for k, nxt in zip(kills, next_starts):
        t = k["time_s"]
        kill_frames = [f for f in frames if t + kill_from <= f["time_s"] <= t + kill_to] or \
                      [f for f in [nearest(frames, t + (kill_from + kill_to) / 2, 5.0)] if f]
        lo, hi = t + max(skip_after, kill_to), nxt - skip_before
        cooling, j = [], 1
        while interval and t + j * interval <= hi:
            f = nearest(frames, t + j * interval, max(1.0, interval / 2))
            if f and lo <= f["time_s"] <= hi and f not in cooling:
                cooling.append(f)
            j += 1
        plans.append({"kill": k, "kill_frames": kill_frames, "cooling_frames": cooling, "until_s": nxt,
                      "cooling_from_s": lo, "cooling_to_s": hi})
    return plans


def next_utterance_starts(events: list[dict], kills: list[dict], end_s: float, duration: float) -> list[float]:
    """締めごとに、次の発話（次の締めか「終わり」）の始まりの秒数。言い始め（utterance_start）を使う"""
    marks = sorted((e.get("utterance_start", e["time_s"]), e["time_s"]) for e in events if e["type"] in ("kill", "end"))
    out = []
    for k in kills:
        later = [start for start, t in marks if t > k["time_s"]]
        out.append(later[0] if later else (end_s if end_s > k["time_s"] else duration))
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="作業1の出力から記録のJSONを作る（処理の流れ 4〜8）")
    ap.add_argument("video", help="動画のパス、または output/<動画名>")
    ap.add_argument("--vessel", required=True, help="船ID（例：V001）")
    ap.add_argument("--start", help="録画の開始時刻を上書きする（例：2026-12-01T06:30:00）")
    ap.add_argument("--as-of", help="鮮度時計の基準の時刻（例：2026-12-02T05:00）。既定は「終わり」の時刻。"
                    "--mode live では既定で入れない（画面で時計が進む）")
    ap.add_argument("--record-id", help="記録ID（既定：R<日付>-<船ID>-<連番>）")
    ap.add_argument("--mode", choices=["prepared", "live"], default="prepared", help="data_mode（既定 prepared）")
    ap.add_argument("--latest", action="store_true", help="latest.json にもコピーする")
    ap.add_argument("--dry-run", action="store_true", help="書き出さずに結果を表示する（API は呼ぶ）")
    ap.add_argument("--estimate", action="store_true", help="API を呼ぶ回数を表示して終わる")
    ap.add_argument("--no-cache", action="store_true", help="API の結果のキャッシュを使わない")
    ap.add_argument("--cooling", action="store_true", help="冷えていく様子も読む（既定は読まない）")
    ap.add_argument("--cooling-interval", type=float, default=10.0, help="--cooling のとき、読む間隔（秒。既定 10）")
    ap.add_argument("--panel-crop", help="温度を読むときの切り抜き。既定 auto（サーモの映像の範囲を自動で見つける）。"
                    "x,y,幅,高さ の割合で指定もできる。none で切り抜かない")
    ap.add_argument("--emissivity", type=float, help="サーモの放射率の設定値（例：0.96）")
    ap.add_argument("--distance", type=float, help="サーモの距離の設定値（m。例：0.3）")
    ap.add_argument("--no-landings", action="store_true",
                    help="水揚げ（締め方の言葉が無く、魚の名前と量がある発話）を探さない。今までどおり「その他」だけ")
    ap.add_argument("--no-place", action="store_true",
                    help="発話から水揚げした地区を探さない（地区はいつも船台帳の district）")
    args = ap.parse_args()

    masters = load_masters()
    vessel = find_vessel(masters, args.vessel)
    out, ev, vid = load_step1(args.video)
    frames = vid.get("frames", [])
    kills = sorted((e for e in ev["events"] if e["type"] == "kill"), key=lambda e: e["time_s"])
    duration = vid.get("duration_s") or ev.get("duration_s") or 0.0
    notes: list[str] = []
    ai = ClaudeJSON(AI_CACHE, use_cache=not args.no_cache)
    places = None if args.no_place else load_index(masters["brands"])  # 水揚げした地区（AI は使わない）

    # 水揚げ：締め方の言葉は無いが、魚の名前と量がある発話（締めの文のほかに数字があるときだけ探す）
    found_landings = []
    if not args.no_landings:
        all_segments = load_segments(out)
        kill_texts = [k.get("utterance_text") or k.get("segment_text") or "" for k in kills]
        if has_number_outside(all_segments, kill_texts):
            if args.estimate:
                print("締めの文のほかに数字があるため、水揚げ（魚の名前と量）を探す（API 1 回）")
            else:
                print("水揚げ（締め方の言葉が無く、魚の名前と量がある発話）を探す")
                la = find_landings(ai, all_segments, kill_texts, masters["brands"])
                if la.status != "ok":
                    notes.append(f"水揚げ：探せなかったため要確認（{la.message or la.status}）")
                found_landings = la.items
    landing_ids = {r.segment_id for r in found_landings}

    # 締めの言葉が1つも無いとき：魚の名前があれば、締め方「その他」として締めを1つ作る
    # （水揚げがあれば、その発話を除いた残りから探す。水揚げも魚の名前も無ければ止める）
    fish = None
    if not kills:
        segments = load_segments(out)
        if not segments:
            raise SystemExit(NO_KILL_MESSAGE + "（声が聞き取れていません）")
        if found_landings:
            segments = [s for s in segments if s["id"] not in landing_ids]
        if args.estimate:
            if segments:
                print("締めの言葉が無いため、魚の名前を探す（API 1 回）")
        elif not segments:
            print("締めの言葉が無く、どの発話も水揚げだったため、水揚げだけの記録にする")
        else:
            print("締めの言葉が無いため、" + ("水揚げ以外の" if found_landings else "全部の") + "発話から魚の名前を探す")
            fish = find_fish(ai, segments, masters["brands"])
            if fish.status != "ok":
                if not found_landings:
                    raise SystemExit(f"{NO_KILL_MESSAGE}（魚の名前を探せませんでした：{fish.message or fish.status}）")
                notes.append(f"水揚げ以外の発話の魚の名前：探せなかったため要確認（{fish.message or fish.status}）")
                fish = None
            elif fish.segment_id is None:
                if not found_landings:
                    raise SystemExit(NO_KILL_MESSAGE + "（魚の名前も聞き取れませんでした）")
                print("  水揚げ以外の発話に魚の名前は無い（水揚げだけの記録にする）")
                fish = None
        if fish is not None:
            seg = next(s for s in segments if s["id"] == fish.segment_id)
            heard_all = "／".join(s["text"].strip() for s in segments if s["text"].strip())
            kills = [{"id": "e_other", "type": "kill", "kind": OTHER_KIND, "time_s": seg["start"],
                      "utterance_start": seg["start"], "utterance_text": heard_all, "segment_text": seg["text"]}]
            print(f"  {seg['start']:.1f} 秒「{seg['text'].strip()}」→ {fish.brand.brand_name or '銘柄 要確認'}"
                  f"（締め方「{OTHER_KIND}」）")
            notes.append(f"締め方の言葉が無いため『{OTHER_KIND}』として記録（要確認）。聞こえた言葉："
                         + "".join(f"「{s['text'].strip()}」" for s in segments if s["text"].strip()))
            if fish.other_fish:
                notes.append(f"ほかの発話で別の魚（{'・'.join(fish.other_fish)}）も聞こえたが、記録していないため要確認")

    # 8. 時刻：録画の開始時刻＋動画内の秒数
    if args.start:
        start, start_source = parse_time(args.start), "option"
    elif ev.get("recording_start"):
        start, start_source = parse_time(ev["recording_start"]), ev.get("recording_start_source")
    else:
        raise SystemExit("録画の開始時刻が分かりません（--start 2026-12-01T06:30:00 のように渡す）")
    if start_source == "file_time":
        notes.append("録画の開始時刻をファイルの更新時刻から推定したため要確認（--start で直せる）")
    real = lambda s: start + timedelta(seconds=s)  # noqa: E731

    # 4. 温度を読むコマを決め、API の回数を出す
    plans = plan_frames(kills, frames, next_utterance_starts(ev["events"], kills, ev["end_s"], duration),
                        KILL_FROM_S, KILL_TO_S, args.cooling_interval if args.cooling else None)
    reader = TempReader(use_cache=not args.no_cache, crop=parse_crop(args.panel_crop))
    files = sorted({f["file"] for p in plans for f in p["kill_frames"] + p["cooling_frames"]})
    data = {f: (out / f).read_bytes() for f in files if (out / f).exists()}
    todo = len({reader.key_for(d) for d in data.values() if not reader.is_cached(d)})
    print(f"締め {len(kills)} 回。温度を読むコマ {len(files)} 枚"
          f"（締めた時 {sum(len(p['kill_frames']) for p in plans)}・冷えていく様子 {sum(len(p['cooling_frames']) for p in plans)}）")
    print(f"API を呼ぶ回数（見込み）：温度 {todo} 回（同じ画像・キャッシュを除く）＋ 銘柄・本数 1 回 ＋ 紹介文 1 回"
          "（銘柄・紹介文も同じ内容ならキャッシュを使う）")
    if args.estimate:
        return

    print("\n4. 温度を読む")
    readings: dict[str, PanelReading] = {}
    for f in files:
        if f not in data:
            readings[f] = PanelReading(status="error", message="コマのファイルが無い")
            continue
        r = readings[f] = reader.read(data[f], save_crop=out / "crops" / Path(f).with_suffix(".png").name)
        shown = f"Cen {r.cen_c} / R1 Max {r.r1_max_c} Min {r.r1_min_c} Avg {r.r1_avg_c}" if r.status in ("ok", "no_value") \
            else f"読めず（{r.status}）"
        print(f"    {f}  {shown}")
        if r.message:
            print(f"      → {r.message}")

    # 5. 銘柄・本数
    print("5. 銘柄・本数を取り出す")
    brand_results = {kills[0]["id"]: fish.brand} if fish else extract_brands(
        ai, [{"id": k["id"], "utterance_text": k.get("utterance_text") or k["segment_text"],
              "segment_text": k["segment_text"]} for k in kills],
        [s["text"] for s in ev.get("other_segments", [])], masters["brands"])

    # 組み立て
    record_id = args.record_id or next_record_id(vessel["vessel_id"], real(kills[0]["time_s"] if kills else 0))
    events, frames_out = [], {}
    for p in plans:
        k = p["kill"]
        kt = real(k["time_s"])
        br = brand_results.get(k["id"])
        label = f"{kt:%H:%M:%S}の{k['kind']}（{(br.brand_name if br else None) or '銘柄不明'}）"

        kill_readings = [readings[f["file"]] for f in p["kill_frames"]]
        s = summarize(kill_readings)
        if not kill_readings:
            s.reasons = ["締めの発話の後のコマが無く温度を読んでいない"]
        for reason in s.reasons:
            notes.append(f"{label}の締めた時の温度：{reason}ため要確認")

        thermal_frame = None
        if s.best is not None and p["kill_frames"]:
            f = p["kill_frames"][s.best]
            try:
                rel = f"frames/{record_id}_{real(f['time_s']):%H%M%S}.jpg"
                if rel in frames_out:
                    rel = rel.replace(".jpg", f"_{k['id']}.jpg")
                frames_out[rel] = frame_jpg(crop_thermal(data[f["file"]]))  # サーモの映像の範囲だけを保存する
                thermal_frame = rel
            except Exception as e:
                notes.append(f"{label}：締めた時の画像を保存できないため要確認（{e}）")

        cooling = []
        if args.cooling and s.temp_c is not None:  # 冷えていく様子の最初の点は、締めた時の温度
            cooling.append({"time": iso(kt), "surface_temp_c": s.temp_c, "temp_source": s.temp_source})
        unread, flagged = 0, []
        for f in p["cooling_frames"]:
            c = summarize([readings[f["file"]]])
            minutes = round((f["time_s"] - k["time_s"]) / 60, 1)
            if c.temp_c is None:
                unread += 1
                continue
            cooling.append({"time": iso(real(f["time_s"])), "surface_temp_c": c.temp_c, "temp_source": c.temp_source})
            flagged += [f"{minutes:g}分後：{reason}" for reason in c.reasons]
        if p["cooling_frames"] and unread:
            notes.append(f"{label}の冷えていく様子：{len(p['cooling_frames'])}点中{unread}点で温度が読めないため要確認")
        for item in flagged[:3]:
            notes.append(f"{label}の冷えていく様子（{item}）ため要確認")
        if len(flagged) > 3:
            notes.append(f"{label}の冷えていく様子：ほかに{len(flagged) - 3}点で温度の点検に引っかかったため要確認")
        if args.cooling and len(cooling) < 2:
            usable = max(0.0, p["cooling_to_s"] - p["cooling_from_s"])
            notes.append(f"{label}の冷えていく様子：点が足りないため要確認（次の発話まで {p['until_s'] - k['time_s']:.0f} 秒、"
                         f"前後の{COOLING_SKIP_AFTER_S:g}秒ずつを除くと {usable:.0f} 秒、読む間隔 {args.cooling_interval:g} 秒）")

        if br:
            for reason in br.reasons:
                notes.append(f"{label}の{reason}ため要確認")
        # 水揚げした地区：「その他」は全部の発話をつないだ transcript ではなく、魚の名前があった発話で探す
        place_text = k["segment_text"] if k["kind"] == OTHER_KIND else (k.get("utterance_text") or k["segment_text"])
        district, district_source, place_reason = resolve_place(places, place_text, vessel.get("district"))
        if place_reason:
            notes.append(f"{label}の地区：{place_reason}ため要確認")

        events.append({
            "time": iso(kt),
            "action": k["kind"],
            "brand_cd": br.brand_cd if br else None,
            "brand_name": br.brand_name if br else None,
            "count": br.count if br else None,
            "fish_surface_temp_c": s.temp_c,
            "temp_source": s.temp_source,       # "cen"（中心の温度）/ "avg"（範囲R1の平均）
            "r1_avg_temp_c": s.r1_avg_c,        # 補助：範囲R1の平均（中央値）
            "transcript": k.get("utterance_text") or k["segment_text"],
            "thermal_frame": thermal_frame,     # 保存できたときだけ
            "cooling": cooling,
            "video_time_s": k["time_s"],
            "brand_heard": br.heard if br else None,
            "temp_readings": [{"use": use, "video_time_s": f["time_s"], "frame": f["file"], **readings[f["file"]].to_dict()}
                              for use, fs in (("kill", p["kill_frames"]), ("cooling", p["cooling_frames"])) for f in fs],
            "district": district,                   # 水揚げした地区（声から／船台帳から）
            "district_source": district_source,     # "spoken" / "vessel"
        })

    # 水揚げ（landings）。同じ発話の締めと同じ魚なら、締めの記録なので入れない（二重に数えない）
    kill_fish = {(k.get("segment_id"), brand_results[k["id"]].brand_cd) for k in kills
                 if k["id"] in brand_results and brand_results[k["id"]].brand_cd}
    seg_by_id = {}
    if found_landings:  # 単語ごとの秒数も使うので、文字起こしをそのまま読む
        seg_by_id = {s["id"]: s for s in json.loads((out / "transcript.json").read_text(encoding="utf-8"))["segments"]}
    landings = []
    for r in found_landings:
        seg = seg_by_id.get(r.segment_id)
        if seg is None:
            continue
        if r.brand_cd and (r.segment_id, r.brand_cd) in kill_fish:
            print(f"  水揚げから外す：「{r.heard}」は同じ発話の締めと同じ魚（締めの記録として数える）")
            continue
        at_s, sentence = locate_heard(seg, r.heard)
        lt = real(at_s)
        district, district_source, place_reason = resolve_place(places, sentence, vessel.get("district"))
        if place_reason:
            notes.append(f"{lt:%H:%M:%S}の水揚げ（{r.brand_name or r.heard or '魚 不明'}）の地区：{place_reason}ため要確認")
        landings.append({
            "brand_cd": r.brand_cd,
            "brand_heard": r.heard,
            "quantity": r.quantity,
            "unit": r.unit,                 # "本" / "kg"（それ以外は聞こえたまま。会場の合計には足さない）
            "time": iso(lt),
            "transcript": sentence,
            "video_time_s": round(at_s, 2),
            "district": district,
            "district_source": district_source,
        })
        for reason in r.reasons:
            notes.append(f"{lt:%H:%M:%S}の水揚げ（{r.brand_name or r.heard or '魚 不明'}）の{reason}ため要確認")

    for n in ev.get("review_notes", []):
        notes.append(f"声：{n}")
    settings = {"emissivity": args.emissivity, "distance_m": args.distance}
    if args.emissivity is None or args.distance is None:
        notes.append("放射率・距離の設定値が記録されていないため要確認（--emissivity・--distance で渡す）")

    # 6. 紹介文
    print("6. 紹介文を作る")
    method_cd, method_source = fishing_method_for(vessel)
    method = method_name(masters, method_cd)
    if method and method_source != "coop":  # 漁協が確定するまでは船台帳の値。言い切らせない
        method = f"{method}（船台帳の登録。漁協の確認前）"
    facts = {
        "船名": vessel.get("vessel_name"), "漁港": vessel.get("port"), "漁法": method,
        "締め": [{
            "銘柄": e["brand_name"], "本数": e["count"], "締め方": e["action"],
            "締めた時刻": f"{parse_time(e['time']).hour}:{parse_time(e['time']).minute:02d}",
            "締めたときの表面温度_℃": e["fish_surface_temp_c"],
            "冷やした後": ({"締めてから_分": round((parse_time(e["cooling"][-1]["time"]) - parse_time(e["time"])).total_seconds() / 60),
                         "表面温度_℃": e["cooling"][-1]["surface_temp_c"]} if len(e["cooling"]) >= 2 else None),
        } if e["action"] != OTHER_KIND else {
            # 「その他」の時刻は締めた時刻ではない（魚の名前を言い始めた時刻）。締めたように書かせない
            "銘柄": e["brand_name"], "本数": e["count"],
            "締め方": "漁師と漁協が確認中",
            "記録した時刻": f"{parse_time(e['time']).hour}:{parse_time(e['time']).minute:02d}",
            "記録したときの表面温度_℃": e["fish_surface_temp_c"],
        } for e in events],
    }
    intro = write_intro(ai, facts) if events else None
    if intro:
        notes += [f"{r}ため要確認" for r in intro.reasons]

    # 7. 書き出し
    trip_start, trip_end = real(ev["start_s"]), real(ev["end_s"])
    # 鮮度時計の基準：--as-of → 無ければ事前モードは「終わり」の時刻で止める。ライブは入れない（画面で時計が進む）
    as_of = parse_time(args.as_of) if args.as_of else (None if args.mode == "live" else trip_end)
    record = record_shell(record_id=record_id, vessel=vessel, events=events, trip_start=trip_start, trip_end=trip_end,
                          as_of=as_of, notes=notes, data_mode=args.mode, thermal_settings=settings, intro=intro)
    record["landings"] = landings  # 水揚げ（締め方の言葉が無く、魚の名前と量がある発話）。温度は読まない

    print("\n結果:")
    for e in events:
        temp = f"{e['fish_surface_temp_c']}℃（{e['temp_source']}）" if e["fish_surface_temp_c"] is not None else "温度 要確認"
        print(f"  {e['time'][11:19]}  {e['action']}  {e['brand_name'] or '銘柄 要確認'}  "
              f"{str(e['count']) + '本' if e['count'] else '本数 要確認'}  {temp}  冷えていく様子 {len(e['cooling'])}点  {place_label(e)}")
    for la in landings:
        print(f"  {la['time'][11:19]}  水揚げ  {la['brand_heard'] or '魚 要確認'}  "
              f"{la['quantity'] if la['quantity'] is not None else '量 要確認'}{la['unit'] or ''}  {place_label(la)}")
    print(f"API を呼んだ回数：温度 {reader.calls} 回、銘柄・紹介文・水揚げ {ai.calls} 回")

    if args.dry_run:
        print(json.dumps(record, ensure_ascii=False, indent=2))
        print_notes(record["review_notes"])
        print("（--dry-run のため書き出していません）")
        return
    write_record(record, frames_out, args.latest)
    print_notes(record["review_notes"])
    print_check_url(record_id)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
