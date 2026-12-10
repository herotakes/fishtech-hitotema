"""言葉の処理（Claude API）：発話から銘柄・本数を取り出す、仲卸・お店向けの紹介文を作る。

設計の方針：言葉の処理は AI に任せるが、AI の答えは Python で確かめる。決めきれないものは要確認にして、勝手に決めない。
- 銘柄：銘柄マスタの候補一覧を渡し、その中からだけ選ばせる。マスタに無い銘柄CDは使わない
- 本数：発話の中に数が無いのに本数が返ってきたら要確認
- 紹介文：記録の中の事実だけを渡す。紹介文の中の数字が事実に無ければ要確認
- 漁法は船台帳から決める（漁師の声からは取らない）
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from claude_client import MODEL, ClaudeJSON

ROOT = Path(__file__).resolve().parent.parent
CACHE_PATH = ROOT / "output" / "ai_cache.json"
PROMPT_VERSION = "3"  # 指示を変えたら上げる

_NUMERAL = re.compile(r"[0-9０-９一二三四五六七八九十百]")


def _key(kind: str, payload: dict) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return f"{kind}:{PROMPT_VERSION}:{MODEL}:{hashlib.sha256(raw.encode('utf-8')).hexdigest()}"


# ---- 銘柄・本数 ----

BRAND_PROMPT = """あなたは石川県の漁港で、漁師が締め作業中に話した言葉から、魚の銘柄と本数を記録する係です。

下の「締めの発話」は、漁師が魚を締めたときの声を文字起こししたものです。文字起こしの間違い、方言（金沢・能登の言い方など）、言い間違い、地方名（例：ブリの大きさによる呼び名）があり得ます。
「そのほかの発話」は、締めの前後に話した言葉です。銘柄や本数がそちらで言われていることもあります。

締めの発話ごとに、次を答えてください。
- heard：銘柄や本数として聞こえた言葉（そのまま書き写す。無ければ null）
- brand_cd：「銘柄の候補」の中から一番合う銘柄CDを選ぶ。候補に無い・どれか決めきれない・発話に魚の名前が無いときは null
- count：魚の本数（尾数）。発話の中で数が言われていなければ null。推測で入れない
- confident：銘柄と本数の両方に自信があれば true。言い間違い・方言・地方名から推し量ったときや、迷ったときは false
- reason：そう判断した理由を短く

締め方（神経締めなど）は別に決まっているので、答えなくてよいです。"""

BRAND_SCHEMA = {
    "type": "object",
    "properties": {"items": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "event_id": {"type": "string"},
            "heard": {"type": ["string", "null"]},
            "brand_cd": {"type": ["string", "null"]},
            "count": {"type": ["integer", "null"]},
            "confident": {"type": "boolean"},
            "reason": {"type": "string"},
        },
        "required": ["event_id", "heard", "brand_cd", "count", "confident", "reason"],
        "additionalProperties": False,
    }}},
    "required": ["items"],
    "additionalProperties": False,
}


@dataclass
class BrandResult:
    brand_cd: str | None = None
    brand_name: str | None = None
    count: int | None = None
    heard: str | None = None
    reason: str = ""
    reasons: list[str] = field(default_factory=list)  # 要確認の理由


def extract_brands(api: ClaudeJSON, kills: list[dict], other_texts: list[str],
                   brands: list[dict]) -> dict[str, BrandResult]:
    """kills：[{"id", "utterance_text", "segment_text"}]。戻り値は締めの id ごとの結果"""
    if not kills:
        return {}
    by_cd = {b["brand_cd"]: b for b in brands}
    payload = {
        "締めの発話": [{"event_id": k["id"], "発話": k["utterance_text"], "前後を含む発話": k["segment_text"]}
                   for k in kills],
        "そのほかの発話": other_texts,
    }
    candidates = "\n".join(f"{b['brand_cd']},{b['display_name']},{b.get('name', '')}" for b in brands)
    content = [{"type": "text", "text": f"{BRAND_PROMPT}\n\n## 銘柄の候補（銘柄CD,表示名,銘柄名）\n{candidates}\n\n"
                                        f"## 発話\n{json.dumps(payload, ensure_ascii=False, indent=2)}"}]
    answer = api.ask(_key("brands", {"p": payload, "c": candidates}), content, BRAND_SCHEMA, effort="medium")

    results = {k["id"]: BrandResult() for k in kills}
    if answer.status != "ok":
        why = "APIキーが無く読み取っていない" if answer.status == "no_api_key" else f"読み取りに失敗した（{answer.message}）"
        for r in results.values():
            r.reasons.append(f"銘柄・本数：{why}")
        return results

    texts = {k["id"]: unicodedata.normalize("NFKC", f"{k['utterance_text']} {k['segment_text']}") for k in kills}
    for item in answer.data.get("items", []):
        r = results.get(item["event_id"])
        if r is None:
            continue
        r.heard, r.reason = item.get("heard"), item.get("reason", "")
        cd = item.get("brand_cd")
        if cd is not None and str(cd) in by_cd:
            r.brand_cd, r.brand_name = str(cd), by_cd[str(cd)]["display_name"]
        elif cd is not None:
            r.reasons.append(f"銘柄：AI が銘柄マスタに無い銘柄CD「{cd}」を返した")
        if r.brand_cd is None and not r.reasons:
            r.reasons.append(f"銘柄：決めきれない（{r.reason or '発話に魚の名前が無い'}）")
        count = item.get("count")
        if count is not None:
            if count <= 0:
                r.reasons.append(f"本数：{count} はおかしい")
            elif not _NUMERAL.search(texts[item["event_id"]]):
                r.reasons.append(f"本数：締めの発話の中に数が見当たらない（AI は {count} と答えた）")
                count = None
        r.count = count if count and count > 0 else None
        if r.count is None and not any(x.startswith("本数") for x in r.reasons):
            r.reasons.append("本数：発話の中で言われていない")
        if not item.get("confident") and r.brand_cd is not None:
            r.reasons.append(f"銘柄・本数：AI の自信が低い（{r.reason}）")
    for eid, r in results.items():
        if not r.reasons and r.brand_cd is None:
            r.reasons.append("銘柄・本数：AI の答えに含まれていない")
    return results


# ---- 締めの言葉が無いとき：魚の名前を探す（全部の発話をまとめて1回で聞く）----

FISH_PROMPT = """あなたは石川県の漁港で、魚を扱う作業中に話した言葉から、魚の銘柄と本数を記録する係です。

下の「発話」は、作業中の声を文字起こししたものです（id 順）。締め方（神経締めなど）の言葉は聞き取れていません。
文字起こしの間違い、方言（金沢・能登の言い方など）、言い間違い、地方名があり得ます。

次を答えてください。
- segment_id：魚の名前が出てくる最初の発話の id。どの発話にも魚の名前が無ければ null
- heard：その発話で、銘柄や本数として聞こえた言葉（そのまま書き写す。無ければ null）
- brand_cd：「銘柄の候補」の中から一番合う銘柄CD。候補に無い・決めきれないときは null
- count：魚の本数（尾数）。発話の中で数が言われていなければ null。推測で入れない
- confident：銘柄と本数の両方に自信があれば true。推し量ったときや迷ったときは false
- reason：そう判断した理由を短く
- other_fish：ほかの発話で聞こえた、別の魚の名前（聞こえたまま。無ければ空の配列）"""

FISH_SCHEMA = {
    "type": "object",
    "properties": {
        "segment_id": {"type": ["integer", "null"]},
        "heard": {"type": ["string", "null"]},
        "brand_cd": {"type": ["string", "null"]},
        "count": {"type": ["integer", "null"]},
        "confident": {"type": "boolean"},
        "reason": {"type": "string"},
        "other_fish": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["segment_id", "heard", "brand_cd", "count", "confident", "reason", "other_fish"],
    "additionalProperties": False,
}


@dataclass
class FishResult:
    segment_id: int | None = None   # 魚の名前があった最初の発話の id（無ければ None）
    brand: BrandResult = field(default_factory=BrandResult)
    other_fish: list[str] = field(default_factory=list)
    status: str = "ok"              # "ok" / "no_api_key" / "error"
    message: str = ""


def find_fish(api: ClaudeJSON, segments: list[dict], brands: list[dict]) -> FishResult:
    """segments：[{"id", "start", "text"}]。魚の名前があった最初の発話と、その銘柄・本数を1回の問い合わせで探す"""
    res = FishResult()
    if not segments:
        return res
    by_cd = {b["brand_cd"]: b for b in brands}
    payload = [{"id": s["id"], "発話": s["text"]} for s in segments]
    candidates = "\n".join(f"{b['brand_cd']},{b['display_name']},{b.get('name', '')}" for b in brands)
    content = [{"type": "text", "text": f"{FISH_PROMPT}\n\n## 銘柄の候補（銘柄CD,表示名,銘柄名）\n{candidates}\n\n"
                                        f"## 発話\n{json.dumps(payload, ensure_ascii=False, indent=2)}"}]
    answer = api.ask(_key("fish", {"p": payload, "c": candidates}), content, FISH_SCHEMA, effort="medium")
    if answer.status != "ok":
        res.status, res.message = answer.status, answer.message
        return res

    d = answer.data
    texts = {s["id"]: s["text"] for s in segments}
    sid = d.get("segment_id")
    if sid not in texts:
        return res  # 魚の名前が無い（または知らない id）
    res.segment_id = sid
    r = res.brand
    r.heard, r.reason = d.get("heard"), d.get("reason", "")
    cd = d.get("brand_cd")
    if cd is not None and str(cd) in by_cd:
        r.brand_cd, r.brand_name = str(cd), by_cd[str(cd)]["display_name"]
    elif cd is not None:
        r.reasons.append(f"銘柄：AI が銘柄マスタに無い銘柄CD「{cd}」を返した")
    if r.brand_cd is None and not r.reasons:
        r.reasons.append(f"銘柄：決めきれない（{r.reason or '魚の名前が候補に無い'}）")
    count = d.get("count")
    if count is not None and (count <= 0 or not _NUMERAL.search(unicodedata.normalize("NFKC", texts[sid]))):
        r.reasons.append(f"本数：発話の中に数が見当たらない、またはおかしい（AI は {count} と答えた）")
        count = None
    r.count = count
    if r.count is None and not any(x.startswith("本数") for x in r.reasons):
        r.reasons.append("本数：発話の中で言われていない")
    if not d.get("confident") and r.brand_cd is not None:
        r.reasons.append(f"銘柄・本数：AI の自信が低い（{r.reason}）")
    res.other_fish = [x for x in d.get("other_fish") or [] if x]
    return res


# ---- 水揚げ：締め方の言葉は無いが、魚の名前と量がある発話（全部の発話をまとめて1回で聞く）----

LANDING_PROMPT = """あなたは石川県の漁港で、水揚げした魚の量を記録する係です。

下の「発話」は、作業中の声を文字起こししたものです（id 順）。文字起こしの間違い、方言（金沢・能登の言い方など）、言い間違い、地方名があり得ます。
「締めの発話」は、魚を締めた記録としてすでに別に記録しています。締めの発話の中の魚と量は、答えに入れないでください。

締め方の言葉が無く、魚の名前と量（例：「イワシ 30キロ」「アジ 20本」）が言われているものを、魚ごとにすべて答えてください。
- segment_id：その魚と量が言われた発話の id
- heard：魚と量として聞こえた言葉（そのまま書き写す）
- brand_cd：「銘柄の候補」の中から一番合う銘柄CD。候補に無い・決めきれないときは null
- quantity：量の数（例：30）。発話の中で数が言われていなければ null。推測で入れない
- unit：量の単位を聞こえたまま（例：「キロ」「本」「匹」「箱」）。無ければ null
- confident：魚と量の両方に自信があれば true。推し量ったときや迷ったときは false
- reason：そう判断した理由を短く

量が言われていない魚の名前だけの発話は、答えに入れないでください。当てはまるものが無ければ items は空の配列にしてください。"""

LANDING_SCHEMA = {
    "type": "object",
    "properties": {"items": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "segment_id": {"type": "integer"},
            "heard": {"type": ["string", "null"]},
            "brand_cd": {"type": ["string", "null"]},
            "quantity": {"type": ["number", "null"]},
            "unit": {"type": ["string", "null"]},
            "confident": {"type": "boolean"},
            "reason": {"type": "string"},
        },
        "required": ["segment_id", "heard", "brand_cd", "quantity", "unit", "confident", "reason"],
        "additionalProperties": False,
    }}},
    "required": ["items"],
    "additionalProperties": False,
}

# 単位は「本」と「キロ」だけ。「匹」は「本」とみなす。それ以外は聞こえたまま残して要確認（合計には足さない）
UNIT_PIECE, UNIT_KG = "本", "kg"
_UNITS = {"本": UNIT_PIECE, "匹": UNIT_PIECE, "ひき": UNIT_PIECE, "ぴき": UNIT_PIECE, "びき": UNIT_PIECE, "ほん": UNIT_PIECE,
          "ぼん": UNIT_PIECE, "ぽん": UNIT_PIECE, "キロ": UNIT_KG, "きろ": UNIT_KG, "kg": UNIT_KG, "キログラム": UNIT_KG}


def normalize_unit(unit: str | None) -> str | None:
    """「本」「匹」→ "本"、「キロ」「kg」→ "kg"。それ以外は聞こえたまま（空なら None）"""
    if not unit:
        return None
    u = unicodedata.normalize("NFKC", unit).strip().lower()
    return _UNITS.get(u, unit.strip())


@dataclass
class LandingResult:
    segment_id: int
    brand_cd: str | None = None
    brand_name: str | None = None
    heard: str | None = None
    quantity: float | None = None
    unit: str | None = None          # "本" / "kg" / 聞こえたままの単位 / None
    reasons: list[str] = field(default_factory=list)  # 要確認の理由


@dataclass
class LandingsAnswer:
    items: list[LandingResult] = field(default_factory=list)
    status: str = "ok"              # "ok" / "no_api_key" / "error"
    message: str = ""


def find_landings(api: ClaudeJSON, segments: list[dict], kill_texts: list[str], brands: list[dict]) -> LandingsAnswer:
    """segments：[{"id", "start", "text"}]、kill_texts：締めの発話の文。魚の名前と量がある発話を1回の問い合わせで探す"""
    res = LandingsAnswer()
    if not segments:
        return res
    by_cd = {b["brand_cd"]: b for b in brands}
    payload = {"発話": [{"id": s["id"], "発話": s["text"]} for s in segments], "締めの発話": kill_texts}
    candidates = "\n".join(f"{b['brand_cd']},{b['display_name']},{b.get('name', '')}" for b in brands)
    content = [{"type": "text", "text": f"{LANDING_PROMPT}\n\n## 銘柄の候補（銘柄CD,表示名,銘柄名）\n{candidates}\n\n"
                                        f"## 発話\n{json.dumps(payload, ensure_ascii=False, indent=2)}"}]
    answer = api.ask(_key("landings", {"p": payload, "c": candidates}), content, LANDING_SCHEMA, effort="medium")
    if answer.status != "ok":
        res.status, res.message = answer.status, answer.message
        return res

    texts = {s["id"]: unicodedata.normalize("NFKC", s["text"]) for s in segments}
    for item in answer.data.get("items", []):
        sid = item.get("segment_id")
        if sid not in texts:
            continue
        r = LandingResult(segment_id=sid, heard=item.get("heard"))
        cd = item.get("brand_cd")
        if cd is not None and str(cd) in by_cd:
            r.brand_cd, r.brand_name = str(cd), by_cd[str(cd)]["display_name"]
        elif cd is not None:
            r.reasons.append(f"銘柄：AI が銘柄マスタに無い銘柄CD「{cd}」を返した")
        if r.brand_cd is None and not r.reasons:
            r.reasons.append(f"銘柄：決めきれない（{item.get('reason') or '魚の名前が候補に無い'}）")
        q = item.get("quantity")
        if q is not None and (q <= 0 or not _NUMERAL.search(texts[sid])):
            r.reasons.append(f"量：発話の中に数が見当たらない、またはおかしい（AI は {q} と答えた）")
            q = None
        r.quantity = int(q) if isinstance(q, float) and q.is_integer() else q
        r.unit = normalize_unit(item.get("unit"))
        if r.quantity is None and not any(x.startswith("量") for x in r.reasons):
            r.reasons.append("量：発話の中で言われていない")
        if r.unit not in (UNIT_PIECE, UNIT_KG):
            r.reasons.append(f"単位：「{r.unit or 'なし'}」は「本」「キロ」ではない（会場の合計には足さない）")
        if not item.get("confident") and r.brand_cd is not None:
            r.reasons.append(f"魚・量：AI の自信が低い（{item.get('reason', '')}）")
        res.items.append(r)
    return res


# ---- 紹介文 ----

INTRO_PROMPT = """漁師が魚を締めた記録から、紹介文を2つ作ってください。

- text_for_buyers：仲卸向け。締め方・時刻・表面温度・冷やし方など、記録の数字をそのまま使って、根拠が分かるように書く。2〜3文、120字程度
- text_for_shops：お店（飲食店・鮮魚店）向け。記録の事実を、お客さんにも伝えやすい言葉で書く。2〜3文、100字程度

必ず守ること：
- 「記録」に書かれている事実と数字だけを使う。書かれていないこと（味・脂のり・食感・大きさ・産地の詳細・おすすめの料理など）は足さない
- 地名は「記録」の漁港だけを使う。県名・地方名・海域などを足さない
- 値が null の項目には触れない
- 温度は「表面温度」と書く（身の中の温度ではない）
- 「確認済み」「お墨付き」とは書かない（まだ漁師と漁協の確認前）
- 締め方が「漁師と漁協が確認中」のときは、「締め方は漁師と漁協が確認中です」のように事実を落ち着いて書く。
  「分からない」「記録がない」「締めたかどうか」「聞き取れなかった」のような否定的な言い方はしない。その時刻は「締めた時刻」ではなく「記録した時刻」と書く
- 漁法に「船台帳の登録」とあるときは、「船の登録では定置網の船です」のように出どころが分かる書き方にし、「定置網でとった」と言い切らない
- 記録に無いことを言い切らない
- 鮮度を言い切らない。「新鮮です」のような評価はしない
- 日本語で、です・ます調"""

INTRO_SCHEMA = {
    "type": "object",
    "properties": {"text_for_buyers": {"type": "string"}, "text_for_shops": {"type": "string"}},
    "required": ["text_for_buyers", "text_for_shops"],
    "additionalProperties": False,
}


@dataclass
class IntroResult:
    text_for_buyers: str | None = None
    text_for_shops: str | None = None
    generated: dict | None = None   # 記録の text_generated に入れる印
    reasons: list[str] = field(default_factory=list)


def _numbers(text: str) -> set[str]:
    """文の中の数字（全角も）。先頭の0は外す（06 → 6）"""
    out = set()
    for n in re.findall(r"\d+(?:\.\d+)?", unicodedata.normalize("NFKC", text)):
        out.add(n.lstrip("0") or "0")
    return out


def write_intro(api: ClaudeJSON, facts: dict) -> IntroResult:
    """facts：記録の中の事実（数字と言葉）だけをまとめたもの"""
    content = [{"type": "text", "text": f"{INTRO_PROMPT}\n\n## 記録\n{json.dumps(facts, ensure_ascii=False, indent=2)}"}]
    answer = api.ask(_key("intro", facts), content, INTRO_SCHEMA, effort="medium")
    if answer.status != "ok":
        why = "APIキーが無く作っていない" if answer.status == "no_api_key" else f"作るのに失敗した（{answer.message}）"
        return IntroResult(reasons=[f"紹介文：{why}"])

    res = IntroResult(answer.data["text_for_buyers"].strip(), answer.data["text_for_shops"].strip())
    res.generated = {"by": "ai", "model": MODEL, "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                     "reviewed": False}
    allowed = _numbers(json.dumps(facts, ensure_ascii=False))
    for label, text in (("仲卸向け", res.text_for_buyers), ("お店向け", res.text_for_shops)):
        extra = sorted(_numbers(text) - allowed)
        if extra:
            res.reasons.append(f"紹介文（{label}）：記録に無い数字「{'・'.join(extra)}」がある")
        for word in ("確認済", "お墨付き"):
            if word in text:
                res.reasons.append(f"紹介文（{label}）：確認前なのに「{word}」と書いている")
    return res
