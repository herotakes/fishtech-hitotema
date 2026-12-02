"""表示画面（docs/*.html）のバージョンを1つ上げる。古いページがキャッシュで出るのを防ぐため。

使い方: python src/bump_version.py

- 各HTMLの <meta name="app-version" content="N"> を N+1 にする
- 同じHTMLの中の `?v=N` / `&v=N`（common.css・common.js やページ間のリンク）もそろえて上げる
- 箱のQRのアドレス（record.html?id=latest）にはバージョンを付けない（印刷後に変えられないため）
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
META = re.compile(r'(<meta name="app-version" content=")(\d+)(">)')


def current_version(pages: list[Path]) -> int:
    versions = set()
    for p in pages:
        m = META.search(p.read_text(encoding="utf-8"))
        if m:
            versions.add(int(m.group(2)))
    if not versions:
        raise SystemExit("app-version の meta が見つかりません")
    return max(versions)


def main() -> None:
    pages = sorted(DOCS.glob("*.html"))
    old = current_version(pages)
    new = old + 1
    for p in pages:
        text = p.read_text(encoding="utf-8")
        if not META.search(text):
            continue
        text = META.sub(lambda m: f"{m.group(1)}{new}{m.group(3)}", text)
        text = re.sub(r"([?&]v=)\d+", lambda m: f"{m.group(1)}{new}", text)
        p.write_text(text, encoding="utf-8", newline="\n")
        print(f"{p.relative_to(ROOT)}: v{old} -> v{new}")
    print()
    print("確認用のURL（ローカル: python src/serve.py を起動）")
    print(f"  http://localhost:8000/record.html?id=latest&v={new}")
    print(f"  http://localhost:8000/vessel.html?id=V001&v={new}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
