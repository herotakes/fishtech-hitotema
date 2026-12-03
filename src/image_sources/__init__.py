"""画像の取り込み元。今はローカルのフォルダだけ。Google Drive はあとで同じ形（ImageSource）で足す。"""
from .base import ImageItem, ImageSource
from .local import LocalFolderSource

__all__ = ["ImageItem", "ImageSource", "LocalFolderSource"]
