// record.html と vessel.html で共通の関数
window.H = (() => {
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const UNSET = '<span class="muted">（未登録）</span>';
  const pad = (n) => String(n).padStart(2, "0");

  // "12/1 06:14"
  const fmtTime = (iso) => {
    if (!iso) return UNSET;
    const d = new Date(iso);
    return `${d.getMonth() + 1}/${d.getDate()} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
  };
  // "2026年11月20日" / "2015年4月"
  const fmtDate = (s) => {
    if (!s) return UNSET;
    const [y, m, d] = String(s).split("-").map(Number);
    return `${y}年${m}月${d ? d + "日" : ""}`;
  };

  // 画面のバージョン（各HTMLの <meta name="app-version">。src/bump_version.py で上げる）
  const VERSION = document.querySelector('meta[name="app-version"]')?.content || "";
  const withVersion = (url) => (VERSION ? `${url}${url.includes("?") ? "&" : "?"}v=${VERSION}` : url);

  // JSON は毎回取り直す（GitHub Pages のキャッシュを避けるため、時刻を付けて読む）
  const getJson = async (url) => {
    const r = await fetch(`${url}${url.includes("?") ? "&" : "?"}t=${Date.now()}`, { cache: "no-store" });
    if (!r.ok) throw new Error(`${url} を読み込めませんでした（${r.status}）`);
    return r.json();
  };

  // 船の登録情報（県の漁船一覧表の項目）
  const registrationHtml = (v) => {
    const dims = v.dimensions_m;
    return `<dl>
      <dt>登録番号</dt><dd>${esc(v.registration_no) || UNSET}</dd>
      <dt>所属</dt><dd>${esc(v.coop_branch) || UNSET}</dd>
      <dt>根拠地</dt><dd>${esc(v.home_port) || UNSET}</dd>
      <dt>漁業種類</dt><dd>${esc(v.fishing_type) || UNSET}</dd>
      <dt>総トン数</dt><dd>${v.gross_tonnage != null ? esc(v.gross_tonnage) + " t" : UNSET}</dd>
      <dt>船体</dt><dd>${esc(v.hull_material) || UNSET}${dims ? `／長さ${esc(dims.length)}×幅${esc(dims.breadth)}×深さ${esc(dims.depth)} m` : ""}</dd>
      <dt>機関</dt><dd>${esc(v.engine_type) || UNSET}${v.horsepower != null ? `　${esc(v.horsepower)} 馬力` : ""}</dd>
      <dt>進水</dt><dd>${v.launched_on ? fmtDate(v.launched_on) : UNSET}</dd>
    </dl>
    <p class="note">漁協の台帳より。登録番号はデモ用の仮の番号です。</p>`;
  };

  // 線画のアイコン（色は文字色に合わせる）
  const svg = (d) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${d}</svg>`;
  const ICONS = {
    boat: svg('<path d="M3 15h18l-2.5 4.5h-13z"/><path d="M6 15V9h7l3 6"/><path d="M9 9V5"/><path d="M2 21c1.5 0 2-.8 3.3-.8S7 21 8.3 21s2-.8 3.4-.8 2 .8 3.3.8 2-.8 3.3-.8 2 .8 3.4.8"/>'),
    net: svg('<path d="M4 4h16l-3 16H7z"/><path d="M5.5 10h13M6.5 15h11M10 4l-1 16M14 4l1 16"/><circle cx="12" cy="3" r="1.2"/>'),
    hand: svg('<path d="M8 12V5.5a1.5 1.5 0 0 1 3 0V11"/><path d="M11 10.5v-6a1.5 1.5 0 0 1 3 0v6"/><path d="M14 10.5V6a1.5 1.5 0 0 1 3 0v7.5c0 4-2.5 7-6.5 7-3 0-4.5-1.5-6-4.5l-1.3-2.8a1.4 1.4 0 0 1 2.4-1.4L8 14"/>'),
    fish: svg('<path d="M2.5 12c3-5 9.5-6.5 14.5-2l4.5-3v10L17 14c-5 4.5-11.5 3-14.5-2z"/><circle cx="7" cy="11" r=".9" fill="currentColor"/>'),
    voice: svg('<path d="M4 5h16v11H10l-5 4v-4H4z"/><path d="M12 7.6l1 2.1 2.3.3-1.7 1.6.4 2.3-2-1.1-2 1.1.4-2.3-1.7-1.6 2.3-.3z"/>'),
    seal: svg('<circle cx="12" cy="12" r="8.5"/><path d="M8.5 12.2l2.4 2.3 4.6-4.8"/>'),
    doc: svg('<path d="M6 3h9l4 4v14H6z"/><path d="M15 3v4h4M9 12h7M9 16h7"/>'),
  };

  // ページの一番下にバージョンを小さく出す（古いページが出ていないか確かめる用）
  document.addEventListener("DOMContentLoaded", () => {
    if (!VERSION) return;
    const f = document.createElement("footer");
    f.className = "ver";
    f.textContent = `send鮮度 画面 v${VERSION}`;
    document.body.appendChild(f);
  });

  return { esc, UNSET, pad, fmtTime, fmtDate, getJson, registrationHtml, ICONS, VERSION, withVersion };
})();
