"""サーモカメラのアプリ（HIKMICRO Viewer）の画面に表示された温度の数字を、Claude API で読み取る。

- 読むのは、魚体を四角い範囲（R1 など）で囲んだときの平均温度 Avg
- Avg が画面に出ていない画像は None（要確認）にする。推測で数字を作らせない
- 同じ画像は二度 API に送らない（output/temp_cache.json に結果を残す）
- APIキーは .env の ANTHROPIC_API_KEY に置く。キーが無いときや失敗したときも処理は止めず、None を返す
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE_PATH = ROOT / "output" / "temp_cache.json"
MODEL = "claude-opus-5-5"
PROMPT_VERSION = "1"  # 指示を変えたら上げる（古いキャッシュを使わないため）

NO_KEY_MESSAGE = "Claude API のキーがありません。.env に ANTHROPIC_API_KEY=... を書いてください。温度は要確認のまま続けます"

PROMPT = """これはサーモカメラのアプリ（HIKMICRO Viewer）の画面です。魚の表面温度を記録するために使います。

画面に表示されている文字だけを読んでください。
1. 四角い範囲（R1、R2 などのラベルが付いた枠）の平均温度「Avg」の数字を avg_temp_c に入れる。範囲が複数あれば、魚体を囲んでいる範囲（ふつうは R1）の Avg を使い、region にそのラベルを入れる。
2. Avg の数字が画面に表示されていなければ、avg_temp_c と region は null にする。最高・最低・中心・任意の点の温度から平均を計算したり、色から推測したりしないこと。
3. seen_text には、画面に見えた温度の表示をそのまま書き写す（例：「R1 Max 26.5℃ / Min 1.1℃ / Avg 8.3℃」）。
4. 単位は℃で、数字だけを avg_temp_c に入れる。"""

SCHEMA = {
    "type": "object",
    "properties": {
        "avg_temp_c": {"type": ["number", "null"]},
        "region": {"type": ["string", "null"]},
        "seen_text": {"type": "string"},
    },
    "required": ["avg_temp_c", "region", "seen_text"],
    "additionalProperties": False,
}


@dataclass
class TempReading:
    avg_temp_c: float | None   # 魚体を囲んだ範囲の平均温度（読めなければ None）
    region: str | None         # 読んだ範囲のラベル（R1 など）
    seen_text: str             # 画面に見えた温度の表示（確認用）
    status: str                # "ok" / "no_avg"（Avg が出ていない）/ "no_api_key" / "error"
    message: str = ""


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


class TempReader:
    def __init__(self, use_cache: bool = True):
        load_dotenv()
        self.use_cache = use_cache
        self.cache = self._load_cache() if use_cache else {}
        self._client = None
        self._no_key = False

    # ---- キャッシュ ----
    @staticmethod
    def _load_cache() -> dict:
        if CACHE_PATH.exists():
            return json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        return {}

    def _save_cache(self) -> None:
        CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        CACHE_PATH.write_text(json.dumps(self.cache, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---- 読み取り ----
    def read(self, data: bytes, media_type: str) -> TempReading:
        key = f"{PROMPT_VERSION}:{MODEL}:{hashlib.sha256(data).hexdigest()}"
        if self.use_cache and key in self.cache:
            return TempReading(**self.cache[key])

        reading = self._call_api(data, media_type)
        if self.use_cache and reading.status in ("ok", "no_avg"):  # 失敗は残さない（次に取り直す）
            self.cache[key] = reading.__dict__
            self._save_cache()
        return reading

    def _call_api(self, data: bytes, media_type: str) -> TempReading:
        try:
            import anthropic
        except ImportError:
            return TempReading(None, None, "", "error", "anthropic が入っていません（pip install -r requirements.txt）")

        if self._no_key:  # 一度キーが無いと分かったら、残りの画像では API を呼ばない
            return TempReading(None, None, "", "no_api_key", "")
        if self._client is None:
            try:
                self._client = anthropic.Anthropic()
            except Exception as e:  # キーが見つからないときなど
                self._no_key = True
                return TempReading(None, None, "", "no_api_key", f"{NO_KEY_MESSAGE}（{e}）")

        try:
            response = self._client.beta.messages.create(
                model=MODEL,
                max_tokens=16000,
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",  # 安全のための判定で断られたとき、別のモデルで続ける
                output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
                messages=[{
                    "role": "user",
                    "content": [
                        {"type": "image", "source": {
                            "type": "base64", "media_type": media_type,
                            "data": base64.standard_b64encode(data).decode("utf-8"),
                        }},
                        {"type": "text", "text": PROMPT},
                    ],
                }],
            )
        except anthropic.AuthenticationError:
            return TempReading(None, None, "", "no_api_key", "APIキーが正しくありません（.env の ANTHROPIC_API_KEY）")
        except anthropic.RateLimitError as e:
            return TempReading(None, None, "", "error", f"API の利用回数の上限です。しばらく待ってから実行してください: {e.message}")
        except anthropic.APIStatusError as e:
            return TempReading(None, None, "", "error", f"API のエラー（{e.status_code}）: {e.message}")
        except anthropic.APIConnectionError:
            return TempReading(None, None, "", "error", "API に接続できません（ネットワークを確かめてください）")
        except TypeError as e:
            if "authentication" in str(e):  # APIキーが見つからないとき（SDK はリクエストの時点でこれを出す）
                self._no_key = True
                return TempReading(None, None, "", "no_api_key", NO_KEY_MESSAGE)
            # 入っている SDK が古く、引数を受け付けないとき
            return TempReading(None, None, "", "error", f"anthropic が古い可能性があります（pip install -U anthropic）: {e}")

        if response.stop_reason == "refusal":
            return TempReading(None, None, "", "error", "API が読み取りを断りました")
        if response.stop_reason == "max_tokens":
            return TempReading(None, None, "", "error", "API の返事が途中で切れました")

        text = next((b.text for b in response.content if b.type == "text"), "")
        try:
            out = json.loads(text)
        except json.JSONDecodeError:
            return TempReading(None, None, "", "error", f"API の返事を読めませんでした: {text[:100]}")

        avg = out.get("avg_temp_c")
        return TempReading(
            avg_temp_c=float(avg) if avg is not None else None,
            region=out.get("region"),
            seen_text=out.get("seen_text", ""),
            status="ok" if avg is not None else "no_avg",
        )
