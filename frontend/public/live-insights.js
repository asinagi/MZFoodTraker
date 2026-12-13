/* Charts for the redesigned home and detail (live-menus.js decides where they go).
   One hue (brand green) plus gray: no categorical palette, so identity is always a text label. Values are the API's own:
   no filled-in days, no interpolation, no joined requests. Every chart has a readout (tap, drag, mouse, arrow keys) and a
   table with every value; text goes through escaping (labels can come from CSV headers or provider data). */
(function (global) {
  "use strict";
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"})[c]);
  const num = (v) => typeof v === "number" && Number.isFinite(v);
  const fmt = (v) => (num(v) ? v.toLocaleString("ko-KR") : "—");
  const pct = (v) => (num(v) ? Math.round(v * 100) + "%" : "—");
  const RAMP = ["var(--viz-zero)", "#94b571", "#749b51", "#577f37", "#3d6125", "#254217"];  // validated: ordinal, light end >= 2:1
  const WEEKDAYS = ["월", "화", "수", "목", "금", "토", "일"];

  function table(summary, head, rows) {
    return '<details class="chart-table"><summary>' + esc(summary) + '</summary><table class="data-table"><thead><tr>'
      + head.map((h) => "<th>" + esc(h) + "</th>").join("") + "</tr></thead><tbody>"
      + rows.map((r) => "<tr>" + r.map((c) => "<td>" + esc(c) + "</td>").join("") + "</tr>").join("") + "</tbody></table></details>";
  }
  const readout = (text) => '<p class="chart-readout" aria-live="polite">' + esc(text) + "</p>";
  const empty = (text) => '<p class="empty-data viz-empty">' + esc(text) + "</p>";

  // ---- sparkline: null is a gap (never bridged); the latest observed point carries the end dot
  function sparkline(values, label) {
    const W = 100, H = 28, max = Math.max(1, ...values.filter(num)), n = values.length;
    if (!values.some(num)) return '<span class="viz-spark is-empty" role="img" aria-label="' + esc(label + ": 관측값 없음") + '"></span>';
    const x = (i) => (n === 1 ? W / 2 : (i / (n - 1)) * W), y = (v) => H - 2 - (v / max) * (H - 6);
    let d = "", pen = false, last = -1;
    values.forEach((v, i) => { if (num(v)) { d += (pen ? " L" : " M") + x(i).toFixed(1) + " " + y(v).toFixed(1); pen = true; last = i; } else pen = false; });
    return '<svg class="viz-spark" viewBox="0 0 ' + W + " " + H + '" preserveAspectRatio="none" role="img" aria-label="' + esc(label) + '">'
      + '<path class="viz-spark-line" d="' + d.trim() + '" vector-effect="non-scaling-stroke"></path>'
      + '<path class="viz-dot" d="M' + x(last).toFixed(1) + " " + y(values[last]).toFixed(1) + ' h0" vector-effect="non-scaling-stroke"></path></svg>';
  }

  // ---- KPI tile: label, one value, a short context line, optional sparkline
  function tile(o) {
    return '<div class="viz-tile"><p class="viz-tile-label">' + esc(o.label) + '</p><p class="viz-tile-value">' + esc(o.value)
      + (o.unit ? "<small>" + esc(o.unit) + "</small>" : "") + "</p>" + (o.sub ? '<p class="viz-tile-sub">' + esc(o.sub) + "</p>" : "")
      + (o.spark ? sparkline(o.spark, o.sparkLabel || o.label) : "") + "</div>";
  }
  const tiles = (list) => '<div class="viz-tiles' + (list.length % 2 ? " is-odd" : "") + '">' + list.join("") + "</div>";

  // ---- area chart (one series). points: [{label, full, value|null, tip}]; hit columns reuse MZDataCore.bindCharts.
  //      o.overlay: values on the same axis and unit (a moving average), dashed and never bridged over a gap;
  //      o.mark: the index of one point to ring (the peak); o.key: [[kind, text]] legend rows when there is an overlay or mark
  function area(points, o = {}) {
    const n = points.length, values = points.map((p) => (num(p.value) ? p.value : null));
    if (!values.some((v) => v !== null)) return empty(o.empty || "그릴 값이 없어요.");
    const W = 320, H = o.height || 120, max = num(o.max) ? o.max : Math.max(1, ...values.filter((v) => v !== null));
    const x = (i) => ((i + 0.5) / n) * W, y = (v) => H - (v / max) * (H - 8);
    const runs = []; let run = [];
    values.forEach((v, i) => { if (v === null) { if (run.length) runs.push(run); run = []; } else run.push(i); });
    if (run.length) runs.push(run);
    const path = (idx) => {
      if (!o.step) return idx.map((i, k) => (k ? "L" : "M") + x(i).toFixed(1) + " " + y(values[i]).toFixed(1)).join(" ");
      return idx.map((i, k) => (k ? "L" + x(i).toFixed(1) + " " + y(values[idx[k - 1]]).toFixed(1) + " " : "M") + x(i).toFixed(1) + " " + y(values[i]).toFixed(1)).join(" ");
    };
    const svg = runs.map((r) => (r.length > 1 ? '<path class="viz-area-fill" d="' + path(r) + " L" + x(r[r.length - 1]).toFixed(1) + " " + H + " L" + x(r[0]).toFixed(1) + " " + H + ' Z"></path>'
      + '<path class="viz-line" d="' + path(r) + '" vector-effect="non-scaling-stroke"></path>' : "")).join("")
      + runs.filter((r) => r.length === 1).map((r) => '<path class="viz-dot" d="M' + x(r[0]).toFixed(1) + " " + y(values[r[0]]).toFixed(1) + ' h0" vector-effect="non-scaling-stroke"></path>').join("");
    let latest = -1; values.forEach((v, i) => { if (v !== null) latest = i; });
    const end = '<path class="viz-dot" d="M' + x(latest).toFixed(1) + " " + y(values[latest]).toFixed(1) + ' h0" vector-effect="non-scaling-stroke"></path>';
    let extra = "";
    if (o.overlay) {
      let d = "", pen = false;
      o.overlay.forEach((v, i) => { if (num(v)) { d += (pen ? " L" : " M") + x(i).toFixed(1) + " " + y(Math.min(v, max)).toFixed(1); pen = true; } else pen = false; });
      if (d) extra += '<path class="viz-overlay" d="' + d.trim() + '" vector-effect="non-scaling-stroke"></path>';
    }
    if (num(o.mark) && values[o.mark] !== null && values[o.mark] !== undefined) {
      const at = "M" + x(o.mark).toFixed(1) + " " + y(values[o.mark]).toFixed(1) + " h0";
      extra += '<path class="viz-mark" d="' + at + '" vector-effect="non-scaling-stroke"></path><path class="viz-mark-hole" d="' + at + '" vector-effect="non-scaling-stroke"></path>';
    }
    const ticks = [0, Math.floor((n - 1) / 2), n - 1].filter((v, i, a) => a.indexOf(v) === i);
    return '<div class="viz-area' + (o.className ? " " + esc(o.className) : "") + '" data-chart tabindex="0" role="group" aria-label="' + esc((o.label || "영역 그래프")
      + ". 누르거나 좌우 화살표로 값을 확인할 수 있어요.") + '" style="--n:' + n + ";--h:" + H + 'px"><div class="viz-plot"><span class="viz-y-max">' + esc(o.maxLabel || fmt(max)) + '</span>'
      + '<svg viewBox="0 0 ' + W + " " + H + '" preserveAspectRatio="none" aria-hidden="true"><line class="viz-grid" x1="0" x2="' + W + '" y1="' + (H - 0.5) + '" y2="' + (H - 0.5) + '" vector-effect="non-scaling-stroke"></line>'
      + svg + end + extra + '</svg><div class="chart-bars viz-hit">' + points.map((p, i) => '<div class="live-column viz-col' + (values[i] === null ? " is-missing" : "") + '" data-i="' + i + '" data-tip="' + esc(p.tip) + '"></div>').join("")
      + '</div></div><div class="viz-x">' + ticks.map((i) => '<span style="left:' + (((i + 0.5) / n) * 100).toFixed(2) + '%">' + esc(points[i].label) + "</span>").join("") + "</div>"
      + (o.key ? '<p class="viz-key">' + o.key.map(([k, text]) => '<span class="viz-key-' + esc(k) + '"><i aria-hidden="true"></i>' + esc(text) + "</span>").join("") + "</p>" : "")
      + readout(latest >= 0 ? "최근 " + points[latest].tip : "") + "</div>"
      + table((o.tableTitle || "값 전체 보기") + " (" + n + "개)", [o.xName || "기간", o.yName || "값"], points.map((p) => [p.full || p.label, p.text ?? (values[points.indexOf(p)] === null ? "—" : fmt(p.value))]));
  }

  // ---- ranked horizontal bars, one hue; the value at the bar's end; a row may link to a food
  function bars(items, o = {}) {
    if (!items.length) return empty(o.empty || "표시할 항목이 없어요.");
    const max = Math.max(1, ...items.map((i) => (num(i.value) ? i.value : 0)));
    return '<div class="viz-bars" data-viz tabindex="0" role="group" aria-label="' + esc((o.label || "막대 목록") + ". 막대를 누르거나 위아래 화살표로 값을 확인해요.") + '"><ul>'
      + items.map((i) => '<li data-viz-cell data-tip="' + esc(i.tip || i.label + " · " + i.text) + '"' + (i.muted ? ' class="is-muted"' : "") + '><span class="viz-bar-label">'
        + (i.foodId ? '<a href="#" data-open-detail="' + esc(i.foodId) + '">' + esc(i.label) + "</a>" : esc(i.label)) + '</span><span class="viz-bar-track"><span class="viz-bar" style="width:'
        + Math.max(num(i.value) && i.value > 0 ? 2 : 0, (num(i.value) ? i.value : 0) / max * 100).toFixed(1) + '%"></span></span><span class="viz-bar-value">' + esc(i.text) + "</span></li>").join("")
      + "</ul>" + readout("") + "</div>" + (o.table === false ? "" : table(o.tableTitle || "항목 전체 보기", o.head || ["항목", "값"], items.map((i) => [i.label, i.tip ? i.tip.replace(/^[^·]*·\s*/, "") : i.text])));
  }

  // ---- treemap (squarified), one hue; "기타" in gray. items: [{label, value, tip, other}]
  function squarify(items, x, y, w, h, out) {
    if (!items.length) return out;
    const total = items.reduce((s, i) => s + i.value, 0);
    if (items.length === 1) { out.push({...items[0], x, y, w, h}); return out; }
    const short = Math.min(w, h), area = w * h;
    let row = [], best = Infinity, k = 0;
    while (k < items.length) {
      const next = row.concat(items[k]), sum = next.reduce((s, i) => s + i.value, 0) / total * area;
      const worst = Math.max(...next.map((i) => { const a = i.value / total * area, side = sum / short, len = a / side; return Math.max(side / len, len / side); }));
      if (worst > best) break;
      best = worst; row = next; k++;
    }
    const rowArea = row.reduce((s, i) => s + i.value, 0) / total * area, thick = rowArea / short;
    let pos = 0;
    row.forEach((i) => {
      const len = (i.value / total * area) / thick;
      out.push(w >= h ? {...i, x, y: y + pos, w: thick, h: len} : {...i, x: x + pos, y, w: len, h: thick});
      pos += len;
    });
    return w >= h ? squarify(items.slice(k), x + thick, y, w - thick, h, out) : squarify(items.slice(k), x, y + thick, w, h - thick, out);
  }
  function treemap(items, o = {}) {
    const list = items.filter((i) => num(i.value) && i.value > 0).sort((a, b) => (a.other ? 1 : 0) - (b.other ? 1 : 0) || b.value - a.value);
    if (!list.length) return empty(o.empty || "표시할 항목이 없어요.");
    const W = 100, H = 100, PX = 300;  // percentages; labels are placed only where the block is wide enough at 300px
    const rects = squarify(list.filter((i) => !i.other), 0, 0, W, H, []);
    const others = list.filter((i) => i.other);
    if (others.length) {  // the tail sits in a band at the bottom, its height its share of the whole
      const all = list.reduce((s, i) => s + i.value, 0), band = others[0].value / all * H;
      rects.forEach((r) => { r.y = r.y * (H - band) / H; r.h = r.h * (H - band) / H; });
      rects.push({...others[0], x: 0, y: H - band, w: W, h: band});
    }
    let unnamed = 0;
    const cells = rects.map((r) => {
      const fits = (r.w / 100 * PX) > Math.min(14, String(r.label).length) * 9 + 12 && (r.h / 100 * (o.height || 170)) > 34;
      if (!fits) unnamed++;
      return '<div data-viz-cell class="viz-tm' + (r.other ? " is-other" : "") + '" style="left:' + r.x.toFixed(3) + "%;top:" + r.y.toFixed(3) + "%;width:" + r.w.toFixed(3) + "%;height:" + r.h.toFixed(3) + '%" data-tip="' + esc(r.tip) + '">'
        + (fits ? "<span>" + esc(r.label) + "<small>" + esc(r.short || "") + "</small></span>" : "") + "</div>";
    }).join("");
    // small blocks carry no name; say how to read them until one is picked (the picked block's text replaces this line)
    return '<div class="viz-treemap" data-viz tabindex="0" role="group" aria-label="' + esc((o.label || "트리맵") + ". 칸을 누르거나 화살표로 값을 확인해요.") + '"><div class="viz-tm-area">'
      + cells + "</div>" + readout(unnamed ? "이름이 없는 작은 칸 " + unnamed + "개는 누르면 이름과 값이 보여요." : "") + "</div>"
      + table(o.tableTitle || "항목 전체 보기", o.head || ["항목", "값"], list.map((i) => [i.label, i.tip.replace(/^[^·]*·\s*/, "")]));
  }

  // ---- heatmap: rows x columns of counts; 0 is its own step (observed zero), null is "no data" (none here: counts)
  function heatmap(rows, o = {}) {
    const max = Math.max(0, ...rows.flatMap((r) => r.cells.filter(num)));
    const core = global.MZDataCore;
    return '<div class="viz-heat" data-viz data-cols="' + (rows[0]?.cells.length || 0) + '" tabindex="0" role="group" aria-label="' + esc((o.label || "히트맵") + ". 칸을 누르거나 화살표로 값을 확인해요.") + '">'
      + '<div class="viz-heat-grid" style="--cols:' + (rows[0]?.cells.length || 0) + '">' + rows.map((r) => '<span class="viz-heat-row">' + esc(r.label) + "</span>"
        + r.cells.map((v, c) => '<span data-viz-cell class="viz-heat-cell" style="background:' + RAMP[core.heatStep(v, max) ?? 0] + '" data-tip="' + esc(r.label + " " + (o.colLabel ? o.colLabel(c) : c) + " · " + (o.valueText ? o.valueText(v) : fmt(v))) + '"></span>').join("")).join("")
      + '<span></span>' + (rows[0]?.cells || []).map((_, c) => '<span class="viz-heat-col">' + (o.colTick && o.colTick(c) ? esc(o.colTick(c)) : "") + "</span>").join("") + "</div>"
      + '<div class="viz-legend" aria-hidden="true"><span>0</span>' + RAMP.map((c) => '<i style="background:' + c + '"></i>').join("") + "<span>많음 (최대 " + esc(fmt(max)) + ")</span></div>"
      + readout("") + "</div>";
  }

  // ---- network (circular layout, deterministic): nodes [{id, label, weight, foodId?}], edges [{a, b, weight, tip}]
  function network(nodes, edges, o = {}) {
    if (nodes.length < 2 || !edges.length) return empty(o.empty || "연결을 그릴 만큼 함께 나온 항목이 없어요.");
    const W = 340, H = 280, cx = W / 2, cy = H / 2, R = 84;
    const maxW = Math.max(1, ...nodes.map((n) => n.weight || 0)), maxE = Math.max(1, ...edges.map((e) => e.weight));
    const pos = {};
    nodes.forEach((n, i) => { const t = -Math.PI / 2 + (i / nodes.length) * Math.PI * 2; pos[n.id] = {x: cx + R * Math.cos(t), y: cy + R * Math.sin(t), t}; });
    const line = edges.map((e) => '<line class="viz-edge" data-a="' + esc(e.a) + '" data-b="' + esc(e.b) + '" x1="' + pos[e.a].x.toFixed(1) + '" y1="' + pos[e.a].y.toFixed(1)
      + '" x2="' + pos[e.b].x.toFixed(1) + '" y2="' + pos[e.b].y.toFixed(1) + '" stroke-width="' + (1 + (e.weight / maxE) * 5).toFixed(1) + '"></line>').join("");
    const dots = nodes.map((n) => {
      const p = pos[n.id], r = 5 + Math.sqrt((n.weight || 0) / maxW) * 9, right = Math.cos(p.t) >= -0.01;
      const lx = p.x + Math.cos(p.t) * (r + 6), ly = p.y + Math.sin(p.t) * (r + 6) + 4;
      const center = Math.abs(Math.cos(p.t)) < 0.2, room = center ? 130 : right ? W - lx - 2 : lx - 2;  // px left for the label on its side
      const lines = netLabel(String(n.label), room), up = lines.length > 1 && Math.sin(p.t) < -0.01;  // upper half: grow upward, off the dot
      return '<g data-viz-cell data-node="' + esc(n.id) + '" data-tip="' + esc(n.tip) + '"><circle class="viz-node" cx="' + p.x.toFixed(1) + '" cy="' + p.y.toFixed(1) + '" r="' + r.toFixed(1) + '"></circle>'
        + '<circle class="viz-hit-dot" cx="' + p.x.toFixed(1) + '" cy="' + p.y.toFixed(1) + '" r="' + Math.max(12, r + 4).toFixed(1) + '"></circle>'
        + '<text x="' + lx.toFixed(1) + '" y="' + (up ? ly - 12 : ly).toFixed(1) + '" text-anchor="' + (center ? "middle" : right ? "start" : "end") + '">' + esc(lines[0])
        + (lines[1] ? '<tspan class="viz-net-sub" x="' + lx.toFixed(1) + '" dy="12">' + esc(lines[1]) + "</tspan>" : "") + "</text></g>";
    }).join("");
    return '<div class="viz-network" data-viz data-kind="network" tabindex="0" role="group" aria-label="' + esc((o.label || "연결 그래프") + ". 점을 누르거나 화살표로 연결을 확인해요.") + '">'
      + '<svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="' + esc(o.label || "연결 그래프") + '">' + line + dots + "</svg>" + readout(o.hint || "") + "</div>"
      + table(o.tableTitle || "연결 전체 보기", o.head || ["항목 A", "항목 B", "값"], edges.map((e) => [labelOf(nodes, e.a), labelOf(nodes, e.b), e.text]));
  }
  const labelOf = (nodes, id) => nodes.find((n) => n.id === id)?.label ?? id;
  // A node label in the units left on its side (svg user units: the 11px name line, the 10px second line). Widths are
  // estimated per character: Hangul/CJK and "…" 1em, ( ) .4em, a space .3em, anything else .6em. A name with a parenthesis
  // such as "면류(카다이프 추정)" breaks before it onto the smaller second line instead of losing its end ("면류(카다…").
  const ems = (s) => [...s].reduce((w, c) => w + (c === "…" || c.charCodeAt(0) > 0x2e7f ? 1 : c === "(" || c === ")" ? 0.4 : c === " " ? 0.3 : 0.6), 0);
  function clip(s, room, size) {
    if (ems(s) * size <= room) return s;
    let out = "";
    for (const c of s) { if (ems(out + c + "…") * size > room) break; out += c; }
    return (out || [...s][0]) + "…";
  }
  function netLabel(label, room) {
    if (ems(label) * 11 <= room) return [label];
    const at = label.indexOf("(");
    return at > 0 ? [clip(label.slice(0, at), room, 11), clip(label.slice(at), room, 10)] : [clip(label, room, 11)];
  }

  // ---- quadrant (scatter of two different measures; median lines split it). points [{id, label, x, y, tip, foodId}]
  function quadrant(points, o = {}) {
    if (points.length < 2) return empty(o.empty || "두 축 값이 모두 있는 음식이 두 개 이상이어야 그려요.");
    const W = 340, H = 240, L = 40, B = 28, T = 12, Rp = 16;
    const xs = points.map((p) => p.x), ys = points.map((p) => p.y), med = (a) => { const s = [...a].sort((m, n) => m - n), h = s.length >> 1; return s.length % 2 ? s[h] : (s[h - 1] + s[h]) / 2; };
    const xMax = Math.max(1, ...xs), yMax = Math.max(1, ...ys), yMin = Math.min(0, ...ys), yf = o.yFmt || fmt;
    const X = (v) => L + (v / xMax) * (W - L - Rp), Y = (v) => H - B - ((v - yMin) / (yMax - yMin)) * (H - B - T);
    const mx = med(xs), my = med(ys);
    return '<div class="viz-quadrant" data-viz tabindex="0" role="group" aria-label="' + esc((o.label || "사분면") + ". 점을 누르거나 화살표로 값을 확인해요.") + '"><svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="' + esc(o.label || "사분면") + '">'
      + '<line class="viz-grid" x1="' + L + '" x2="' + (W - Rp) + '" y1="' + (H - B) + '" y2="' + (H - B) + '"></line><line class="viz-grid" x1="' + L + '" x2="' + L + '" y1="' + T + '" y2="' + (H - B) + '"></line>'
      + '<line class="viz-median" x1="' + X(mx).toFixed(1) + '" x2="' + X(mx).toFixed(1) + '" y1="' + T + '" y2="' + (H - B) + '"></line><line class="viz-median" x1="' + L + '" x2="' + (W - Rp) + '" y1="' + Y(my).toFixed(1) + '" y2="' + Y(my).toFixed(1) + '"></line>'
      + (yMin < 0 ? '<line class="viz-grid" x1="' + L + '" x2="' + (W - Rp) + '" y1="' + Y(0).toFixed(1) + '" y2="' + Y(0).toFixed(1) + '"></line><text class="viz-axis" x="' + (L - 4) + '" y="' + (Y(0) + 3).toFixed(1) + '" text-anchor="end">0</text>' : "")
      + '<text class="viz-axis" x="' + (L - 4) + '" y="' + (T + 8) + '" text-anchor="end">' + esc(yf(yMax)) + '</text><text class="viz-axis" x="' + (L - 4) + '" y="' + (H - B) + '" text-anchor="end">' + esc(yMin < 0 ? yf(yMin) : "0") + "</text>"
      + '<text class="viz-axis" x="' + (W - Rp) + '" y="' + (H - 8) + '" text-anchor="end">' + esc(fmt(xMax)) + '</text><text class="viz-axis" x="' + L + '" y="' + (H - 8) + '">0</text>'
      + '<text class="viz-axis-title" x="' + ((L + W - Rp) / 2).toFixed(0) + '" y="' + (H - 8) + '" text-anchor="middle">' + esc(o.xName) + "</text>"
      + '<text class="viz-axis-title" x="11" y="' + ((T + H - B) / 2).toFixed(0) + '" transform="rotate(-90 11 ' + ((T + H - B) / 2).toFixed(0) + ')" text-anchor="middle">' + esc(o.yName) + "</text>"
      + (() => { const labels = quadrantLabels(points.map((p) => ({x: X(p.x), y: Y(p.y), label: p.label})), W, H - B);
        return points.map((p, i) => '<g data-viz-cell data-tip="' + esc(p.tip) + '"><circle class="viz-node viz-ring" cx="' + X(p.x).toFixed(1) + '" cy="' + Y(p.y).toFixed(1) + '" r="5"></circle><circle class="viz-hit-dot" cx="' + X(p.x).toFixed(1) + '" cy="' + Y(p.y).toFixed(1) + '" r="13"></circle>'
          + (labels[i] ? '<text x="' + labels[i].x.toFixed(1) + '" y="' + labels[i].y.toFixed(1) + '">' + esc(labels[i].text) + "</text>" : "") + "</g>").join(""); })()
      + "</svg>" + readout("") + "</div>" + table(o.tableTitle || "값 전체 보기", ["음식", o.xName, o.yName], points.map((p) => [p.label, fmt(p.x), yf(p.y)]));
  }

  // Quadrant labels (screen units): points drawn on the same spot share one label ("탕후루·약과"); every label takes the first
  // side (right, left, above, below) where it stays inside the plot and clear of the labels already placed. Returns, per point,
  // {x, y, text} (left edge, baseline) or null for a point whose name is in a shared label.
  function quadrantLabels(pts, W, bottom) {
    const width = (s) => [...s].reduce((w, c) => w + (c.charCodeAt(0) > 0x2e7f ? 11 : 6.2), 0), H = 12;
    const groups = [];
    pts.forEach((p, i) => {
      const g = groups.find((q) => Math.abs(q.x - p.x) < 4 && Math.abs(q.y - p.y) < 4);
      if (g) g.members.push(i); else groups.push({x: p.x, y: p.y, members: [i]});
    });
    const placed = [], out = pts.map(() => null);
    const clear = (b) => b.l >= 0 && b.r <= W && b.t >= 0 && b.b <= bottom + 2 && !placed.some((q) => b.l < q.r && b.r > q.l && b.t < q.b && b.b > q.t);
    for (const g of groups) {
      const names = g.members.map((i) => String(pts[i].label));
      const text = names.length > 1 ? names.map((n) => n.slice(0, 5)).join("·") : names[0].slice(0, 8), w = width(text);
      const spots = [4, -8, 16, -20, 28, -32, 40, -44].flatMap((dy) => [[9, dy], [-9 - w, dy]]).concat([[-w / 2, -10], [-w / 2, 20]]);
      const box = ([dx, dy]) => ({l: g.x + dx, r: g.x + dx + w, t: g.y + dy - H + 2, b: g.y + dy + 2, x: g.x + dx, y: g.y + dy});
      const pick = spots.map(box).find(clear) || box(g.x + 9 + w <= W ? spots[0] : spots[1]);
      placed.push(pick);
      out[g.members[0]] = {x: pick.x, y: pick.y, text};
    }
    return out;
  }

  // ---- slope chart: rank in the previous window -> rank now (only foods ranked in both; new ones listed apart)
  function slope(rows, o = {}) {
    if (!rows.length) return empty(o.empty || "두 기간 모두 순위에 든 음식이 없어요.");
    const W = 340, rowH = 26, T = 22, n = Math.max(...rows.flatMap((r) => [r.before, r.after])), H = T + n * rowH, L = 110, R = W - 110;
    const Y = (rank) => T + (rank - 0.5) * rowH;
    return '<div class="viz-slope" data-viz tabindex="0" role="group" aria-label="' + esc((o.label || "순위 변화") + ". 줄을 누르거나 화살표로 값을 확인해요.") + '"><svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="' + esc(o.label || "순위 변화") + '">'
      + '<text class="viz-axis" x="' + L + '" y="12" text-anchor="middle">' + esc(o.beforeName) + '</text><text class="viz-axis" x="' + R + '" y="12" text-anchor="middle">' + esc(o.afterName) + "</text>"
      + rows.map((r) => {
        const up = r.after < r.before;
        return '<g data-viz-cell data-tip="' + esc(r.tip) + '" class="' + (up ? "is-up" : "is-flat") + '"><line class="viz-slope-line" x1="' + L + '" y1="' + Y(r.before).toFixed(1) + '" x2="' + R + '" y2="' + Y(r.after).toFixed(1) + '"></line>'
          + '<circle class="viz-node viz-ring" cx="' + L + '" cy="' + Y(r.before).toFixed(1) + '" r="4"></circle><circle class="viz-node viz-ring" cx="' + R + '" cy="' + Y(r.after).toFixed(1) + '" r="4"></circle>'
          + '<text x="' + (L - 10) + '" y="' + (Y(r.before) + 4).toFixed(1) + '" text-anchor="end">' + esc(r.before + ". " + String(r.label).slice(0, 7)) + "</text>"
          + '<text x="' + (R + 10) + '" y="' + (Y(r.after) + 4).toFixed(1) + '">' + esc(r.after + ". " + String(r.label).slice(0, 7)) + "</text>"
          + '<line class="viz-hit-line" x1="' + L + '" y1="' + Y(r.before).toFixed(1) + '" x2="' + R + '" y2="' + Y(r.after).toFixed(1) + '"></line></g>';
      }).join("") + "</svg>" + readout("") + "</div>"
      + table(o.tableTitle || "순위 전체 보기", ["음식", o.beforeName, o.afterName], rows.map((r) => [r.label, r.before + "위", r.after + "위"]));
  }

  // ---- one binder for [data-viz] charts: pointer, tap, focus and arrow keys pick a cell; the readout shows its text
  function bind(doc) {
    if (!doc || doc.mzVizBound) return;
    doc.mzVizBound = true;
    const pick = (box, cell) => {
      if (!box || !cell) return;
      box.querySelectorAll("[data-viz-cell].is-hot").forEach((c) => c.classList.remove("is-hot"));
      cell.classList.add("is-hot");
      const out = box.querySelector(".chart-readout");
      if (out) out.textContent = cell.dataset.tip || "";
      if (box.dataset.kind === "network") {
        const id = cell.dataset.node;
        box.querySelectorAll(".viz-edge").forEach((e) => e.classList.toggle("is-dim", e.dataset.a !== id && e.dataset.b !== id));
      }
    };
    const cellAt = (e) => { const c = e.target.closest && e.target.closest("[data-viz-cell]"); return c ? [c.closest("[data-viz]"), c] : null; };
    doc.addEventListener("pointerover", (e) => { const h = cellAt(e); if (h) pick(...h); });
    doc.addEventListener("click", (e) => { const h = cellAt(e); if (h && !e.target.closest("a")) pick(...h); });
    doc.addEventListener("keydown", (e) => {
      const box = e.target.closest && e.target.closest("[data-viz]");
      if (!box || e.target !== box) return;
      const cells = [...box.querySelectorAll("[data-viz-cell]")], cur = cells.findIndex((c) => c.classList.contains("is-hot"));
      const cols = Number(box.dataset.cols) || 1;
      const next = {ArrowRight: cur + 1, ArrowLeft: cur - 1, ArrowDown: cur + cols, ArrowUp: cur - cols, Home: 0, End: cells.length - 1}[e.key];
      if (next === undefined || !cells.length) return;
      e.preventDefault();
      pick(box, cells[Math.max(0, Math.min(cells.length - 1, cur < 0 ? 0 : next))]);
    });
  }

  global.MZViz = {esc, fmt, pct, WEEKDAYS, sparkline, tile, tiles, area, bars, treemap, heatmap, network, quadrant, quadrantLabels, slope, bind, table};
})(typeof window !== "undefined" ? window : globalThis);
