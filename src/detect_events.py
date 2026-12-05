"""処理の流れ 3：文字起こしから「記録開始」「神経締め」「血抜き」「活け締め」「終わり」などの発話を探し、
種類と秒数の一覧を残す。

表記ゆれに強くするため、文字をひらがなの読みにそろえてから探す（pykakasi）。
  例：神経締め／神経絞め／神経〆／神経じめ／しんけいじめ／しんけーじめ → すべて「しんけいしめ」
完全には合わないが似ている言葉（聞き間違い）は拾ったうえで要確認にする。
見つからない項目があっても処理は止めず、review_notes に要確認として残す。

使い方:
    python src/detect_events.py output/<動画名>
    python src/detect_events.py output/<動画名> --window 3   # 発話の前後何秒のコマを渡すか（既定 3）

出力: output/<動画名>/events.json（形は README の「次の作業へ渡すファイル」を参照）
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path

# ---- 探す言葉 ----
# type: start（記録開始）/ kill（締め方）/ end（終わり）
# patterns: ひらがなの読みにそろえた文字に対する正規表現（濁点の「じ」は「し」に、「ー」は消してから比べる）
# fuzzy:    似ている言葉も拾う読み（短い言葉は取り違えが増えるので、5文字以上だけ）
# at_end_patterns: 文の最後（後ろが句読点だけ、または発話の最後）にあるときだけ拾う読み
#   「以上」「以上です」は「異常はない」「それ以上は」「以上の」にも出てくるため。文の最後の「異常」も拾う（「以上」の書き間違いがあるため）
KEYWORDS = [
    {"type": "start", "kind": "記録開始", "patterns": [r"きろく(かいし|すたあと|すたと|はしめ)", r"ろくがかいし"],
     "fuzzy": ["きろくかいし"]},
    {"type": "kill", "kind": "神経締め", "patterns": [r"しんけい?しめ", r"しんけいぬき"], "fuzzy": ["しんけいしめ"]},
    {"type": "kill", "kind": "血抜き", "patterns": [r"ちぬき"], "fuzzy": []},
    {"type": "kill", "kind": "活け締め", "patterns": [r"い[けき]しめ"], "fuzzy": []},
    {"type": "end", "kind": "終わり", "patterns": [r"おわり", r"しゅうりょう", r"おしまい"], "fuzzy": [],
     "at_end_patterns": [r"いしょう(です)?"]},
]
FUZZY_MIN_RATIO = 0.8      # 似ている度合い（1.0 で完全一致）
MERGE_SECONDS = 3.0        # 同じ種類が何秒以内に続いたら1つにまとめるか（言い直し・繰り返し）
LOW_CONFIDENCE = -1.0      # Whisper の avg_logprob がこれより低い発話は要確認
_SENTENCE_END = re.compile(r"[。！？!?\n]")
# 締め方が分からなくても「締めの発話らしい」と気づくための言葉（見つけたら要確認のメモに出すだけ）
_KILL_LIKE = re.compile(r"締め|〆|絞め|しめ|じめ|シメ|ジメ")


# ---- 読みにそろえる ----

_kakasi = None


def _get_kakasi():
    global _kakasi
    if _kakasi is None:
        try:
            import pykakasi
        except ImportError:
            raise SystemExit("pykakasi が入っていません（pip install -r requirements.txt）")
        _kakasi = pykakasi.kakasi()
    return _kakasi


def _normalize_reading(hira: str) -> str:
    """読みの比べ方をそろえる：〆→しめ、カタカナ→ひらがな、濁点の「じ」→「し」、長音・記号・空白を消す"""
    s = unicodedata.normalize("NFKC", hira).replace("〆", "しめ")
    s = "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in s)
    s = s.replace("じ", "し").replace("ぢ", "ち")
    return re.sub(r"[ー〜~\s、。，．,.!?！？「」・]", "", s)


@dataclass
class Reading:
    """発話の文字を読みにそろえたもの。読みの1文字ごとに、元の文字の位置を持つ"""
    text: str                       # 元の文字
    reading: str                    # そろえた読み
    origin: list[tuple[int, int]]   # 読みの i 文字目 → 元の文字の (始まり, 終わり)


def to_reading(text: str) -> Reading:
    reading, origin, pos = [], [], 0
    for item in _get_kakasi().convert(text):
        orig = item["orig"]
        start = text.find(orig, pos) if orig else pos
        if start < 0:  # 念のため（元の文字と合わないとき）
            start = pos
        end = start + len(orig)
        for ch in _normalize_reading(item["hira"]):
            reading.append(ch)
            origin.append((start, end))
        pos = end
    return Reading(text, "".join(reading), origin)


# ---- 秒数 ----

def char_times(segment: dict) -> tuple[str, list[tuple[float, float]]]:
    """発話の文字と、1文字ごとの (始まり, 終わり) の秒数。単語ごとの秒数があればそれを使う"""
    words = segment.get("words") or []
    if words:
        text, times = "", []
        for w in words:
            text += w["word"]
            times += [(w["start"], w["end"])] * len(w["word"])
        return text, times
    text = segment["text"]
    return text, [(segment["start"], segment["end"])] * len(text)


# ---- 探す ----

def at_sentence_end(r: Reading, text: str, b: int) -> bool:
    """読みの b 文字目より後ろ、その文の区切り（。！？改行、または発話の最後）までに読みの文字が無いか"""
    if b >= len(r.reading):
        return True
    m = _SENTENCE_END.search(text, r.origin[b - 1][1])
    s_end = m.start() if m else len(text)
    # 同じかたまり（例：ひらがなの「いじょうは」）の続きは、元の文字の始まりが区切りより前になるので通らない
    return all(r.origin[i][0] >= s_end for i in range(b, len(r.reading)))


def find_in_segment(segment: dict) -> list[dict]:
    text, times = char_times(segment)
    if not text.strip():
        return []
    r = to_reading(text)
    found: list[dict] = []
    taken: list[tuple[int, int]] = []  # すでに拾った読みの範囲（似ている言葉で二重に拾わない）

    def t_at(i: int, which: int) -> float:
        return times[max(0, min(i, len(times) - 1))][which]

    def add(kw: dict, a: int, b: int, match: str, ratio: float = 1.0) -> None:
        o_start, o_end = r.origin[a][0], r.origin[b - 1][1]
        # 締めの言葉を含む1文（「。」などで区切る）。Whisper が続けて話した言葉を1つの発話にまとめることがあるため
        s_start = max((m.end() for m in _SENTENCE_END.finditer(text, 0, o_start)), default=0)
        m_end = _SENTENCE_END.search(text, o_end)
        s_end = m_end.end() if m_end else len(text)
        while s_start < s_end and text[s_start].isspace():
            s_start += 1
        found.append({
            "type": kw["type"], "kind": kw["kind"],
            "time_s": round(t_at(o_start, 0), 2), "end_s": round(t_at(o_end - 1, 1), 2),
            "matched_text": text[o_start:o_end].strip(),
            "match": match, "similarity": round(ratio, 2),
            "utterance_text": text[s_start:s_end].strip(),
            "utterance_start": round(t_at(s_start, 0), 2), "utterance_end": round(t_at(s_end - 1, 1), 2),
        })
        taken.append((a, b))

    for kw in KEYWORDS:
        for pat in kw["patterns"]:
            for m in re.finditer(pat, r.reading):
                add(kw, m.start(), m.end(), "exact")
        for pat in kw.get("at_end_patterns", []):
            for m in re.finditer(pat, r.reading):
                if at_sentence_end(r, text, m.end()):
                    add(kw, m.start(), m.end(), "exact")

    for kw in KEYWORDS:
        for target in kw["fuzzy"]:
            n = len(target)
            best = None
            for size in (n - 1, n, n + 1):
                for a in range(0, len(r.reading) - size + 1):
                    b = a + size
                    if any(a < tb and ta < b for ta, tb in taken):
                        continue
                    ratio = SequenceMatcher(None, r.reading[a:b], target).ratio()
                    if ratio >= FUZZY_MIN_RATIO and (best is None or ratio > best[2]):
                        best = (a, b, ratio)
            if best:
                add(kw, best[0], best[1], "fuzzy", best[2])

    return sorted(found, key=lambda e: e["time_s"])


def merge_repeats(events: list[dict]) -> list[dict]:
    """同じ種類が MERGE_SECONDS 秒以内に続いたら、最初の1つにまとめる（言い直し・繰り返し）"""
    out: list[dict] = []
    for e in events:
        prev = next((p for p in reversed(out) if p["kind"] == e["kind"]), None)
        if prev and e["time_s"] - prev["time_s"] <= MERGE_SECONDS:
            prev["repeated"] = prev.get("repeated", 1) + 1
            continue
        out.append(e)
    return out


def frames_near(t: float, frames: list[dict], window: float) -> list[dict]:
    return [f for f in frames if t - window <= f["time_s"] <= t + window]


def detect(out_dir: Path, window: float = 3.0) -> Path:
    tr_path = out_dir / "transcript.json"
    if not tr_path.exists():
        raise SystemExit(f"文字起こしがありません: {tr_path}（先に transcribe.py を実行）")
    transcript = json.loads(tr_path.read_text(encoding="utf-8"))
    video_path = out_dir / "video.json"
    video = json.loads(video_path.read_text(encoding="utf-8")) if video_path.exists() else {}
    frames = video.get("frames", [])

    events: list[dict] = []
    other_segments: list[dict] = []
    unknown_kills: list[dict] = []  # 締めらしい言葉はあるが、締め方が分からない発話
    for seg in transcript["segments"]:
        hits = find_in_segment(seg)
        seg_info = {"segment_id": seg["id"], "segment_start": seg["start"], "segment_end": seg["end"],
                    "segment_text": seg["text"]}
        if not any(h["type"] == "kill" for h in hits) and _KILL_LIKE.search(seg["text"]):
            unknown_kills.append(seg)
        if not hits:
            other_segments.append({"id": seg["id"], "start": seg["start"], "end": seg["end"], "text": seg["text"]})
        for h in hits:
            reasons = []
            if h["match"] == "fuzzy":
                reasons.append(f"「{h['kind']}」に似ているだけ（似ている度合い {h['similarity']}）")
            if seg.get("avg_logprob", 0) < LOW_CONFIDENCE:
                reasons.append("文字起こしの自信が低い")
            events.append({**h, **seg_info, "needs_review": bool(reasons), "review_reason": "、".join(reasons) or None})
    events = merge_repeats(sorted(events, key=lambda e: e["time_s"]))

    events = [{"id": f"e{i:02d}", **e} for i, e in enumerate(events, 1)]
    for e in events:
        if e["type"] == "kill":
            e["frames"] = frames_near(e["time_s"], frames, window)

    starts = [e for e in events if e["type"] == "start"]
    ends = [e for e in events if e["type"] == "end"]
    kills = [e for e in events if e["type"] == "kill"]
    start_s = starts[0]["time_s"] if starts else None
    end_s = ends[-1]["time_s"] if ends else None

    notes: list[str] = []
    if not starts:
        notes.append("「記録開始」の発話が見つからないため要確認（記録の始まりは動画の先頭とみなす）")
    if not ends:
        notes.append("「終わり」の発話が見つからないため要確認（記録の終わりは動画の最後とみなす）")
    if not kills:
        notes.append("締めの発話（神経締め・血抜き・活け締め）が1つも見つからないため要確認")
    for e in kills:
        if start_s is not None and e["time_s"] < start_s:
            notes.append(f"{e['time_s']}秒「{e['utterance_text']}」：記録開始より前の締めのため要確認")
        if end_s is not None and e["time_s"] > end_s:
            notes.append(f"{e['time_s']}秒「{e['utterance_text']}」：終わりより後の締めのため要確認")
    for e in events:
        if e["needs_review"]:
            notes.append(f"{e['time_s']}秒「{e['utterance_text']}」：{e['review_reason']}のため要確認")
        if e["type"] == "kill" and not e["frames"]:
            notes.append(f"{e['time_s']}秒「{e['kind']}」：前後のコマが無いため要確認（extract.py を実行したか確かめる）")
    for seg in unknown_kills:
        notes.append(f"{seg['start']}秒「{seg['text']}」：締めの発話らしいが締め方が分からないため要確認")

    result = {
        "video_name": video.get("video_name"),
        "recording_start": video.get("recording_start"),
        "recording_start_source": video.get("recording_start_source"),
        "duration_s": video.get("duration_s", transcript.get("duration_s")),
        "whisper_model": transcript.get("model"),
        "frame_window_s": window,
        "start_s": start_s if start_s is not None else 0.0,
        "end_s": end_s if end_s is not None else video.get("duration_s", transcript.get("duration_s")),
        "events": events,
        "other_segments": other_segments,  # 締めの言葉が無かった発話（銘柄・本数・ひと言が入っていることがある）
        "review_notes": notes,
    }
    path = out_dir / "events.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    for e in events:
        mark = "  ※要確認" if e["needs_review"] else ""
        print(f"    {e['time_s']:7.1f} 秒  {e['kind']:<5}  「{e['utterance_text']}」{mark}")
    for n in notes:
        print(f"    要確認: {n}")
    return path


def main() -> None:
    ap = argparse.ArgumentParser(description="文字起こしから締めの発話を探す")
    ap.add_argument("out_dir", help="extract.py の出力フォルダ（output/<動画名>）")
    ap.add_argument("--window", type=float, default=3.0, help="締めの発話の前後何秒のコマを渡すか（既定 3）")
    args = ap.parse_args()
    path = detect(Path(args.out_dir), args.window)
    print(f"書き出し: {path}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
