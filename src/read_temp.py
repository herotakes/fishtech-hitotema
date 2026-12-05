"""サーモカメラのアプリ（HIKMICRO Viewer）の画面から、温度の数字を Claude API で読み取る。

設計（design/処理と画像の解析.md）:
- サーモの映像の範囲（黒い余白に囲まれた正方形）を自動で見つけ、そこだけを切り抜いて送る（--panel-crop auto。既定）
  画面録画ではステータスバー・ボタン・黒い余白が入るため。スクリーンショットは画像全体がサーモの映像になる
- 読むのは左上のパネルの全体の Max・Cen・Min と、範囲 R1 の Max・Min・Avg。
  Cen はアプリの設定によって、パネルの中か、映像の中央の十字の印の横に出る（画面録画では十字の横だった）
- 見えない値は null。推測で数字を作らせない
- 画面に出す温度は Cen（中心の温度）を主に、R1 の Avg は補助（temp_source に "cen" / "avg" を残す）
- 何コマか読んだときは中央値を使う
- 点検は Python で行う（AI に判断させない）。おかしな値は要確認にして、処理は止めない
- 同じ切り抜き画像は二度 API に送らない（output/temp_cache.json に結果を残す）
"""
from __future__ import annotations

import base64
import hashlib
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from statistics import median

from claude_client import MODEL, ClaudeJSON, load_dotenv  # noqa: F401（load_dotenv は extract.py が使う）

ROOT = Path(__file__).resolve().parent.parent
CACHE_PATH = ROOT / "output" / "temp_cache.json"
PROMPT_VERSION = "4"  # 指示や切り抜き方を変えたら上げる（古いキャッシュを使わないため）

# 切り抜き方の既定：サーモの映像の範囲を自動で見つける。うまくいかないときは --panel-crop で
# 「x,y,幅,高さ」（画像の幅・高さに対する割合）か none を渡す（切り抜いた画像は output/<動画名>/crops/ で確かめられる）
AUTO = "auto"
PANEL_CROP = AUTO
LIT_LEVEL = 30          # 画素の R・G・B の一番大きい値がこれより大きければ「黒でない」
LIT_SHARE = 0.95        # 行（列）のこの割合以上が黒でなければ、映像の行（列）とみなす
SQUARE_RANGE = (0.6, 1.3)  # 見つけた範囲の 高さ÷幅 がこの間なら、サーモの映像とみなす（センサーは正方形）

# 点検のしきい値
R1_SPREAD_C = 10.0      # R1 の最高と最低の差がこれ以上 → 範囲に背景・手・道具が入っている可能性
BODY_TEMP_C = 30.0      # これ以上 → 人の体温に近い（手が重なっている可能性）
FRAME_SPREAD_C = 3.0    # 何コマか読んだときの中心温度の差がこれ以上 → 途中で手や道具が重なった可能性

FIELDS = ["max_c", "cen_c", "min_c", "r1_max_c", "r1_min_c", "r1_avg_c"]

PROMPT = """これはサーモカメラのアプリ（HIKMICRO Viewer）の画面から、サーモの映像の部分を切り抜いた画像です。左上に温度の表示パネルがあります。

画面に表示されている文字だけを読んでください。
- パネルの上のまとまり（画面全体）：Max → max_c、Min → min_c
- 中心の温度 → cen_c：パネルに「Cen」があればその値。パネルに無ければ、映像のちょうど中央にある十字の印（四角や丸に十字の形）のすぐ横に出ている数字。
  最高・最低の位置を示す三角の印や、範囲の四角の線の近くの数字と取り違えないこと。どちらにも無ければ null
- 「R1」と書かれたまとまり（四角い範囲）：Max → r1_max_c、Min → r1_min_c、Avg → r1_avg_c
- 単位は℃で、数字だけを入れる（マイナスも読む）
- 文字が見えない・切れている・隠れている値は null にする。ほかの値から計算したり、色から推測したりしないこと
- seen_text には、見えた文字をそのまま書き写す。中心の温度を十字の印の横で読んだときは「中心の印 2.7℃」と書く
  （例：「Max 26.5℃ / Cen 1.4℃ / Min 1.1℃ / R1 Max 26.5℃ / Min 1.1℃ / Avg 8.3℃」、
   「Max 20.9℃ / Min 1.3℃ / R1 Max 14.8℃ / Min 1.3℃ / Avg 5.5℃ / 中心の印 2.7℃」）"""

_NUM = {"type": ["number", "null"]}
SCHEMA = {
    "type": "object",
    "properties": {**{f: _NUM for f in FIELDS}, "seen_text": {"type": "string"}},
    "required": [*FIELDS, "seen_text"],
    "additionalProperties": False,
}


@dataclass
class PanelReading:
    """1枚の画像のパネルの読み取り結果"""
    max_c: float | None = None
    cen_c: float | None = None
    min_c: float | None = None
    r1_max_c: float | None = None
    r1_min_c: float | None = None
    r1_avg_c: float | None = None
    seen_text: str = ""
    status: str = "ok"     # "ok" / "no_value"（数字が見えない）/ "no_api_key" / "error"
    message: str = ""

    def to_dict(self) -> dict:
        return {f: getattr(self, f) for f in [*FIELDS, "seen_text", "status"]}


@dataclass
class TempSummary:
    """何コマか（1コマでもよい）の読み取りをまとめた結果"""
    temp_c: float | None           # 画面に出す温度（Cen の中央値。無ければ R1 Avg の中央値）
    temp_source: str | None        # "cen" / "avg" / None
    r1_avg_c: float | None         # 補助：R1 Avg の中央値
    best: int | None               # 代表のコマの番号（締めた時の画像に使う）
    reasons: list[str] = field(default_factory=list)  # 要確認の理由


# ---- 切り抜き ----

def _longest_run(flags: list[bool]) -> tuple[int, int] | None:
    best, start = None, None
    for i, f in enumerate(flags + [False]):
        if f and start is None:
            start = i
        elif not f and start is not None:
            if best is None or i - start > best[1] - best[0]:
                best = (start, i)
            start = None
    return best


def find_thermal_box(img) -> tuple[int, int, int, int]:
    """サーモの映像の範囲 (左, 上, 右, 下) を見つける。
    - 画像がもともとほぼ正方形（スクリーンショットなど）なら、画像全体
    - 縦長の画面録画なら、上下の黒い余白・ステータスバー・ボタンを除いた、横幅いっぱいの正方形に近い帯
    - 見つからなければ画像全体"""
    rgb = img.convert("RGB")
    w, h = rgb.size
    if SQUARE_RANGE[0] <= h / w <= SQUARE_RANGE[1]:
        return (0, 0, w, h)
    # 行ごとに、黒でない画素の割合を見る（横を 1/4 に縮めて数える）
    lit = rgb.point(lambda v: 255 if v > LIT_LEVEL else 0).convert("L").point(lambda v: 255 if v else 0)
    small = lit.resize((max(1, w // 4), h), resample=0)
    sw, data = small.width, small.tobytes()
    rows = [sum(1 for x in range(sw) if data[y * sw + x]) / sw >= LIT_SHARE for y in range(h)]
    band = _longest_run(rows)
    if not band or not (SQUARE_RANGE[0] <= (band[1] - band[0]) / w <= SQUARE_RANGE[1]):
        return (0, 0, w, h)
    return (0, band[0], w, band[1])


def crop_thermal(data: bytes) -> bytes:
    """サーモの映像の範囲だけを切り抜いて PNG にする（画面に出す画像用）"""
    from PIL import Image
    with Image.open(BytesIO(data)) as img:
        img = img.convert("RGB").crop(find_thermal_box(img))
        out = BytesIO()
        img.save(out, "PNG")
        return out.getvalue()


def crop_panel(data: bytes, crop=PANEL_CROP) -> bytes:
    """API に送る画像を切り抜いて PNG にする。crop："auto"（サーモの映像の範囲）／(x, y, 幅, 高さ) の割合／None（画像全体）。
    小さいときは文字が読みやすいように2倍にする"""
    from PIL import Image
    with Image.open(BytesIO(data)) as img:
        img = img.convert("RGB")
        if crop == AUTO:
            img = img.crop(find_thermal_box(img))
        elif crop:
            w, h = img.size
            x, y, cw, ch = crop
            img = img.crop((int(w * x), int(h * y), int(w * (x + cw)), int(h * (y + ch))))
        if img.width < 400:
            img = img.resize((img.width * 2, img.height * 2), Image.LANCZOS)
        out = BytesIO()
        img.save(out, "PNG")
        return out.getvalue()


def parse_crop(text: str | None) -> tuple[float, float, float, float] | None:
    """--panel-crop の値を読む。"auto"（既定）、"0,0,0.28,0.34" のような割合、"none"（切り抜かない）"""
    if text is None or text.strip().lower() == AUTO:
        return AUTO
    if text.strip().lower() == "none":
        return None
    parts = [float(p) for p in text.split(",")]
    if len(parts) != 4 or not all(0 <= p <= 1 for p in parts):
        raise SystemExit("--panel-crop は auto、「x,y,幅,高さ」を 0〜1 の割合で書く（例：0,0,0.28,0.34）、none のどれか")
    return tuple(parts)  # type: ignore[return-value]


# ---- 読み取り ----

class TempReader:
    def __init__(self, use_cache: bool = True, crop=PANEL_CROP):
        self.api = ClaudeJSON(CACHE_PATH, use_cache)
        self.crop = crop

    @property
    def calls(self) -> int:
        return self.api.calls

    def _key(self, cropped: bytes) -> str:
        return f"{PROMPT_VERSION}:{MODEL}:{hashlib.sha256(cropped).hexdigest()}"

    def key_for(self, data: bytes) -> str:
        """この画像を読むときのキャッシュのキー（同じ切り抜きなら同じキー）"""
        return self._key(crop_panel(data, self.crop))

    def is_cached(self, data: bytes) -> bool:
        return self.api.is_cached(self.key_for(data))

    def read(self, data: bytes, save_crop: Path | None = None) -> PanelReading:
        cropped = crop_panel(data, self.crop)
        if save_crop:
            save_crop.parent.mkdir(parents=True, exist_ok=True)
            save_crop.write_bytes(cropped)
        answer = self.api.ask(self._key(cropped), [
            {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                         "data": base64.standard_b64encode(cropped).decode("utf-8")}},
            {"type": "text", "text": PROMPT},
        ], SCHEMA, effort="medium")
        if answer.status != "ok":
            return PanelReading(status=answer.status, message=answer.message)
        values = {f: (float(answer.data[f]) if answer.data.get(f) is not None else None) for f in FIELDS}
        has_value = values["cen_c"] is not None or values["r1_avg_c"] is not None
        return PanelReading(**values, seen_text=answer.data.get("seen_text", ""),
                            status="ok" if has_value else "no_value")


# ---- まとめと点検（Python で行う）----

def _fmt(v: float) -> str:
    return f"{v:g}"


def summarize(readings: list[PanelReading]) -> TempSummary:
    """何コマかの読み取りから、画面に出す温度を決め、要確認の理由を集める"""
    n = len(readings)
    cens = [(i, r.cen_c) for i, r in enumerate(readings) if r.cen_c is not None]
    avgs = [(i, r.r1_avg_c) for i, r in enumerate(readings) if r.r1_avg_c is not None]
    reasons: list[str] = []

    if cens:
        temp, source, pool = round(median(v for _, v in cens), 1), "cen", cens
    elif avgs:
        temp, source, pool = round(median(v for _, v in avgs), 1), "avg", avgs
        reasons.append("中心の温度（Cen）が読めず、範囲R1の平均（Avg）で代わりにした")
    else:
        temp, source, pool = None, None, []
        if any(r.status == "no_api_key" for r in readings):
            reasons.append("APIキーが無く温度を読んでいない")
        elif any(r.status == "error" for r in readings):
            msg = next(r.message for r in readings if r.status == "error")
            reasons.append(f"温度の読み取りに失敗した（{msg}）")
        else:
            reasons.append("画面に温度の数字（Cen・Avg）が見えない")
    r1_avg = round(median(v for _, v in avgs), 1) if avgs else None
    best = min(pool, key=lambda p: abs(p[1] - temp))[0] if pool else (n // 2 if n else None)

    unread = sum(1 for r in readings if r.cen_c is None and r.r1_avg_c is None)
    if pool and unread:
        reasons.append(f"{n}コマ中{unread}コマで温度が読めなかった")
    spread = [r for r in readings if r.r1_max_c is not None and r.r1_min_c is not None
              and r.r1_max_c - r.r1_min_c >= R1_SPREAD_C]
    if spread:
        d = max(r.r1_max_c - r.r1_min_c for r in spread)
        where = f"{n}コマ中{len(spread)}コマで" if n > 1 else ""
        reasons.append(f"{where}範囲R1の最高と最低の差が{_fmt(round(d, 1))}℃ある（範囲に背景が入っているか、手や道具が重なっている可能性）")
    if temp is not None and temp >= BODY_TEMP_C:
        reasons.append(f"温度が{_fmt(temp)}℃で人の体温に近い（手や道具が重なっている可能性）")
    if len(cens) >= 2:
        d = max(v for _, v in cens) - min(v for _, v in cens)
        if d >= FRAME_SPREAD_C:
            reasons.append(f"コマごとの中心の温度の差が{_fmt(round(d, 1))}℃ある（途中で手や道具が重なった可能性）")
    return TempSummary(temp, source, r1_avg, best, reasons)
