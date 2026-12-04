"""Claude API を呼んで、決まった形（JSON スキーマ）の答えを受け取る。温度の読み取りと AI の文章作りで共通に使う。

- APIキーは .env の ANTHROPIC_API_KEY に置く
- キーが無いとき・失敗したときも例外にせず、status で返す（処理は止めない）
- 同じ問い合わせは二度送らない（結果をキャッシュのファイルに残す。output/ はコミットしない）
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODEL = "claude-opus-5-5"

NO_KEY_MESSAGE = "Claude API のキーがありません。.env に ANTHROPIC_API_KEY=... を書いてください。この項目は要確認のまま続けます"


def load_dotenv(path: Path = ROOT / ".env") -> None:
    """.env の KEY=VALUE を環境変数に入れる（すでにある値は上書きしない）"""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


@dataclass
class Answer:
    data: dict | None   # 決まった形の答え（失敗したときは None）
    status: str         # "ok" / "no_api_key" / "error"
    message: str = ""
    cached: bool = False


class ClaudeJSON:
    """決まった形の答えを返させる。結果は cache_path に残す"""

    def __init__(self, cache_path: Path, use_cache: bool = True):
        load_dotenv()
        self.cache_path = cache_path
        self.use_cache = use_cache
        self.cache = self._load() if use_cache else {}
        self.calls = 0          # 実際に API を呼んだ回数
        self._client = None
        self._no_key = False

    def _load(self) -> dict:
        if self.cache_path.exists():
            return json.loads(self.cache_path.read_text(encoding="utf-8"))
        return {}

    def _save(self) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_text(json.dumps(self.cache, ensure_ascii=False, indent=2), encoding="utf-8")

    def is_cached(self, key: str) -> bool:
        return self.use_cache and key in self.cache

    def ask(self, key: str, content: list, schema: dict, effort: str = "medium") -> Answer:
        """key：キャッシュのキー（中身が同じなら同じキーにする）。content：メッセージの中身"""
        if self.is_cached(key):
            return Answer(self.cache[key], "ok", cached=True)
        answer = self._call(content, schema, effort)
        if answer.status == "ok" and self.use_cache:  # 失敗は残さない（次に取り直す）
            self.cache[key] = answer.data
            self._save()
        return answer

    def _call(self, content: list, schema: dict, effort: str) -> Answer:
        try:
            import anthropic
        except ImportError:
            return Answer(None, "error", "anthropic が入っていません（pip install -r requirements.txt）")
        if self._no_key:  # 一度キーが無いと分かったら、あとは呼ばない
            return Answer(None, "no_api_key", "")
        if self._client is None:
            try:
                self._client = anthropic.Anthropic()
            except Exception as e:
                self._no_key = True
                return Answer(None, "no_api_key", f"{NO_KEY_MESSAGE}（{e}）")

        self.calls += 1
        try:
            response = self._client.beta.messages.create(
                model=MODEL,
                max_tokens=16000,
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",  # 安全のための判定で断られたとき、別のモデルで続ける
                output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
                messages=[{"role": "user", "content": content}],
            )
        except anthropic.AuthenticationError:
            self._no_key = True
            return Answer(None, "no_api_key", "APIキーが正しくありません（.env の ANTHROPIC_API_KEY）")
        except anthropic.RateLimitError as e:
            return Answer(None, "error", f"API の利用回数の上限です。しばらく待ってから実行してください: {e.message}")
        except anthropic.APIStatusError as e:
            return Answer(None, "error", f"API のエラー（{e.status_code}）: {e.message}")
        except anthropic.APIConnectionError:
            return Answer(None, "error", "API に接続できません（ネットワークを確かめてください）")
        except TypeError as e:
            if "authentication" in str(e):  # APIキーが見つからないとき（SDK はリクエストの時点でこれを出す）
                self._no_key = True
                return Answer(None, "no_api_key", NO_KEY_MESSAGE)
            return Answer(None, "error", f"anthropic が古い可能性があります（pip install -U anthropic）: {e}")

        if response.stop_reason == "refusal":
            return Answer(None, "error", "API が答えを断りました")
        if response.stop_reason == "max_tokens":
            return Answer(None, "error", "API の返事が途中で切れました")
        text = next((b.text for b in response.content if b.type == "text"), "")
        try:
            return Answer(json.loads(text), "ok")
        except json.JSONDecodeError:
            return Answer(None, "error", f"API の返事を読めませんでした: {text[:100]}")
