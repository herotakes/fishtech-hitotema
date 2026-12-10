"""発話の文字から、水揚げした地区（漁港・市町の名前）を探す。AI は使わない。

- 名前と地区の対応は data/catch_mock.json の districts（district と port）から作る
  例：輪島市 →「輪島市」「輪島」「輪島港」「輪島漁港」、珠洲市 →「珠洲市」「珠洲」「蛸島漁港」「蛸島」…
- 「能登」「加賀」だけでは当てない（地方の呼び名や人の名前と重なるため）。「能登町」「小木港」「加賀市」「橋立」などで当てる
- 文字のままと、ひらがなの読み（detect_events と同じそろえ方）の両方で照らし合わせる。
  読みで当てるのは、3文字以上の読みか、「市・町・港」まで含めた名前の読みだけ（「すず」「のと」だけでは当てない）
- 照らし合わせる前に、銘柄マスタの魚の名前と「○○市場」を文から外す（「スズキ」の中の「すず」が珠洲に、「金沢市場へ」が金沢市に当たらないように）
- 1つの文に違う地区が2つ以上ある・地図に無い地名（「○○港」「○○漁港」「○○市」）がある → 地区は決めず、理由を返す

使い方（試す）:
    py src/place_names.py "輪島 イワシ 30キロ"
"""
from __future__ import annotations

import json
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CATCH = ROOT / "data" / "catch_mock.json"

NO_SHORT = {"能登", "加賀"}            # 市・町を省いた形では当てない
NO_READING = {"安宅"}                  # 読み（あたか）では当てない（「あたかも」と重なるため）。文字の「安宅」では当てる
MIN_READING = 3                        # 省いた形を読みで当てるときの最低の文字数
SUFFIXES = ("漁港", "港", "市", "町")
_UNKNOWN = re.compile(r"[一-龥々〆ヵヶァ-ヴー]{1,6}?(?:漁港|港|市)(?!場)")
_MARKET = re.compile(r"[一-龥々ァ-ヴー]{0,6}市場")   # 「金沢市場へ出す」は水揚げした所ではないので外す
_DROP = re.compile(r"[\s　、。，．,.!?！？「」・]")


@dataclass
class Place:
    district: str | None                                # 見つかった地区（決められなければ None）
    heard: list[str] = field(default_factory=list)      # 聞こえた地名（文字のまま）
    reason: str | None = None                           # 決められなかった理由（要確認のメモ用）


def _stem(name: str) -> str:
    for s in SUFFIXES:
        if name.endswith(s) and len(name) > len(s):
            return name[: -len(s)]
    return name


class PlaceIndex:
    def __init__(self, districts: list[dict], brand_names: list[str] = ()):
        from detect_events import to_reading
        self._to_reading = to_reading
        forms: dict[str, str] = {}                       # 名前（文字）→ 地区
        for d in districts:
            name, port = d["district"], d.get("port") or ""
            stems = {_stem(name)} | ({_stem(port)} if port else set())
            cands = {name} | ({port} if port else set())
            for st in stems:
                if len(st) >= 2 and st not in NO_SHORT:
                    cands |= {st, st + "港", st + "漁港"}
            for c in cands:
                forms[c] = name
        self.forms = forms
        # 読み：省いた形は3文字以上だけ。市・町・港まで含めた形はいつでも
        self.readings: dict[str, tuple[str, str]] = {}   # 読み → (地区, 元の名前)
        for c, dist in forms.items():
            if any(x in c for x in NO_READING) and not c.endswith(SUFFIXES):
                continue
            r = to_reading(c).reading
            if r and (c.endswith(SUFFIXES) or len(r) >= MIN_READING):
                self.readings.setdefault(r, (dist, c))
        names = {unicodedata.normalize("NFKC", n).strip() for n in brand_names if n}
        self.fish = sorted((n for n in names if len(n) >= 2), key=len, reverse=True)

    def find(self, text: str | None) -> Place:
        if not text:
            return Place(None)
        s = unicodedata.normalize("NFKC", text)
        for n in self.fish:                              # 魚の名前を外す
            s = s.replace(n, "／")
        s = _MARKET.sub("／", s)
        found: dict[str, str] = {}                       # 地区 → 聞こえた名前
        rest = s
        for c in sorted(self.forms, key=len, reverse=True):   # 文字のまま（長い名前から）
            if c in rest:
                found.setdefault(self.forms[c], c)
                rest = rest.replace(c, "／")
        r = self._to_reading(_DROP.sub("", rest))
        for rd in sorted(self.readings, key=len, reverse=True):  # 読み
            i = r.reading.find(rd)
            if i >= 0:
                dist, _ = self.readings[rd]
                a, b = r.origin[i][0], r.origin[i + len(rd) - 1][1]
                found.setdefault(dist, r.text[a:b])
        unknown = [m.group(0) for m in _UNKNOWN.finditer(rest)]
        heard = list(found.values()) + unknown
        if unknown:
            return Place(None, heard, f"聞こえた地名（{'・'.join(unknown)}）が地図に無いため、地区は船台帳のものにした")
        if len(found) >= 2:
            return Place(None, heard, f"1つの文に地区が{len(found)}つ（{'・'.join(found.values())}）あるため、地区は船台帳のものにした")
        if found:
            return Place(next(iter(found)), heard)
        return Place(None)


def load_index(brands: list[dict] | None = None) -> PlaceIndex:
    data = json.loads(CATCH.read_text(encoding="utf-8"))
    names = [x for b in (brands or []) for x in (b.get("display_name"), b.get("name"))]
    return PlaceIndex(data["districts"], names)


def resolve(index: PlaceIndex | None, text: str | None, vessel_district: str | None) -> tuple[str | None, str, str | None]:
    """(district, district_source, 要確認の理由)。index が None（--no-place）なら船台帳のまま"""
    if index is None:
        return vessel_district, "vessel", None
    p = index.find(text)
    if p.district:
        return p.district, "spoken", None
    return vessel_district, "vessel", p.reason


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from build_record import load_masters
    idx = load_index(load_masters()["brands"])
    for t in sys.argv[1:]:
        p = idx.find(t)
        print(f"「{t}」→ {p.district or '（決まらない）'}  聞こえた地名 {p.heard}  {p.reason or ''}")
