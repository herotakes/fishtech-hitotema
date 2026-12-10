// 漁獲量ダッシュボードの地図・表・切り替え（catch.html・catch_live.html で共通）。見本は design/catch_mock.html
// Catch.start：県の数字（catch.html）。Catch.live：会場の記録だけ（catch_live.html。下の方に説明）
// 使い方: const map = Catch.start({ data, mark, species }); map.setMineWidth(10)
//   data    : data/catch_mock.json の中身
//   mark    : 録画の記録を重ねるとき（catch_live.html）だけ。{ district: "珠洲市", lines: ["十一月幸丸（仮）", "ブリ 神経締め", "本数 要確認 12/8 09:41"] }
//   species : 最初に選ぶ魚種の key（無ければ「全部」）
//   戻り値の setMineWidth(w) で、この船の線の太さを変える（catch_live.html が会場の合計に合わせて段階的に太くする）
window.Catch = (() => {
  const { esc } = H;

  // 石川県の輪郭（簡略化した手描き。緯度経度）
  const OUTLINE = [[136.27,36.25],[136.33,36.32],[136.42,36.41],[136.50,36.50],[136.60,36.61],[136.66,36.69],[136.70,36.78],[136.73,36.86],[136.76,36.93],[136.73,37.02],[136.71,37.12],[136.69,37.21],[136.72,37.30],[136.79,37.37],[136.90,37.40],[137.02,37.44],[137.14,37.47],[137.26,37.50],[137.36,37.53],[137.34,37.44],[137.27,37.37],[137.22,37.30],[137.13,37.26],[137.05,37.22],[136.96,37.20],[136.92,37.13],[136.97,37.08],[137.02,37.03],[136.98,36.97],[136.90,36.88],[136.84,36.78],[136.80,36.66],[136.79,36.52],[136.76,36.40],[136.80,36.26],[136.78,36.12],[136.68,36.06],[136.56,36.15],[136.44,36.21]];
  const X = (lon) => (lon - 136.08) * 0.8 * 400;
  const Y = (lat) => (37.58 - lat) * 400;
  // 札の置き場所：能登半島の西の海（輪島市の名前と志賀町の名前の間）
  const TAG = { x: 6, y: 84, line: 20 };
  const MINE_WIDTH = 7; // この船の線の太さの既定。県の数字と桁が違うので、県の量には比例させない

  function start({ data, mark = null, species = "all" }) {
    const SP = [["all", "全部"], ...data.species.map((s) => [s.key, s.label])];
    const D = data.districts;
    const unit = data.unit || "t";
    const val = (v, s) => (s === "all" ? Object.values(v).reduce((a, b) => a + (Number(b) || 0), 0) : Number(v[s]) || 0);
    const fmt = (t) => (t >= 1000 ? (t / 1000).toFixed(1).replace(/\.0$/, "") + "千" + unit : t + unit);
    const hub = D.find((d) => d.district === data.hub);
    const kx = X(hub.lon), ky = Y(hub.lat);
    const me = mark && D.find((d) => d.district === mark.district);

    let sp = SP.some((s) => s[0] === species) ? species : "all";
    let md = "flow";
    let sel = me ? me.district : D[0].district;
    let mineWidth = MINE_WIDTH;

    const map = document.getElementById("cx-map");
    const panel = document.getElementById("cx-panel");

    // 地区から金沢への曲線（海側にふくらませる）
    const curve = (d) => {
      const x = X(d.lon), y = Y(d.lat), dx = kx - x, dy = ky - y, L = Math.hypot(dx, dy);
      let px = -dy / L, py = dx / L;
      if (px > 0) { px = -px; py = -py; }
      const cx = (x + kx) / 2 + px * L * 0.22, cy = (y + ky) / 2 + py * L * 0.22;
      return `M${x.toFixed(1)},${y.toFixed(1)} Q${cx.toFixed(1)},${cy.toFixed(1)} ${kx.toFixed(1)},${ky.toFixed(1)}`;
    };

    function draw() {
      const vals = D.map((d) => val(d.values, sp));
      const mx = Math.max(...vals, 1);
      const quiet = me ? " quiet" : "";
      let h = `<polygon points="${OUTLINE.map(([a, b]) => X(a).toFixed(1) + "," + Y(b).toFixed(1)).join(" ")}" fill="var(--land)" stroke="var(--line)" stroke-width="2" stroke-linejoin="round"/>`;
      let ringR = 10;
      if (md === "flow") {
        D.forEach((d, i) => {
          if (d === hub || !vals[i]) return;
          const w = Math.max(1.5, (24 * vals[i]) / mx), path = curve(d);
          // 記録を重ねるときは、県の線を薄い海の色にして止める
          h += `<path class="cx-flowbg${quiet}" d="${path}" stroke-width="${(w + 6).toFixed(1)}"/><path class="cx-flow${quiet}${me ? "" : " cx-ani"}" d="${path}" stroke-width="${w.toFixed(1)}"/>`;
        });
        if (me && me !== hub) h += `<path class="cx-flow mine cx-ani" d="${curve(me)}" stroke-width="${mineWidth}"/>`;
        const kr = 6 + 14 * Math.sqrt(val(hub.values, sp) / mx);
        h += `<circle cx="${kx}" cy="${ky}" r="${kr.toFixed(1)}" fill="var(--warm)" stroke="var(--land)" stroke-width="2"/>`;
        D.forEach((d) => { if (d !== hub) h += `<circle cx="${X(d.lon)}" cy="${Y(d.lat)}" r="4" fill="var(--sea)"/>`; });
        if (me === hub) ringR = kr + 5;
      } else {
        D.forEach((d, i) => {
          const r = 4 + 30 * Math.sqrt(vals[i] / mx);
          if (d === me) ringR = r + 5;
          h += `<circle class="cx-dot" tabindex="0" role="button" data-n="${esc(d.district)}" cx="${X(d.lon)}" cy="${Y(d.lat)}" r="${r.toFixed(1)}" fill="${d.district === sel ? "var(--warm)" : "var(--sea)"}" fill-opacity=".78" stroke="var(--land)" stroke-width="1.5"><title>${esc(d.district)} ${fmt(vals[i])}</title></circle>`;
        });
      }
      D.forEach((d) => {
        h += `<text class="cx-lbl${d === hub ? " big" : ""}" x="${X(d.lon) + d.label_dx}" y="${Y(d.lat) + d.label_dy}" text-anchor="${esc(d.label_anchor)}">${esc(d.district)}</text>`;
      });
      if (md === "flow") h += `<text class="cx-lbl" x="${kx + 16}" y="${ky + 22}">金沢市場へ</text>`;
      if (me) {
        h += `<circle class="cx-ring" cx="${X(me.lon)}" cy="${Y(me.lat)}" r="${ringR.toFixed(1)}"/>`;
        const lines = mark.lines.map((t, i) => `<text class="${i ? "t2" : "t1"}" x="${TAG.x + 10}" y="${TAG.y + 22 + i * TAG.line}">${esc(t)}</text>`);
        h += `<path class="cx-lead-line" d=""/><g class="cx-tag"><rect x="${TAG.x}" y="${TAG.y}" rx="6" width="10" height="${16 + mark.lines.length * TAG.line}"/>${lines.join("")}</g>`;
      }
      map.innerHTML = h;
      if (me) fitTag(X(me.lon), Y(me.lat));
      map.querySelectorAll(".cx-dot").forEach((c) => {
        const f = () => { sel = c.dataset.n; draw(); };
        c.addEventListener("click", f);
        c.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); f(); } });
      });
      panelDraw(vals);
    }

    // 札の幅を文字に合わせ、札から船の地区へ点線を引く
    function fitTag(px, py) {
      const texts = [...map.querySelectorAll(".cx-tag text")];
      const w = Math.max(...texts.map((t) => t.getComputedTextLength()), 40) + 20;
      map.querySelector(".cx-tag rect").setAttribute("width", w.toFixed(1));
      const h = 16 + texts.length * TAG.line;
      const [sx, sy] = px > TAG.x + w ? [TAG.x + w, TAG.y + h / 2] : [TAG.x + w / 2, TAG.y + h];
      map.querySelector(".cx-lead-line").setAttribute("d", `M${sx.toFixed(1)},${sy} L${px.toFixed(1)},${py.toFixed(1)}`);
    }

    const bars = (rows, mx) => rows.map((r) => `<div class="cx-row${r.hub ? " hub" : ""}${r.sel ? " sel" : ""}${r.me ? " me" : ""}">
      <span>${esc(r.n)}${r.me ? '<span class="cx-me">◀ この船</span>' : ""}</span>
      <div class="cx-bar" style="width:${((100 * r.v) / mx).toFixed(1)}%"></div><span class="cx-n">${fmt(r.v)}</span></div>`).join("");

    function panelDraw(vals) {
      const name = SP.find((s) => s[0] === sp)[1];
      const mineNote = me ? `<p>朱の線は、この船の地区から金沢への<strong>目印</strong>です。今日の会場で記録された量（キロの目安）に合わせて段階的に太くなります。県の数字とは桁が違うので、県の線の太さとは比べられません。</p>` : "";
      if (md === "flow") {
        const rows = D.map((d, i) => ({ n: d.district, v: vals[i], hub: d === hub, me: d === me })).sort((a, b) => b.v - a.v);
        const sum = rows.reduce((a, r) => a + r.v, 0), other = val(data.other.values, sp);
        panel.innerHTML = `<h2>${esc(name)}：地区ごとの水揚げ量</h2>
          <p class="cx-lead">線の太さは各地区の水揚げ量。${esc(hub.district)}は自分の地区なので円で表します。</p>${bars(rows, rows[0].v || 1)}
          <p class="cx-total">県全体 <b>${fmt(sum + other)}</b>（うち${esc(data.other.label)} ${fmt(other)}）</p>
          <div class="cx-cau"><p><strong>矢印は流れのイメージです。</strong>太さは各地区の水揚げ量で、金沢へ実際に運ばれた量ではありません。</p>${mineNote}</div>`;
      } else {
        const d = D.find((x) => x.district === sel);
        const rows = data.species.map((s) => ({ n: s.label, v: Number(d.values[s.key]) || 0, sel: s.key === sp })).sort((a, b) => b.v - a.v).slice(0, 5);
        panel.innerHTML = `<h2>${esc(d.district)}（${esc(d.port)}）${d === me ? '<span class="cx-me">◀ この船の地区</span>' : ""}</h2>
          <p class="cx-lead">円の大きさ＝${esc(name)}の水揚げ量。円を押すと地区が変わります。下は魚種トップ5。</p>${bars(rows, rows[0].v || 1)}
          <p class="cx-total">${esc(name)} <b>${fmt(val(d.values, sp))}</b></p>
          <p class="cx-cau">代表の漁港の位置に円を置いています。地区の中の漁港ごとの量は、県のデータにはありません。</p>`;
      }
    }

    const spEl = document.getElementById("cx-sp");
    spEl.innerHTML = SP.map(([k, n]) => `<button type="button" data-s="${esc(k)}" aria-pressed="${k === sp}">${esc(n)}</button>`).join("");
    spEl.addEventListener("click", (e) => {
      const b = e.target.closest("button"); if (!b) return;
      sp = b.dataset.s;
      spEl.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", x === b));
      draw();
    });
    const mdEl = document.getElementById("cx-md");
    mdEl.addEventListener("click", (e) => {
      const b = e.target.closest("button"); if (!b) return;
      md = b.dataset.m;
      if (me) sel = me.district; // 「地区ごと」は船の地区を選んだ状態から
      mdEl.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", x === b));
      draw();
    });

    // 出典・注意
    const foot = document.getElementById("cx-foot");
    if (foot) foot.innerHTML = `出典（本番）：${esc(data.source)}${data.is_mock ? "。このページの数字はすべて仮で、実際の水揚げ量ではありません" : ""}。地図の輪郭は簡略化したイメージです。<br>
      「${esc(data.other.label)}」は地図に置かず、表の合計にだけ入れています。`;
    const badge = document.getElementById("cx-mock");
    if (badge) badge.hidden = !data.is_mock;
    const year = document.getElementById("cx-year");
    if (year) year.textContent = data.year;

    draw();
    return {
      setMineWidth(w) {
        if (!me || !(w > 0) || w === mineWidth) return;
        mineWidth = w;
        draw();
      },
    };
  }

  // ---- ライブ版（catch_live.html）：会場で記録した魚（records/tally.json）だけで描く。県の数字（values）は使わない ----
  // 使い方: const map = Catch.live({ data }); map.update(rows, latest)
  //   data   : data/catch_mock.json の中身（地区の位置・代表の漁港だけ使う）
  //   rows   : 記録1件ずつ [{ district, sp, spLabel, kg, kind, quantity, unit, usable, assumed }]
  //            sp は魚種の key（species に無い魚は "cd:<銘柄CD>" か "heard:<聞こえた名前>"）、kg は目安（出せなければ null）
  //   latest : 一番新しい記録 { districts: [...], lines: ["船名", "ブリ 神経締め", "3本 12/12 10:15"] }。無ければ null（朱色を出さない）
  const LIVE_EMPTY = ["まだ記録がありません。", "魚と量を言って", "撮ってみてください"];
  const liveWidth = (kg) => (kg <= 0 ? 5 : kg < 10 ? 7 : kg < 50 ? 10 : kg < 200 ? 14 : 18);
  const fmtKg = (kg) => (kg >= 10 ? Math.round(kg).toLocaleString() : String(Math.round(kg * 10) / 10));
  const kgText = (kg) => (kg > 0 ? `約${fmtKg(kg)}kg` : "重さの目安なし");

  function live({ data }) {
    const D = data.districts;
    const hub = D.find((d) => d.district === data.hub);
    const kx = X(hub.lon), ky = Y(hub.lat);
    const map = document.getElementById("cx-map");
    const panel = document.getElementById("cx-panel");
    const spEl = document.getElementById("cx-sp");
    const mdEl = document.getElementById("cx-md");
    // 札は地図の下に足した海（陸地の一番南は y≈608）に置く。地図の範囲を下へ 100 伸ばす（catch_live.html の .cx-fig.lv と合わせる）
    map.setAttribute("viewBox", "0 0 460 700");
    const LTAG = { x: 8, y: 618, line: 20 };

    let rows = [], latest = null, sp = "all", md = "flow", sel = null;

    const curve = (d) => {
      const x = X(d.lon), y = Y(d.lat), dx = kx - x, dy = ky - y, L = Math.hypot(dx, dy);
      let px = -dy / L, py = dx / L;
      if (px > 0) { px = -px; py = -py; }
      const cx = (x + kx) / 2 + px * L * 0.22, cy = (y + ky) / 2 + py * L * 0.22;
      return `M${x.toFixed(1)},${y.toFixed(1)} Q${cx.toFixed(1)},${cy.toFixed(1)} ${kx.toFixed(1)},${ky.toFixed(1)}`;
    };

    // 地区ごと（選んだ魚種だけ）の合計。記録が無い地区は入れない
    function byDistrict() {
      const m = new Map();
      for (const r of rows) {
        if (!r.district || (sp !== "all" && r.sp !== sp)) continue;
        if (!m.has(r.district)) m.set(r.district, { n: 0, kg: 0 });
        const t = m.get(r.district);
        t.n++;
        t.kg += r.kg || 0;
      }
      return m;
    }

    const hiSet = () => new Set(latest ? latest.districts : []);

    function draw() {
      const agg = byDistrict();
      const hi = hiSet();
      const any = agg.size > 0;
      const mx = Math.max(1, ...[...agg.values()].map((t) => t.kg));
      let h = `<polygon points="${OUTLINE.map(([a, b]) => X(a).toFixed(1) + "," + Y(b).toFixed(1)).join(" ")}" fill="var(--land)" stroke="var(--line)" stroke-width="2" stroke-linejoin="round"/>`;
      let ring = null;
      const radii = new Map(); // 円・輪のある地区 → 半径（名前をその外側に出す）
      if (md === "flow") {
        // 朱色（一番新しい記録の地区）は最後に描いて上に出す
        const order = D.filter((d) => d !== hub && agg.has(d.district)).sort((a, b) => hi.has(a.district) - hi.has(b.district));
        for (const d of order) {
          const w = liveWidth(agg.get(d.district).kg), path = curve(d), mine = hi.has(d.district);
          h += `<path class="cx-flowbg${mine ? "" : " lv"}" d="${path}" stroke-width="${w + 6}"/><path class="cx-flow${mine ? " mine cx-ani" : " lv"}" d="${path}" stroke-width="${w}"><title>${esc(d.district)} ${kgText(agg.get(d.district).kg)}</title></path>`;
        }
        D.forEach((d) => { h += `<circle cx="${X(d.lon)}" cy="${Y(d.lat)}" r="4" fill="var(--sea)"/>`; });
        if (any) {
          const kr = agg.has(hub.district) ? 10 : 8;
          h += `<circle cx="${kx}" cy="${ky}" r="${kr}" fill="${hi.has(hub.district) ? "var(--warm)" : "var(--sea)"}" stroke="var(--land)" stroke-width="2"/>`;
          h += `<text class="cx-lbl" x="${kx + 16}" y="${ky + 22}">金沢市場へ</text>`;
        }
        const first = latest && D.find((d) => d.district === latest.districts[0] && agg.has(d.district));
        if (first) ring = { d: first, r: first === hub ? 15 : 10 };
      } else {
        if (any && !agg.has(sel)) sel = (latest && latest.districts.find((x) => agg.has(x))) || [...agg].sort((a, b) => b[1].kg - a[1].kg)[0][0];
        D.forEach((d) => {
          const t = agg.get(d.district);
          if (!t) { h += `<circle cx="${X(d.lon)}" cy="${Y(d.lat)}" r="4" fill="var(--sea)"/>`; return; }
          const r = 7 + 24 * Math.sqrt(t.kg / mx);
          h += `<circle class="cx-dot" tabindex="0" role="button" data-n="${esc(d.district)}" cx="${X(d.lon)}" cy="${Y(d.lat)}" r="${r.toFixed(1)}" fill="${d.district === sel ? "var(--warm)" : "var(--sea)"}" fill-opacity=".78" stroke="var(--land)" stroke-width="1.5"><title>${esc(d.district)} ${kgText(t.kg)}</title></circle>`;
          radii.set(d.district, r);
          if (latest && d.district === latest.districts[0]) ring = { d, r: r + 5 };
        });
      }
      if (ring) radii.set(ring.d.district, Math.max(ring.r, radii.get(ring.d.district) || 0));
      D.forEach((d) => {
        const [x, y, anchor] = labelAt(d, radii.get(d.district));
        h += `<text class="cx-lbl lv${d === hub ? " big" : ""}" x="${x.toFixed(1)}" y="${y.toFixed(1)}" text-anchor="${anchor}">${esc(d.district)}</text>`;
      });
      if (!any && !rows.length) { // 記録が無いときの文：地図の左上の海（輪島市より左。陸と地区の名前にかからない）
        h += `<g class="cx-live-empty">${LIVE_EMPTY.map((t, i) => `<text x="12" y="${32 + i * 24}">${esc(t)}</text>`).join("")}</g>`;
      }
      if (ring && latest) {
        h += `<circle class="cx-ring" cx="${X(ring.d.lon)}" cy="${Y(ring.d.lat)}" r="${ring.r.toFixed(1)}"/>`;
        const lines = latest.lines.map((t, i) => `<text class="${i ? "t2" : "t1"}" x="${LTAG.x + 10}" y="${LTAG.y + 22 + i * LTAG.line}">${esc(t)}</text>`);
        h += `<path class="cx-lead-line" d=""/><g class="cx-tag"><rect x="${LTAG.x}" y="${LTAG.y}" rx="6" width="10" height="${16 + latest.lines.length * LTAG.line}"/>${lines.join("")}</g>`;
      }
      map.innerHTML = h;
      if (ring && latest) fitTag(ring.d);
      map.querySelectorAll(".cx-dot").forEach((c) => {
        const f = () => { sel = c.dataset.n; draw(); };
        c.addEventListener("click", f);
        c.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); f(); } });
      });
      panelDraw(agg, hi);
    }

    // 地区の名前の位置：円・輪があれば、その外側（半径＋6）に出す。左右は地区ごとの向き（label_anchor）。地図の端からはみ出すなら反対側
    function labelAt(d, r) {
      const x = X(d.lon), y = Y(d.lat);
      if (!r) return [x + d.label_dx, y + d.label_dy, esc(d.label_anchor)];
      const w = d.district.length * (d === hub ? 15 : 13);
      let anchor = d.label_anchor === "middle" ? "middle" : d.label_anchor;
      if (anchor === "end" && x - r - 6 - w < 2) anchor = "start";
      else if (anchor === "start" && x + r + 6 + w > 458) anchor = "end";
      if (anchor === "middle") return [x, y - r - 6, "middle"];
      return [anchor === "end" ? x - r - 6 : x + r + 6, y + 5, anchor];
    }

    // 札（左下の海）の幅を文字に合わせ、札の上の辺から朱色の地区へ点線を引く
    function fitTag(d) {
      const px = X(d.lon), py = Y(d.lat);
      const texts = [...map.querySelectorAll(".cx-tag text")];
      const w = Math.max(...texts.map((t) => t.getComputedTextLength()), 40) + 20;
      map.querySelector(".cx-tag rect").setAttribute("width", w.toFixed(1));
      const sx = Math.min(Math.max(px, LTAG.x + 12), LTAG.x + w - 12);
      map.querySelector(".cx-lead-line").setAttribute("d", `M${sx.toFixed(1)},${LTAG.y} L${px.toFixed(1)},${py.toFixed(1)}`);
    }

    // 表の行：名前｜棒。内訳の文字は棒の下に出す（長くても枠からはみ出さないように折り返す）
    const bars = (list, mx) => list.map((r) => `<div class="cx-row lv${r.sel ? " sel" : ""}${r.me ? " me" : ""}">
      <span>${esc(r.n)}${r.me ? '<span class="cx-me">◀ 最新の記録</span>' : ""}</span>
      <div class="cx-bar" style="width:${((100 * r.v) / mx).toFixed(1)}%"></div><span class="cx-n">${esc(r.t)}</span></div>`).join("");

    function panelDraw(agg, hi) {
      const name = sp === "all" ? "全部" : (rows.find((r) => r.sp === sp) || {}).spLabel || "";
      if (!agg.size) {
        // 記録はあるが地区が分からないものだけのときは、「まだ記録がありません」とは出さない
        const msg = rows.length ? "地図に出せる記録はまだありません（地区が分からない記録は地図に出していません）" : LIVE_EMPTY.join("");
        panel.innerHTML = `<h2>${esc(name)}：地区ごとの会場の記録</h2><p class="cx-empty">${esc(msg)}</p>
          <p class="cx-cau">県の数字は使っていません。会場で記録された地区だけに線を引きます。</p>`;
        return;
      }
      if (md === "flow") {
        const list = [...agg].map(([n, t]) => ({ n, v: t.kg, t: kgText(t.kg), me: hi.has(n) })).sort((a, b) => b.v - a.v);
        panel.innerHTML = `<h2>${esc(name)}：地区ごとの会場の記録</h2>
          <p class="cx-lead">今日この会場で記録された量（キロの目安）。記録が無い地区は出していません。</p>${bars(list, Math.max(1, list[0].v))}
          <div class="cx-cau"><p><strong>線は流れのイメージです。</strong>太さは、その地区で記録された量に合わせて段階的に太くなります（金沢へ実際に運ばれた量ではありません）。</p>
          <p>朱色は、いちばん新しい記録の地区です。県の数字は使っていません。</p></div>`;
        return;
      }
      const d = D.find((x) => x.district === sel);
      const fish = new Map();
      for (const r of rows) {
        if (r.district !== sel || (sp !== "all" && r.sp !== sp)) continue;
        if (!fish.has(r.sp)) fish.set(r.sp, { n: r.spLabel, kg: 0, kill: 0, landKg: 0, landPieces: 0, other: 0 });
        const f = fish.get(r.sp);
        f.kg += r.kg || 0;
        if (!r.usable) f.other++;
        else if (r.kind === "kill") f.kill += r.quantity;
        else if (r.unit === "kg") f.landKg += Number(r.quantity);
        else f.landPieces += r.quantity;
      }
      const list = [...fish.values()].sort((a, b) => b.kg - a.kg).map((f) => ({
        n: f.n, v: f.kg,
        t: [f.kill ? `締め${f.kill}本` : "", f.landKg ? `水揚げ${fmtKg(f.landKg)}キロ` : "", f.landPieces ? `水揚げ${f.landPieces}本` : "",
          f.other ? `要確認${f.other}件` : "", kgText(f.kg)].filter(Boolean).join("・"),
      }));
      panel.innerHTML = `<h2>${esc(sel)}（${esc(d ? d.port : "")}）${hi.has(sel) ? '<span class="cx-me">◀ 最新の記録</span>' : ""}</h2>
        <p class="cx-lead">円の大きさ＝${esc(name)}の会場の記録（キロの目安）。円を押すと地区が変わります。下は魚ごとの内訳。</p>${bars(list, Math.max(1, list[0].v))}
        <p class="cx-total">${esc(name)} <b>${esc(kgText(agg.get(sel).kg))}</b></p>
        <p class="cx-cau">代表の漁港の位置に円を置いています。</p>`;
    }

    // 魚種のボタン：「全部」＋会場で記録された魚種だけ（量の多い順）
    function buttons() {
      const kinds = new Map();
      for (const r of rows) {
        if (!kinds.has(r.sp)) kinds.set(r.sp, { label: r.spLabel, kg: 0 });
        kinds.get(r.sp).kg += r.kg || 0;
      }
      if (sp !== "all" && !kinds.has(sp)) sp = "all";
      const list = [["all", "全部"], ...[...kinds].sort((a, b) => b[1].kg - a[1].kg).map(([k, v]) => [k, v.label])];
      spEl.innerHTML = list.map(([k, n]) => `<button type="button" data-s="${esc(k)}" aria-pressed="${k === sp}">${esc(n)}</button>`).join("");
    }

    spEl.addEventListener("click", (e) => {
      const b = e.target.closest("button"); if (!b) return;
      sp = b.dataset.s;
      spEl.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", x === b));
      draw();
    });
    mdEl.addEventListener("click", (e) => {
      const b = e.target.closest("button"); if (!b) return;
      md = b.dataset.m;
      sel = null; // 「地区ごと」は、いちばん新しい記録の地区（無ければ一番多い地区）から
      mdEl.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", x === b));
      draw();
    });

    buttons();
    draw();
    return {
      update(newRows, newLatest) {
        rows = newRows || [];
        latest = newLatest && newLatest.districts.length ? newLatest : null;
        buttons();
        draw();
      },
    };
  }

  return { start, live };
})();
