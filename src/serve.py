"""表示画面（docs/）をローカルで確かめるためのサーバー。どのフォルダから実行しても docs/ を公開する。

使い方: python src/serve.py        （ポート8000）
        python src/serve.py 8001   （ポートを変えるとき）

GitHub Pages と同じく docs/ が一番上になるので、本番と同じアドレスで確かめられる。
止めるときは Ctrl+C。
"""
import functools
import http.server
import re
import socket
import sys
from pathlib import Path

DOCS = Path(__file__).resolve().parent.parent / "docs"


class DualStackServer(http.server.ThreadingHTTPServer):
    """IPv6 と IPv4 の両方で受ける（localhost が ::1 でも 127.0.0.1 でも届く）"""
    address_family = socket.AF_INET6
    allow_reuse_address = False

    def server_bind(self):
        self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        super().server_bind()


def port_in_use(port: int) -> bool:
    for host in ("::1", "127.0.0.1"):
        try:
            with socket.create_connection((host, port), timeout=0.5):
                return True
        except OSError:
            pass
    return False


def main() -> None:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    m = re.search(r'name="app-version" content="(\d+)"', (DOCS / "record.html").read_text(encoding="utf-8"))
    v = m.group(1) if m else "1"
    # Windows では別のサーバーと同じポートに並んで起動できてしまうので、先に接続して確かめる
    if port_in_use(port):
        raise SystemExit(f"ポート{port}はすでに使われています。動いているサーバーを Ctrl+C で止めてから、もう一度実行してください。")
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(DOCS))
    server = DualStackServer(("::", port), handler)
    print(f"docs/ を公開しています（止めるときは Ctrl+C）")
    print(f"  http://localhost:{port}/record.html?id=latest&v={v}")
    print(f"  http://localhost:{port}/vessel.html?id=V001&v={v}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
