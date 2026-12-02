# fishtech-hitotema

漁師のひと手間を、鮮度の根拠として届けるデモ（石川 Fish×Tech ハッカソン 2026）。

- `CLAUDE.md`：Claude Code 向けの指示書（プロジェクトの方針・作るもの）
- `data/`：銘柄マスタ、船台帳、漁CD（元データ。`python src/build_site_data.py` で画面用に `docs/data/` へ書き出す）
- `src/`：処理スクリプト（Python）
- `docs/`：表示画面（GitHub Pages で公開。アドレスは `https://<GitHubのユーザー名>.github.io/fishtech-hitotema/`）
- `samples/`：記録データの例
