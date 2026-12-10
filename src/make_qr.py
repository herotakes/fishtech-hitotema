"""12/12 当日に使う印刷用の QR を5種類そろえて作る。

使い方:
    py src/make_qr.py                          # 5種類（船の QR は台帳の全部の船）
    py src/make_qr.py --sample R20261201-V001-01   # 見本の箱の QR に使う記録ID（既定はこれ）
    py src/make_qr.py --no-icon                # 真ん中のイラスト無し

| QR | 開く画面 | ファイル名 | イラスト |
| 箱のQR（ライブ） | record.html?id=latest | box_latest.png | 魚 |
| 箱のQR（見本） | record.html?id=<記録ID> | box_sample_<記録ID>.png | 魚 |
| 船のQR | vessel.html?id=<船ID> | vessel_<船ID>.png | 船 |
| ダッシュボード（ライブ） | catch_live.html?id=latest | dashboard_live.png | 棒グラフ |
| ダッシュボード（見本） | catch.html | dashboard_sample.png | 棒グラフ |

- QR に ?v= などは付けない（印刷し直さないため）。箱のQR（ライブ）と船のQR の URL は前から変えていない
- 書き出し先は output/qr/（コミットしない）。300dpi で QR の部分が約5cm角。誤り訂正は H、周りの余白は4マス
- 真ん中に、白い角丸の四角を敷いてイラストを描く（画像ファイルは使わず Pillow で描く。魚・船は
  docs/common.js の ICONS と同じ線、色は common.css の --sea）。四角は QR の模様の幅の約2割
- 作った QR は OpenCV で読み取って確かめる（そのままの大きさと、縮小した画像）。読めなければ、その QR だけ
  イラストを 2割 → 1割5分 → 1割と小さくして作り直す。1割でも読めなければイラスト無しで作り、警告を出す
- QR の下に小さく説明の文字を入れる（メイリオが無ければ文字なし）
- オンラインの QR 作成サイトは使わない（パソコンの中だけで作る）
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import qrcode
from PIL import Image, ImageDraw, ImageFont

try:
    import cv2
    import numpy as np
except ImportError:          # 読み取りの確認ができないだけで、QR は作る
    cv2 = None

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "output" / "qr"
VESSELS = ROOT / "docs" / "data" / "vessels.json"
PREPARED = ROOT / "docs" / "records" / "prepared"

# GitHub Pages のアドレス。リポジトリ名は変えない（印刷後に変えると QR が使えなくなる）
BASE_URL = "https://herotakes.github.io/fishtech-hitotema/"
DEFAULT_SAMPLE = "R20261201-V001-01"

DPI = 300
SIZE_CM = 5.0                                    # QR の部分（余白を含む）の大きさ
TARGET_PX = round(SIZE_CM / 2.54 * DPI)          # 約 591px
BORDER = 4                                       # 周りの余白（マス）
FONT_PATH = Path(r"C:\Windows\Fonts\meiryo.ttc")
FONT_PX = 32                                     # 300dpi で約 2.7mm の文字

SEA = (0x0F, 0x4C, 0x5C)                         # common.css の --sea
ICON_RATIOS = (0.20, 0.15, 0.10)                 # 白い四角の幅（QR の模様の幅に対する割合）。読めなければ順に小さくする
CHECK_SCALES = (1.0, 0.4)                        # 読み取りを確かめる大きさ（0.4 は 1マス約4px。遠く・小さく写ったとき）
STROKE = 1.8                                     # 線の太さ（ICONS と同じ。24マスの座標で）
SUPER = 4                                        # イラストは4倍で描いて縮める（線をなめらかに）


# ---- イラスト（24×24 の座標。docs/common.js の ICONS と同じ形） ----

def _cubic(p0, p1, p2, p3, n=16):
    pts = []
    for i in range(n + 1):
        t = i / n
        u = 1 - t
        pts.append((u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0],
                    u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1]))
    return pts


def _wave():
    # 船の下の波（M2 21 c1.5 0 2-.8 3.3-.8 S7 21 8.3 21 …）。山と谷をつなぐ3次曲線の繰り返し
    pts, x, low = [], 2.0, True
    steps = [3.3, 3.0, 3.4, 3.3, 3.3, 3.4]
    for w in steps:
        y0, y1 = (21, 20.2) if low else (20.2, 21)
        seg = _cubic((x, y0), (x + w * 0.45, y0), (x + w * 0.55, y1), (x + w, y1))
        pts += seg if not pts else seg[1:]
        x += w
        low = not low
    return pts


def icon_shapes(kind: str) -> list[tuple[str, object]]:
    """("line", 点の列) / ("poly", 閉じた点の列) / ("dot", (x, y, r)) / ("bar", (x0, y0, x1, y1)) の並び。"""
    if kind == "fish":
        body = (_cubic((2.5, 12), (5.5, 7), (12, 5.5), (17, 10))
                + [(21.5, 7), (21.5, 17), (17, 14)]
                + _cubic((17, 14), (12, 18.5), (5.5, 17), (2.5, 12))[1:])
        return [("poly", body), ("dot", (7, 11, 0.9))]
    if kind == "boat":
        return [("poly", [(3, 15), (21, 15), (18.5, 19.5), (5.5, 19.5)]),
                ("line", [(6, 15), (6, 9), (13, 9), (16, 15)]),
                ("line", [(9, 9), (9, 5)]),
                ("line", _wave())]
    if kind == "chart":      # 棒グラフ（ICONS に無いので新しく描く）
        return [("bar", (5, 14, 8, 20)), ("bar", (10.5, 9, 13.5, 20)), ("bar", (16, 4.5, 19, 20)),
                ("line", [(3, 20.5), (21, 20.5)])]
    raise ValueError(kind)


def draw_icon(kind: str, size: int) -> Image.Image:
    """size px 角のイラスト（透明の背景）。"""
    big = size * SUPER
    s = big / 24
    img = Image.new("RGBA", (big, big), (255, 255, 255, 0))
    d = ImageDraw.Draw(img)
    w = max(1, round(STROKE * s))
    r = w / 2
    for typ, data in icon_shapes(kind):
        if typ in ("line", "poly"):
            pts = [(x * s, y * s) for x, y in data]
            if typ == "poly":
                pts = pts + [pts[0]]
            d.line(pts, fill=SEA, width=w, joint="curve")
            for x, y in (pts[0], pts[-1]):          # 線の端を丸く（stroke-linecap="round"）
                d.ellipse((x - r, y - r, x + r, y + r), fill=SEA)
        elif typ == "dot":
            x, y, rr = data
            rr = max(rr * s, r)
            d.ellipse((x * s - rr, y * s - rr, x * s + rr, y * s + rr), fill=SEA)
        elif typ == "bar":
            x0, y0, x1, y1 = data
            d.rounded_rectangle((x0 * s, y0 * s, x1 * s, y1 * s), radius=0.6 * s, fill=SEA)
    return img.resize((size, size), Image.LANCZOS)


# ---- QR ----

def load_font() -> ImageFont.FreeTypeFont | None:
    try:
        return ImageFont.truetype(str(FONT_PATH), FONT_PX)
    except OSError:
        return None


def make(url: str, label: str, font, icon: str | None, ratio: float) -> Image.Image:
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_H, border=BORDER, box_size=1)
    qr.add_data(url)
    qr.make(fit=True)
    n = qr.modules_count
    qr.box_size = max(1, TARGET_PX // (n + BORDER * 2))   # マスの大きさは整数の px にする（ぼやけないように）
    box = qr.box_size
    img = qr.make_image(fill_color="black", back_color="white").get_image().convert("RGB")

    if icon:
        # 白い四角はマスの区切りに合わせ、真ん中に置く（n は奇数なので、四角のマス数も奇数にする）
        m = max(3, round(n * ratio))
        if m % 2 == 0:
            m += 1
        x0 = (BORDER + (n - m) // 2) * box
        side = m * box
        ImageDraw.Draw(img).rounded_rectangle((x0, x0, x0 + side - 1, x0 + side - 1),
                                              radius=round(side * 0.18), fill="white")
        inner = round(side * 0.78)
        art = draw_icon(icon, inner)
        off = x0 + (side - inner) // 2
        img.paste(art, (off, off), art)

    if font is None:
        return img
    draw = ImageDraw.Draw(img)
    l, t, r, b = draw.textbbox((0, 0), label, font=font)
    pad = 8
    # 文字は余白（4マス）の外、その下に置く（余白に文字が入ると読み取りにくくなるため）
    canvas = Image.new("RGB", (img.width, img.height + (b - t) + pad), "white")
    canvas.paste(img, (0, 0))
    ImageDraw.Draw(canvas).text(((canvas.width - (r - l)) / 2 - l, img.height - t), label, fill="black", font=font)
    return canvas


def readable(img: Image.Image, url: str) -> list[str]:
    """OpenCV で読めなかった大きさの一覧（空なら全部読めた）。"""
    det = cv2.QRCodeDetector()
    failed = []
    for sc in CHECK_SCALES:
        im = img if sc == 1.0 else img.resize((round(img.width * sc), round(img.height * sc)), Image.LANCZOS)
        arr = np.array(im.convert("RGB"))[:, :, ::-1]
        text, _, _ = det.detectAndDecode(arr)
        if text != url:
            failed.append(f"{sc:g}倍")
    return failed


def wari(r: float) -> str:
    """0.15 → 「1割5分」"""
    w, b = divmod(round(r * 100), 10)
    return (f"{w}割" if w else "") + (f"{b}分" if b else "")


def build(url: str, label: str, font, icon: str | None) -> tuple[Image.Image, str]:
    """イラスト付きで作り、読めなければ小さくする。(画像, 作り方の説明) を返す。"""
    if icon is None:
        img = make(url, label, font, None, 0)
        if cv2 is None:
            return img, "イラスト無し（読み取りは未確認）"
        bad = readable(img, url)
        return img, "イラスト無し" + (f"　※警告：{'・'.join(bad)}で読めません" if bad else "（読み取り OK）")
    if cv2 is None:
        return make(url, label, font, icon, ICON_RATIOS[0]), f"イラスト {wari(ICON_RATIOS[0])}（読み取りは未確認）"
    notes = []
    for ratio in ICON_RATIOS:
        img = make(url, label, font, icon, ratio)
        bad = readable(img, url)
        if not bad:
            tried = f"（{'、'.join(notes)}）" if notes else ""
            return img, f"イラスト {wari(ratio)}（読み取り OK）{tried}"
        notes.append(f"{wari(ratio)} は{'・'.join(bad)}で読めず")
    img = make(url, label, font, None, 0)
    bad = readable(img, url)
    msg = f"※警告：イラストを {wari(ICON_RATIOS[-1])} にしても読めないため、イラスト無しで作りました（{'、'.join(notes)}）"
    if bad:
        msg += f"。イラスト無しでも{'・'.join(bad)}で読めません"
    return img, msg


def main() -> None:
    ap = argparse.ArgumentParser(description="12/12 当日に使う QR を5種類作る")
    ap.add_argument("--sample", default=DEFAULT_SAMPLE,
                    help=f"見本の箱の QR に使う記録ID（docs/records/prepared/ にあるもの。既定 {DEFAULT_SAMPLE}）")
    ap.add_argument("--no-icon", action="store_true", help="真ん中のイラストを入れない")
    args = ap.parse_args()

    if not (PREPARED / f"{args.sample}.json").exists():
        sys.exit(f"見本の記録が見つかりません：docs/records/prepared/{args.sample}.json（--sample で記録IDを指定してください）")

    OUT.mkdir(parents=True, exist_ok=True)
    font = load_font()
    if font is None:
        print(f"日本語フォント（{FONT_PATH}）が見つからないため、文字なしで作ります")
    if cv2 is None:
        print("OpenCV（opencv-python-headless）が無いため、読み取りの確認をせずに作ります")
    vessels = json.loads(VESSELS.read_text(encoding="utf-8"))

    # (ファイル名, URL, 下の文字, イラスト)
    targets = [("box_latest.png", f"{BASE_URL}record.html?id=latest", "箱のQR（ライブ）", "fish"),
               (f"box_sample_{args.sample}.png", f"{BASE_URL}record.html?id={args.sample}", "箱のQR（見本）", "fish")]
    targets += [(f"vessel_{v['vessel_id']}.png", f"{BASE_URL}vessel.html?id={v['vessel_id']}",
                 f"船のQR {v['vessel_id']} {v.get('vessel_name') or ''}".rstrip(), "boat") for v in vessels]
    targets += [("dashboard_live.png", f"{BASE_URL}catch_live.html?id=latest", "ダッシュボード（ライブ）", "chart"),
                ("dashboard_sample.png", f"{BASE_URL}catch.html", "ダッシュボード（見本）", "chart")]

    warned = 0
    for name, url, label, icon in targets:
        img, how = build(url, label, font, None if args.no_icon else icon)
        warned += "警告" in how
        path = OUT / name
        img.save(path, dpi=(DPI, DPI))
        w_cm = img.width / DPI * 2.54
        print(f"{path.relative_to(ROOT)}  {img.width}x{img.height}px（横 {w_cm:.1f}cm）  {how}")
        print(f"    → {url}")
    print(f"\n{len(targets)} 枚。300dpi で印刷すると QR の部分が約{SIZE_CM:g}cm角になります")
    if warned:
        print(f"※警告が {warned} 枚あります。上の表示を確かめてください")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
