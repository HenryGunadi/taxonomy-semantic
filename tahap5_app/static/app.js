/* app.js - Frontend Tahap 5: GraphRAG + Vis.js + Chart.js + Reasoning Toggle */
const $ = (s) => document.querySelector(s);
const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (n) => Number(n).toLocaleString("id-ID");
const short = (iri) => String(iri).split(/[#/]/).pop();

let mode = "explicit";
let lastQuestion = null;
let network = null, nodesDS = null, edgesDS = null, physicsOn = true;
const charts = {};
const palette = ["#4c8dff","#e8590c","#2b8a3e","#ae3ec9","#f08c00","#0c8599","#d6336c","#5c7cfa","#74b816","#868e96","#c2255c","#1098ad"];
const colorCache = {};
function colorOf(group) {
  if (group === "Kelas") return "#868e96";
  if (!colorCache[group]) colorCache[group] = palette[Object.keys(colorCache).length % palette.length];
  return colorCache[group];
}

async function api(url, opts) {
  const r = await fetch(url, opts);
  const j = await r.json();
  if (!r.ok || j.error) throw new Error(j.error || r.statusText);
  return j;
}

/* ------------------------------------------------------------ status & toggle */
async function loadStatus() {
  try {
    const s = await api("/api/status");
    const pill = (name, x) => x.hidup
      ? `<span class="dot"></span>${name}: <b>${fmt(x.triple)}</b> triple`
      : `<span class="dot bad"></span>${name}: <b>tidak terhubung</b> (${esc(x.error || "")})`;
    $("#statusbar").innerHTML = `${pill("Eksplisit", s.explicit)} &nbsp;|&nbsp; ${pill("Reasoning", s.reasoning)} &nbsp;|&nbsp; ` +
      `Vektor: <b>${esc(s.backend_vektor)}</b> (${fmt(s.dokumen_terindeks)} dokumen) &nbsp;|&nbsp; Jawaban: <b>${s.llm ? "LLM " + esc(s.llm) : "templat berbasis fakta"}</b>`;
    $("#chips").innerHTML = s.contoh.map((c) => `<button type="button" class="chip">${esc(c)}</button>`).join("");
    document.querySelectorAll(".chip").forEach((b) => b.onclick = () => { $("#pertanyaan").value = b.textContent; $("#formCari").requestSubmit(); });
  } catch (e) { $("#statusbar").innerHTML = `<span class="dot bad"></span>${esc(e.message)}`; }
}

$("#reasoningToggle").addEventListener("change", (e) => {
  mode = e.target.checked ? "reasoning" : "explicit";
  $("#lblOn").classList.toggle("on", e.target.checked);
  $("#lblOff").classList.toggle("on", !e.target.checked);
  if (lastQuestion) runSearch(lastQuestion);
  if ($("#tab-dash").classList.contains("active")) loadDashboard();
});

document.querySelectorAll(".tab").forEach((t) => t.onclick = () => {
  document.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x === t));
  document.querySelectorAll(".tabpane").forEach((p) => p.classList.toggle("active", p.id === "tab-" + t.dataset.tab));
  if (t.dataset.tab === "dash") loadDashboard();
  if (t.dataset.tab === "cari" && network) setTimeout(() => network.fit(), 50);
});

/* ------------------------------------------------------------ pencarian */
$("#formCari").addEventListener("submit", (e) => { e.preventDefault(); const q = $("#pertanyaan").value.trim(); if (q) runSearch(q); });

async function runSearch(q) {
  lastQuestion = q;
  const btn = $("#btnCari"); btn.disabled = true; btn.textContent = "Menganalisis…";
  try {
    const d = await api("/api/search", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pertanyaan: q, mode, k: +$("#topk").value }) });
    renderResult(d);
  } catch (e) {
    $("#hasil").classList.remove("hidden");
    $("#jawaban").innerHTML = `<div class="err">${esc(e.message)}</div>`;
  } finally { btn.disabled = false; btn.textContent = "Cari & Analisis"; }
}

function renderResult(d) {
  $("#hasil").classList.remove("hidden");
  const b = $("#badgeMode"); b.textContent = d.mode === "reasoning" ? "Dengan Reasoning" : "Tanpa Reasoning"; b.className = "badge " + (d.mode === "reasoning" ? "reason" : "");
  $("#jawaban").textContent = d.jawaban;
  $("#dijawabOleh").textContent = "Disusun oleh: " + d.dijawab_oleh;
  const c = d.perbandingan, sel = d.mode === "reasoning" ? "reasoning" : "explicit";
  $("#banding").innerHTML =
    `<span class="pill ${sel === "explicit" ? "hl" : ""}">Eksplisit: <b>${fmt(c.explicit)}</b> fakta</span>` +
    `<span class="pill ${sel === "reasoning" ? "hl" : ""}">Reasoning: <b>${fmt(c.reasoning)}</b> fakta</span>` +
    `<span class="pill">Implisit baru: <b>+${fmt(c.reasoning - c.explicit)}</b></span>` +
    `<span class="pill">Fakta ditampilkan: <b>${d.jumlah_fakta}</b> (${d.jumlah_inferensi} hasil penalaran)</span>`;

  $("#rekomendasi").innerHTML = d.rekomendasi.length ? d.rekomendasi.map((r) =>
    `<div class="rekgroup"><h4>${esc(r.judul)}</h4><ul>${r.isi.map((i) => `<li>${esc(i)}</li>`).join("")}</ul>${r.catatan ? `<div class="note">${esc(r.catatan)}</div>` : ""}</div>`
  ).join("") : `<span class="muted small">Belum ada rekomendasi untuk pertanyaan ini.</span>`;

  $("#seeds").innerHTML = d.seeds.map((s) =>
    `<div class="seed" data-iri="${esc(s.iri)}"><span>${s.kind === "class" ? "◆" : "●"} ${esc(s.label)} <span class="muted small">(${esc(s.tipe)})</span></span><span class="score">${s.skor.toFixed(2)}</span></div>`).join("");
  document.querySelectorAll(".seed").forEach((el) => el.onclick = () => focusNode(el.dataset.iri));

  $("#jmlFakta").textContent = `(${d.jumlah_fakta})`;
  $("#fakta").innerHTML = d.fakta.map((f, i) =>
    `<li class="${f.inferred ? "inf" : ""}" data-i="${i}"><span class="fid">${f.id}</span>${esc(f.s_label)} <span class="pred">${esc(f.p_label)}</span> ${esc(f.o_label)}${f.inferred ? " <b style='color:var(--accent)'>⚡</b>" : ""}</li>`).join("");
  document.querySelectorAll("#fakta li").forEach((li) => li.onclick = () => explain(d.fakta[li.dataset.i]));
  drawGraph(d.graf);
}

/* ------------------------------------------------------------ penjelasan inferensi */
async function explain(f) {
  const q = new URLSearchParams({ s: f.s, p: f.p, o: f.o });
  let ex = {};
  try { ex = await api("/api/explain?" + q); } catch (e) { ex = { inferred: false, jenis: "eksplisit", detail: {} }; }
  let html = `<h3>${esc(f.id)} — ${esc(f.s_label)} ${esc(f.p_label)} ${esc(f.o_label)}</h3>`;
  if (!ex.inferred) {
    html += `<p>Fakta ini <b>eksplisit</b>: tercatat langsung di A-Box/T-Box.</p>`;
  } else {
    const d = ex.detail || {};
    html += `<p>Fakta ini <b>implisit</b> — disimpulkan oleh penalaran <b>${esc(ex.jenis)}</b>.</p>`;
    if (d.aturan) html += `<p>Aturan: <code>${esc(d.aturan)}</code></p>`;
    if (d.pengikatan_variabel) {
      html += `<p>Pengikatan variabel (<i>variable binding</i>):</p><table><tr><th>Variabel</th><th>Terikat ke</th></tr>` +
        Object.entries(d.pengikatan_variabel).map(([k, v]) => `<tr><td>?${esc(k)}</td><td>${esc(v)}</td></tr>`).join("") + `</table>`;
    }
    const extra = Object.entries(d).filter(([k]) => !["aturan", "pengikatan_variabel"].includes(k));
    if (extra.length) html += `<p class="muted small">${extra.map(([k, v]) => esc(k) + ": " + esc(v)).join(" · ")}</p>`;
  }
  $("#explainBody").innerHTML = html; $("#explainModal").classList.remove("hidden");
}
$("#closeModal").onclick = () => $("#explainModal").classList.add("hidden");
$("#explainModal").onclick = (e) => { if (e.target.id === "explainModal") e.target.classList.add("hidden"); };

/* ------------------------------------------------------------ graf Vis.js */
function visNode(n) {
  const isClass = n.group === "Kelas";
  return { id: n.id, label: n.label, title: n.title, group: n.group,
    shape: isClass ? "diamond" : "dot", size: n.seed ? 24 : 14,
    color: { background: colorOf(n.group), border: n.seed ? "#222" : colorOf(n.group), highlight: { background: colorOf(n.group), border: "#000" } },
    borderWidth: n.seed ? 3 : 1, font: { size: 12, color: getComputedStyle(document.body).color } };
}
function visEdge(e, i) {
  return { id: e.id || `${e.from}|${e.label}|${e.to}`, from: e.from, to: e.to, label: e.label, arrows: "to", dashes: !!e.inferred,
    color: { color: e.inferred ? "#e8590c" : "#8a93a3" }, width: e.inferred ? 2.5 : 1, font: { size: 10, align: "middle", strokeWidth: 0, color: "#7b8494" }, smooth: { type: "dynamic" } };
}
function drawGraph(g) {
  $("#graph .placeholder")?.remove();
  nodesDS = new vis.DataSet(g.nodes.map(visNode));
  const seen = new Set(); const es = [];
  g.edges.forEach((e) => { const v = visEdge(e); if (!seen.has(v.id)) { seen.add(v.id); es.push(v); } });
  edgesDS = new vis.DataSet(es);
  if (network) network.destroy();
  network = new vis.Network($("#graph"), { nodes: nodesDS, edges: edgesDS }, {
    physics: { enabled: physicsOn, barnesHut: { gravitationalConstant: -5000, springLength: 130 }, stabilization: { iterations: 150 } },
    interaction: { hover: true, tooltipDelay: 150 }, nodes: { font: { size: 12 } } });
  network.once("stabilizationIterationsDone", () => network.fit());
  network.on("click", (p) => {
    const box = $("#infobox");
    if (p.nodes.length) { const n = nodesDS.get(p.nodes[0]); box.innerHTML = `<b>${esc(n.label)}</b> <span class="muted">(${esc(n.group)})</span><br><span class="muted small">${esc(n.title)}</span><br><span class="small">Klik dua kali untuk memperluas tetangga.</span>`; box.classList.remove("hidden"); }
    else if (p.edges.length) { const e = edgesDS.get(p.edges[0]); box.innerHTML = `<b>${esc(nodesDS.get(e.from).label)}</b> —${esc(e.label)}→ <b>${esc(nodesDS.get(e.to).label)}</b>${e.dashes ? " <b style='color:var(--accent)'>⚡ hasil penalaran</b>" : ""}`; box.classList.remove("hidden"); }
    else box.classList.add("hidden");
  });
  network.on("doubleClick", async (p) => { if (p.nodes.length) expandNode(p.nodes[0]); });
  const groups = [...new Set(g.nodes.map((n) => n.group))];
  $("#legendGroups").innerHTML = groups.map((x) => `<span><i style="background:${colorOf(x)}"></i>${esc(x)}</span>`).join("");
}
async function expandNode(iri) {
  try {
    const d = await api(`/api/expand?iri=${encodeURIComponent(iri)}&mode=${mode}`);
    d.nodes.forEach((n) => { if (!nodesDS.get(n.id)) nodesDS.add(visNode(n)); });
    d.edges.forEach((e) => { const v = visEdge(e); if (!edgesDS.get(v.id)) edgesDS.add(v); });
  } catch (e) { $("#infobox").innerHTML = `<span class="err">${esc(e.message)}</span>`; $("#infobox").classList.remove("hidden"); }
}
function focusNode(iri) { if (network && nodesDS.get(iri)) { network.selectNodes([iri]); network.focus(iri, { scale: 1.2, animation: true }); } }
$("#btnFit").onclick = () => network && network.fit({ animation: true });
$("#btnPhys").onclick = (e) => { physicsOn = !physicsOn; e.target.textContent = "Fisika: " + (physicsOn ? "on" : "off"); network && network.setOptions({ physics: { enabled: physicsOn } }); };

/* ------------------------------------------------------------ dashboard */
function chart(id, cfg) { if (charts[id]) charts[id].destroy(); charts[id] = new Chart($("#" + id), cfg); }
async function loadDashboard() {
  try {
    const d = await api("/api/dashboard?mode=" + mode);
    const k = d.kpi;
    $("#kpis").innerHTML = [
      ["Triple eksplisit", fmt(k.triple_explicit), ""], ["Triple + reasoning", fmt(k.triple_reasoning), ""],
      ["Fakta implisit baru", "+" + fmt(k.triple_implisit), "hl"],
      ["Putusan (eksplisit → reasoning)", `${fmt(k.putusan_explicit)} → ${fmt(k.putusan_reasoning)}`, "hl"],
      ["Status kritis terdeteksi", `${k.status_kritis_explicit} → ${k.status_kritis_reasoning}`, "hl"],
    ].map(([t, v, c]) => `<div class="kpi ${c}"><div class="v">${v}</div><div class="t">${t}</div></div>`).join("");
    document.querySelectorAll(".modebadge").forEach((b) => { b.textContent = d.mode === "reasoning" ? "Dengan Reasoning" : "Tanpa Reasoning"; b.className = "badge modebadge " + (d.mode === "reasoning" ? "reason" : ""); });
    const two = (src) => ({ labels: src.labels, datasets: [
      { label: "Tanpa reasoning", data: src.explicit, backgroundColor: "#8a93a3" },
      { label: "Dengan reasoning", data: src.reasoning, backgroundColor: "#e8590c" }] });
    chart("chKelas", { type: "bar", data: two(d.kelas), options: { responsive: true, scales: { x: { ticks: { maxRotation: 60 } } } } });
    chart("chPred", { type: "bar", data: two(d.predikat), options: { indexAxis: "y", responsive: true } });
    chart("chHak", { type: "doughnut", data: { labels: d.hak.labels, datasets: [{ data: d.hak.values, backgroundColor: palette }] }, options: { plugins: { legend: { position: "right" } } } });
    chart("chWil", { type: "bar", data: { labels: d.wilayah.labels, datasets: [{ label: "Jumlah entitas", data: d.wilayah.values, backgroundColor: "#4c8dff" }] }, options: { indexAxis: "y", plugins: { legend: { display: false } } } });
    $("#statusKritis").innerHTML = d.status_kritis.length
      ? `<table><tr><th>Entitas</th><th>Status</th></tr>${d.status_kritis.map((r) => `<tr><td>${esc(r.entitas)}</td><td><b style="color:var(--accent)">${esc(r.status)}</b></td></tr>`).join("")}</table>`
      : `<p class="muted">Tidak ada status kritis pada mode ini. Aktifkan <b>Dengan Reasoning</b> untuk melihat hasil inferensi.</p>`;
    $("#wawasan").innerHTML = d.wawasan.map((w) => `<li>${esc(w)}</li>`).join("");
  } catch (e) { $("#kpis").innerHTML = `<div class="err">${esc(e.message)}</div>`; }
}

/* ------------------------------------------------------------ verifikasi */
$("#btnVerif").onclick = async () => {
  $("#verif").innerHTML = "Menjalankan kueri di kedua endpoint…";
  try {
    const rows = await api("/api/verifikasi");
    $("#verif").innerHTML = `<table><tr><th>Kueri</th><th>Deskripsi</th><th class="num">Tanpa Reasoning</th><th class="num">Dengan Reasoning</th></tr>` +
      rows.map((r, i) => `<tr><td><b>${r.id}</b></td><td>${esc(r.judul)}<br><a href="#" data-i="${i}" class="detail">lihat kueri &amp; hasil</a><div id="dt${i}" class="hidden"></div></td>
      <td class="num">${r.explicit.error ? "⚠" : fmt(r.explicit.jumlah)}</td><td class="num"><b style="color:var(--accent)">${r.reasoning.error ? "⚠" : fmt(r.reasoning.jumlah)}</b></td></tr>`).join("") + `</table>`;
    document.querySelectorAll(".detail").forEach((a) => a.onclick = (ev) => {
      ev.preventDefault(); const r = rows[a.dataset.i], el = $("#dt" + a.dataset.i);
      if (!el.classList.contains("hidden")) return el.classList.add("hidden");
      const tbl = (x) => x.error ? `<div class="err">${esc(x.error)}</div>` : x.baris.length
        ? `<table>${x.baris.slice(0, 10).map((b) => `<tr>${Object.values(b).map((v) => `<td>${esc(short(v))}</td>`).join("")}</tr>`).join("")}</table>` : `<span class="muted small">(kosong)</span>`;
      el.innerHTML = `<pre>${esc(r.sparql)}</pre><b class="small">Tanpa reasoning</b>${tbl(r.explicit)}<b class="small">Dengan reasoning</b>${tbl(r.reasoning)}`;
      el.classList.remove("hidden");
    });
  } catch (e) { $("#verif").innerHTML = `<div class="err">${esc(e.message)}</div>`; }
};

loadStatus();
