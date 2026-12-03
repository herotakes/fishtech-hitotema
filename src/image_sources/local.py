"""ローカルのフォルダから画像を取り込む（今の取り込み元）。

フォルダの形：
    samples/thermal/
        ブリ_神経締め_3/        ← 魚ごとのフォルダ（1匹または同じ締め方の1まとまり）
            ..._061432.png      ← 時刻順で最初の1枚 = 締めた時
            ..._063105.png      ← 2枚目から = 冷えていく様子
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from .base import JST, ImageItem, ImageSource, time_from_exif, time_from_filename

MEDIA_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


class LocalFolderSource(ImageSource):
    def __init__(self, root: Path):
        self.root = Path(root)

    def list_images(self) -> list[ImageItem]:
        if not self.root.is_dir():
            raise FileNotFoundError(f"画像のフォルダがありません: {self.root}")
        items = []
        for path in sorted(self.root.rglob("*")):
            media_type = MEDIA_TYPES.get(path.suffix.lower())
            if not path.is_file() or not media_type:
                continue
            # 魚ごとのフォルダ名。root 直下に置いた画像は、ファイル名の拡張子を除いた名前を1まとまりとする
            group = path.parent.name if path.parent != self.root else path.stem
            taken_at, source = self._taken_at(path)
            items.append(ImageItem(
                key=str(path), name=path.name, group=group,
                taken_at=taken_at, taken_at_source=source, media_type=media_type,
            ))
        return items

    def read_bytes(self, item: ImageItem) -> bytes:
        return Path(item.key).read_bytes()

    @staticmethod
    def _taken_at(path: Path) -> tuple[datetime, str]:
        # 撮影情報（EXIF）→ ファイル名 → ファイルの更新時刻 の順
        t = time_from_exif(path.read_bytes())
        if t:
            return t, "exif"
        t = time_from_filename(path.name)
        if t:
            return t, "filename"
        return datetime.fromtimestamp(path.stat().st_mtime, tz=JST), "file_time"
