"""画像の取り込み元の共通の形。

取り込み元（ローカルのフォルダ、あとで Google Drive）を差し替えられるように、
処理の側はこの形だけを使う。新しい取り込み元は ImageSource を継承して list_images と read_bytes を書く。
"""
from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

JST = timezone(timedelta(hours=9))


@dataclass(frozen=True)
class ImageItem:
    """取り込む画像1枚"""
    key: str              # 取り込み元の中で画像を指す文字（ローカルならパス、Drive ならファイルID）
    name: str             # ファイル名（例：R20261201-V001-01_061432.png）
    group: str            # 魚ごとのまとまり（ローカルならフォルダ名。例：ブリ_神経締め_3）
    taken_at: datetime    # 撮影時刻（日本時間）
    taken_at_source: str  # 撮影時刻をどこから取ったか："exif" / "filename" / "file_time"
    media_type: str       # "image/png" / "image/jpeg"


class ImageSource(ABC):
    """画像の取り込み元"""

    @abstractmethod
    def list_images(self) -> list[ImageItem]:
        """取り込む画像の一覧を返す"""

    @abstractmethod
    def read_bytes(self, item: ImageItem) -> bytes:
        """画像の中身を返す"""


# ---- 撮影時刻を決める（取り込み元に共通）----

_DATE = re.compile(r"(20\d{2})(\d{2})(\d{2})")
_TIME = re.compile(r"[_\-](\d{2})(\d{2})(\d{2})(?:\D|$)")


def time_from_filename(name: str) -> datetime | None:
    """ファイル名の日付と時刻から撮影時刻を読む。
    例：R20261201-V001-01_061432.png、Screenshot_20261201-061432.png
    """
    stem = name.rsplit(".", 1)[0]
    d = _DATE.search(stem)
    times = _TIME.findall(stem)
    if not d or not times:
        return None
    hh, mm, ss = times[-1]
    try:
        return datetime(int(d[1]), int(d[2]), int(d[3]), int(hh), int(mm), int(ss), tzinfo=JST)
    except ValueError:
        return None


def time_from_exif(data: bytes) -> datetime | None:
    """画像の撮影情報（EXIF）の撮影日時を読む。Pillow が無いとき・情報が無いときは None"""
    try:
        from io import BytesIO
        from PIL import Image
    except ImportError:
        return None
    try:
        with Image.open(BytesIO(data)) as img:
            exif = img.getexif()
            raw = exif.get_ifd(0x8769).get(36867) or exif.get(306)  # DateTimeOriginal、なければ DateTime
    except Exception:
        return None
    if not raw:
        return None
    try:
        return datetime.strptime(str(raw), "%Y:%m:%d %H:%M:%S").replace(tzinfo=JST)
    except ValueError:
        return None
