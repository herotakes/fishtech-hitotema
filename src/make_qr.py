"""印刷用の QR を作る（箱の QR と、船ごとの QR）。

使い方:
    python src/make_qr.py

- 箱の QR：record.html?id=latest（1枚）
- 船の QR：vessel.html?id=<船ID>（docs/data/vessels.json の全部の船）
- QR に ?v= などは付けない（印刷し直さないため）
- 書き出し先は output/qr/（コミットしない）。300dpi で QR の部分が約5cm角。誤り訂正は Q、周りの余白は4マス
- QR の下に小さく説明の文字を入れる（メイリオが無ければ文字なし）
- オンラインの QR 作成サイトは使わない（パソコンの中だけで作る）
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import qrcode
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "output" / "qr"
VESSELS = ROOT / "docs" / "data" / "vessels.json"

# GitHub Pages のアドレス。リポジトリ名は変えない（印刷後に変えると QR が使えなくなる）
BASE_URL = "https://herotakes.github.io/fishtech-hitotema/"

DPI = 300
SIZE_CM = 5.0                                    # QR の部分（余白を含む）の大きさ
TARGET_PX = round(SIZE_CM / 2.54 * DPI)          # 約 591px
BORDER = 4                                       # 周りの余白（マス）
FONT_PATH = Path(r"C:\Windows\Fonts\meiryo.ttc")
FONT_PX = 32                                     # 300dpi で約 2.7mm の文字


def load_font() -> ImageFont.FreeTypeFont | None:
    try:
        return ImageFont.truetype(str(FONT_PATH), FONT_PX)
    except OSError:
        return None


def make(url: str, label: str, font: ImageFont.FreeTypeFont | None) -> Image.Image:
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_Q, border=BORDER, box_size=1)
    qr.add_data(url)
    qr.make(fit=True)
    modules = qr.modules_count + BORDER * 2
    qr.box_size = max(1, TARGET_PX // modules)   # マスの大きさは整数の px にする（ぼやけないように）
    img = qr.make_image(fill_color="black", back_color="white").get_image().convert("RGB")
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


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    font = load_font()
    if font is None:
        print(f"日本語フォント（{FONT_PATH}）が見つからないため、文字なしで作ります")
    vessels = json.loads(VESSELS.read_text(encoding="utf-8"))
    targets = [("box_latest.png", f"{BASE_URL}record.html?id=latest", "箱のQR")]
    targets += [(f"vessel_{v['vessel_id']}.png", f"{BASE_URL}vessel.html?id={v['vessel_id']}",
                 f"船のQR {v['vessel_id']} {v.get('vessel_name') or ''}".rstrip()) for v in vessels]

    for name, url, label in targets:
        img = make(url, label, font)
        path = OUT / name
        img.save(path, dpi=(DPI, DPI))
        w_cm = img.width / DPI * 2.54
        print(f"{path.relative_to(ROOT)}  {img.width}x{img.height}px（横 {w_cm:.1f}cm）")
        print(f"    → {url}")
    print(f"\n{len(targets)} 枚。300dpi で印刷すると QR の部分が約{SIZE_CM:g}cm角になります")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
