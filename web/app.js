/* AirScriber web client */
(() => {
  "use strict";
  const $ = (s, el = document) => el.querySelector(s);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  // ------------------------------------------------------------------ trusted time
  // The host system clock is wrong; the server's NTP-synced epoch is the source of truth.
  let offset = 0, offsetInit = false, TZ = "America/Chicago";
  const now = () => Date.now() + offset;
  function syncOffset(serverMs) {
    const o = serverMs - Date.now();
    offset = offsetInit ? offset * 0.9 + o * 0.1 : o;
    offsetInit = true;
  }
  let fmtTime, fmtDate, fmtTz, fmtDay;
  function setTZ(tz) {
    TZ = tz;
    fmtTime = new Intl.DateTimeFormat("en-US", { timeZone: tz, hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" });
    fmtDate = new Intl.DateTimeFormat("en-US", { timeZone: tz, weekday: "short", month: "short", day: "2-digit", year: "numeric" });
    fmtDay = new Intl.DateTimeFormat("en-US", { timeZone: tz, month: "short", day: "2-digit" });
    fmtTz = new Intl.DateTimeFormat("en-US", { timeZone: tz, timeZoneName: "short" });
  }
  setTZ(TZ);
  const tzName = (ms) => (fmtTz.formatToParts(new Date(ms)).find((p) => p.type === "timeZoneName") || {}).value || "CT";
  const ymd = (ms) => { const p = Object.fromEntries(new Intl.DateTimeFormat("en-CA", { timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(new Date(ms)).map((x) => [x.type, x.value])); return `${p.year}-${p.month}-${p.day}`; };
  function rel(ms) {
    const s = Math.max(0, (now() - ms) / 1000);
    if (s < 60) return `${Math.floor(s)}s ago`;
    if (s < 3600) return `${Math.floor(s / 60)}m ago`;
    if (s < 86400) return `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m ago`;
    return `${Math.floor(s / 86400)}d ago`;
  }
  const dur = (s) => (s < 60 ? `${s.toFixed(1)}s` : `${Math.floor(s / 60)}m${String(Math.round(s % 60)).padStart(2, "0")}s`);
  const bytes = (b) => (b > 1e9 ? (b / 1e9).toFixed(2) + " GB" : b > 1e6 ? (b / 1e6).toFixed(1) + " MB" : (b / 1e3).toFixed(0) + " KB");

  function tickClock() {
    const t = now();
    $("#clock").textContent = fmtTime.format(t);
    $("#clockDate").textContent = fmtDate.format(t).toUpperCase();
    $("#clockTz").textContent = tzName(t);
    document.querySelectorAll("[data-rel]").forEach((el) => (el.textContent = rel(+el.dataset.rel)));
  }
  setInterval(tickClock, 250);

  // ------------------------------------------------------------------ state
  const convs = new Map(); // id -> {data, el, loaded}
  let mode = "live", oldest = null, searchQ = "";
  const matchedHex = new Map(); // hex -> time

  // ------------------------------------------------------------------ API
  const api = (p) => fetch(p).then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); });
  // Admin endpoints need the X-AirScriber header (the server uses it to block cross-site requests).
  async function adminApi(p, opts = {}) {
    const headers = { "X-AirScriber": "1" };
    if (opts.body) headers["Content-Type"] = "application/json";
    const r = await fetch(p, { ...opts, headers });
    let data = null;
    try { data = await r.json(); } catch (_) { /* empty body */ }
    if (!r.ok) throw new Error((data && (data.detail || data.error)) || `HTTP ${r.status}`);
    return data;
  }
  let readOnly = false, lastStatus = null;
  // Product wording (AirScriber airband defaults; another product sends its own in /api/status "product").
  let PRODUCT = { name: "AirScriber" };
  const L = { tracker_title: "PROXIMITY // ADS-B", tracker_hint: "Click an aircraft for details", tracker_source: "ADS-B",
    tracker_offline: "ADS-B OFFLINE", contacts: "CONTACTS", col_ident: "IDENT", col_type: "TYPE", col_alt: "ALT",
    match_chip: "✈ ADS-B MATCH", no_match: "◌ NO ADS-B CONTACT MATCHED", stat_matches: "ADS-B MATCHES" };
  function applyProduct(p) {
    if (!p) return;
    PRODUCT = p; Object.assign(L, p.labels || {});
    const logo = $("#brandLogo");
    if (p.logo && !logo.src.endsWith(p.logo)) { logo.src = p.logo; logo.alt = p.name; }
    $("#trackerTitle").textContent = L.tracker_title;
    $("#radar").title = L.tracker_hint;
  }

  async function loadFeed(reset = true) {
    const feed = $("#feed");
    let url = "/api/conversations?limit=40";
    if (mode === "date") url += `&date=${$("#date").value}`;
    if (!reset && oldest) url += `&before_ms=${oldest}`;
    const list = await api(url);
    if (reset) { feed.innerHTML = ""; convs.clear(); }
    list.forEach((c) => feed.appendChild(convEl(c)));
    if (list.length) oldest = list[list.length - 1].started_ms;
    $("#more").hidden = list.length < 40;
    $("#empty").hidden = feed.children.length > 0;
    $("#feedCount").textContent = feed.children.length ? `${feed.children.length} CONVERSATIONS` : "";
  }

  // ------------------------------------------------------------------ rendering
  const INTENT_CLASS = { departing: "violet", arriving: "green", pattern: "", taxi: "", overflight: "violet", unicom: "amber", advisory: "amber" };

  function convEl(c) {
    const el = $("#tplConv").content.firstElementChild.cloneNode(true);
    el.dataset.id = c.id;
    convs.set(c.id, { data: c, el, loaded: false });
    fillConvHead(el, c);
    $(".conv-head", el).addEventListener("click", (e) => { if (!e.target.closest(".conv-play")) toggleConv(c.id); });
    $(".conv-play", el).addEventListener("click", async () => {
      const st = convs.get(c.id);
      if (!st.loaded) await openConv(c.id, false);
      playList(st.txs || [], 0, el);
    });
    return el;
  }

  function fillConvHead(el, c) {
    $(".conv-time .t", el).textContent = fmtTime.format(c.started_ms);
    $(".conv-time .d", el).innerHTML = `${esc(fmtDay.format(c.started_ms).toUpperCase())} · <span data-rel="${c.started_ms}">${rel(c.started_ms)}</span>`;
    const tags = $(".conv-tags", el);
    tags.innerHTML = (c.callsigns || []).map((cs) => `<span class="chip ${c.matched ? "amber" : ""}">${esc(cs)}</span>`).join("")
      + (c.matched ? `<span class="chip amber">${esc(L.match_chip)}</span>` : "");
    $(".conv-summary", el).textContent = c.summary || "…";
    $(".conv-meta .n", el).textContent = `${c.tx_count} TX`;
    $(".conv-meta .dur", el).textContent = dur(Math.max(0, (c.ended_ms - c.started_ms) / 1000));
    el.classList.toggle("matched", !!c.matched);
  }

  async function toggleConv(id) {
    const st = convs.get(id);
    if (st.el.classList.contains("open")) { st.el.classList.remove("open"); return; }
    await openConv(id, true);
    history.replaceState(null, "", `#c${id}`);
  }

  async function openConv(id, show) {
    const st = convs.get(id);
    const full = await api(`/api/conversations/${id}`);
    st.loaded = true;
    st.txs = full.transmissions;
    const body = $(".conv-body", st.el);
    body.innerHTML = `<div class="conv-txs"></div>
      <div class="conv-actions admin"><button class="btn sm danger del" title="Delete this conversation (asks twice)">
        <svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v6M14 11v6"/></svg>DELETE CONVERSATION</button></div>`;
    const list = $(".conv-txs", body);
    full.transmissions.forEach((t) => list.appendChild(txEl(t)));
    $(".del", body).addEventListener("click", (e) => { e.stopPropagation(); deleteConv(id); });
    if (show) st.el.classList.add("open");
  }

  // ------------------------------------------------------------------ confirm modal
  // ask() resolves true/false. armMs keeps the confirm button disabled (with a countdown) so a
  // double-click can't run through two confirmation steps at once.
  function ask({ title, step = "", html, ok, danger = true, armMs = 0, cancel = true }) {
    return new Promise((resolve) => {
      const m = $("#modal"), okB = $("#mOk"), cB = $("#mCancel");
      $("#mTitle").textContent = title;
      $("#mStep").textContent = step;
      $("#mBody").innerHTML = html;
      okB.className = "btn " + (danger ? "danger" : "primary");
      cB.hidden = !cancel;
      let left = Math.ceil(armMs / 1000), timer = null;
      const label = () => { okB.textContent = left > 0 ? `${ok} (${left})` : ok; okB.disabled = left > 0; };
      label();
      if (left > 0) timer = setInterval(() => { left--; label(); if (left <= 0) { clearInterval(timer); } }, 1000);
      const prev = document.activeElement;
      const key = (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); done(false); } };
      const done = (v) => {
        clearInterval(timer); m.hidden = true; okB.onclick = cB.onclick = m.onclick = null;
        document.removeEventListener("keydown", key, true);
        if (prev && prev.focus) prev.focus();
        resolve(v);
      };
      okB.onclick = () => { if (!okB.disabled) done(true); };
      cB.onclick = () => done(false);
      m.onclick = (e) => { if (e.target === m) done(false); };
      document.addEventListener("keydown", key, true);
      m.hidden = false;
      (cancel ? cB : okB).focus();
    });
  }

  // ------------------------------------------------------------------ delete
  async function deleteConv(id) {
    const st = convs.get(id);
    if (!st) return;
    const c = st.data, txs = st.txs || [];
    const when = `${fmtDate.format(c.started_ms).toUpperCase()} · ${fmtTime.format(c.started_ms)} ${tzName(c.started_ms)}`;
    const voice = txs.reduce((s, t) => s + (t.duration_s || 0), 0);
    const info = `<dl class="mdl"><dt>CONVERSATION</dt><dd>#${c.id}</dd><dt>STARTED</dt><dd>${esc(when)}</dd>
      <dt>TRANSMISSIONS</dt><dd>${c.tx_count} · ${dur(voice)} of audio</dd>
      <dt>CALLSIGNS</dt><dd>${esc((c.callsigns || []).join(", ") || "none")}</dd></dl>
      <p class="msum">${esc(c.summary || "")}</p>`;
    if (!(await ask({ title: "DELETE CONVERSATION?", step: "STEP 1 OF 2", ok: "CONTINUE",
      html: info + "<p>This removes its transcripts, audio recordings and ADS-B matches from the library.</p>" }))) return;
    if (!(await ask({ title: "CONFIRM PERMANENT DELETION", step: "STEP 2 OF 2", ok: "PERMANENTLY DELETE", armMs: 2000,
      html: `<p class="warnline">Conversation #${c.id} (${c.tx_count} transmission${c.tx_count === 1 ? "" : "s"}, ${esc(when)}) will be permanently deleted.</p>
             <p><b>This cannot be undone.</b> The audio files are deleted from disk, not moved to the Recycle Bin.</p>` }))) return;
    try {
      const r = await adminApi(`/api/conversations/${id}?started_ms=${c.started_ms}`, { method: "DELETE" });
      removeConv(id);
      event("rej", `DELETED CONVERSATION #${id} · ${r.transmissions} TX · ${r.audio_removed} AUDIO FILES`);
      if (r.audio_failed.length) event("rej", `${r.audio_failed.length} audio file(s) could not be removed from disk`);
    } catch (e) {
      event("rej", `DELETE FAILED · ${e.message}`);
      await ask({ title: "DELETE FAILED", html: `<p>${esc(e.message)}</p>`, ok: "OK", danger: false, cancel: false });
    }
  }

  function removeConv(id) {
    if (player.tx && player.tx.conversation_id === id) stopPlayer();
    const st = convs.get(id);
    if (st) { st.el.remove(); convs.delete(id); }
    document.querySelectorAll(`#feed [data-conv="${id}"]`).forEach((el) => el.remove());   // search results
    if (location.hash === `#c${id}`) history.replaceState(null, "", location.pathname);
    if (mode !== "search") {
      const n = $("#feed").children.length;
      $("#feedCount").textContent = n ? `${n} CONVERSATIONS` : "";
      $("#empty").hidden = n > 0;
    }
  }

  function confBar(c) {
    const pct = Math.round((c || 0) * 100);
    const col = pct > 70 ? "var(--green)" : pct > 45 ? "var(--amber)" : "var(--red)";
    return `<span class="conf" title="recognition confidence">CONF <i style="--w:${pct}%;--c:${col}"></i>${pct}%</span>`;
  }

  function highlight(text) {
    let h = esc(text);
    if (mode === "search" && searchQ) {
      searchQ.split(/\s+/).filter(Boolean).forEach((w) => {
        h = h.replace(new RegExp(`(${w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")})`, "gi"), "<mark>$1</mark>");
      });
    }
    return h;
  }

  function flightHtml(f) {
    const hd = (f.extra && f.extra.hexdb) || {};
    const rows = [
      ["REG", f.registration], ["CALLSIGN", f.callsign], ["TYPE", [f.aircraft_type, hd.Manufacturer, hd.Type].filter(Boolean).join(" · ")],
      ["OWNER", hd.RegisteredOwners || (f.extra && f.extra.ownOp)], ["ALTITUDE", f.alt_ft != null ? `${f.alt_ft.toLocaleString()} ft` : null],
      ["SPEED", f.gs_kt != null ? `${Math.round(f.gs_kt)} kt` : null], ["TRACK", f.track != null ? `${Math.round(f.track)}°` : null],
      ["RANGE", f.dist_nm != null ? `${f.dist_nm} NM from field` : null], ["ICAO HEX", f.hex && f.hex.toUpperCase()],
    ].filter((r) => r[1]);
    const links = Object.entries(f.links || {}).map(([k, v]) => `<a href="${esc(v)}" target="_blank" rel="noopener">${esc(k)} ↗</a>`).join("");
    return `<div class="flight"><div class="ftitle">✈ ${esc(f.registration || f.callsign || f.hex)}<span>heard “${esc(f.heard_callsign)}” · match ${Math.round(f.score)} · ${esc(f.source || "")}</span></div>
      ${rows.map(([k, v]) => `<dt>${k}</dt><dd>${esc(v)}</dd>`).join("")}<div class="links">${links}</div></div>`;
  }

  function txEl(t) {
    const el = document.createElement("div");
    el.className = "tx";
    el.dataset.tx = t.id;
    renderTx(el, t);
    return el;
  }

  function renderTx(el, t) {
    el._tx = t;
    const text = t.corrected_text || t.clean_text || t.raw_text;
    const label = (m) => (m || "").replace(/^whisper-/, "").replace(/-ct2$/, "").toUpperCase();
    const chips = [
      t.corrected_text ? `<span class="chip green" title="Corrected by you">✔ VERIFIED</span>` : "",
      t.clip_pct > 1 ? `<span class="chip red" title="Input was overdriven (clipped) for ${t.clip_pct}% of this transmission - turn the radio volume down">CLIPPED ${Math.round(t.clip_pct)}%</span>` : "",
      t.intent && t.intent !== "other" ? `<span class="chip ${INTENT_CLASS[t.intent] || ""}">${esc(t.intent.toUpperCase())}</span>` : "",
      t.runway ? `<span class="chip">RWY ${esc(t.runway)}</span>` : "",
      t.aircraft_type ? `<span class="chip violet">${esc(t.aircraft_type.toUpperCase())}</span>` : "",
      ...(t.callsigns || []).map((c) => `<span class="chip amber">${esc(c)}</span>`),
    ].join("");
    const flights = (t.flights || []).map(flightHtml).join("");
    const noContact = t.enriched && (t.callsigns || []).length && !(t.flights || []).length
      ? `<div class="nocontact">${esc(L.no_match)}</div>` : "";
    el.innerHTML = `
      <button class="tx-play" aria-label="play"></button>
      <div>
        <div class="tx-head"><span class="ts">${fmtTime.format(t.started_ms)} ${tzName(t.started_ms)}</span><span>${dur(t.duration_s)}</span>
          ${confBar(t.confidence)} ${t.enriched ? "" : `<span class="pending">ANALYZING…</span>`} ${chips}</div>
        <div class="tx-text">${highlight(text)}</div>
        ${(t.corrected_text || (t.clean_text && t.clean_text.trim() !== t.raw_text.trim())) ? `<div class="tx-raw"><b>${esc(label(t.model) || "RAW")} ▸</b> ${highlight(t.raw_text)}</div>` : ""}
        ${t.alt_text ? `<div class="tx-raw tx-alt" title="Second opinion from the other model"><b>${esc(label(t.alt_model))} ▸</b> ${highlight(t.alt_text)}</div>` : ""}
        <div class="tx-edit admin"><button class="lnk fix" type="button" title="Type what was actually said - this also scores the models">✎ ${t.corrected_text ? "EDIT CORRECTION" : "CORRECT TRANSCRIPT"}</button></div>
        <div class="tx-pbar"><div></div></div>
        ${flights}${noContact}
      </div>`;
    $(".tx-play", el).addEventListener("click", () => {
      if (player.tx && player.tx.id === t.id && !audio.paused) { audio.pause(); return; }
      if (player.tx && player.tx.id === t.id) { audio.play(); return; }
      const sib = [...el.parentElement.querySelectorAll(".tx")].map((x) => x._tx);
      playList(sib, sib.findIndex((x) => x.id === t.id), null, true);
    });
    $(".fix", el).addEventListener("click", () => openCorrection(el, t));
    $(".tx-pbar", el).addEventListener("click", (e) => {
      if (!player.tx || player.tx.id !== t.id || !audio.duration) return;
      const r = e.currentTarget.getBoundingClientRect();
      audio.currentTime = ((e.clientX - r.left) / r.width) * audio.duration;
    });
  }

  // ---- transcript correction: what was actually said (ground truth for scoring the models)
  function openCorrection(el, t) {
    const box = $(".tx-edit", el);
    box.innerHTML = `<textarea class="fix-text" rows="2" spellcheck="false" aria-label="Corrected transcript">${esc(t.corrected_text || t.clean_text || t.raw_text)}</textarea>
      <div class="fix-row"><span class="dim tiny">Listen (▶) and type what was said. Tip: write tail numbers as spoken, e.g. "Cessna three four five charlie papa".</span>
        <span><button class="btn sm" type="button" data-a="cancel">CANCEL</button>
        ${t.corrected_text ? `<button class="btn sm" type="button" data-a="clear">REMOVE</button>` : ""}
        <button class="btn sm primary" type="button" data-a="save">SAVE</button></span></div>`;
    const ta = $("textarea", box);
    ta.focus(); ta.select();
    const save = async (text) => {
      try {
        const r = await adminApi(`/api/transmissions/${t.id}/correct`, { method: "POST", body: JSON.stringify({ text }) });
        renderTx(el, r.transmission);
        event("ok", text ? `CORRECTED TX ${t.id}` : `CORRECTION REMOVED TX ${t.id}`);
        renderAsrScores(r.scores);
      } catch (e) { box.insertAdjacentHTML("beforeend", `<div class="msg bad">${esc(e.message)}</div>`); }
    };
    box.addEventListener("click", (e) => {
      const a = e.target.dataset.a;
      if (a === "cancel") renderTx(el, t);
      else if (a === "clear") save("");
      else if (a === "save") save(ta.value);
    });
    ta.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) save(ta.value);
      if (e.key === "Escape") { e.stopPropagation(); renderTx(el, t); }
    });
  }

  function upsertFromEvent(msg) {
    const c = msg.conversation, t = msg.transmission;
    if (mode === "search") return;
    if (mode === "date" && ymd(c.started_ms) !== $("#date").value) return;
    let st = convs.get(c.id);
    if (!st) {
      const el = convEl(c);
      el.classList.add("fresh");
      $("#feed").prepend(el);
      $("#empty").hidden = true;
      st = convs.get(c.id);
    } else {
      st.data = c;
      fillConvHead(st.el, c);
      if (st.el !== $("#feed").firstElementChild && msg.stage === "new") $("#feed").prepend(st.el);
    }
    if (st.loaded) {
      st.txs = st.txs || [];
      const i = st.txs.findIndex((x) => x.id === t.id);
      if (i >= 0) st.txs[i] = t; else st.txs.push(t);
      const body = $(".conv-txs", st.el);
      const ex = body.querySelector(`[data-tx="${t.id}"]`);
      if (ex) renderTx(ex, t); else body.appendChild(txEl(t));
    }
    $("#feedCount").textContent = `${$("#feed").children.length} CONVERSATIONS`;
  }

  async function runSearch(q) {
    searchQ = q;
    const res = await api(`/api/search?q=${encodeURIComponent(q)}`);
    const feed = $("#feed");
    feed.innerHTML = "";
    convs.clear();
    $("#feedTitle").textContent = `SEARCH // "${q.toUpperCase()}"`;
    $("#feedCount").textContent = `${res.length} MATCHES`;
    $("#more").hidden = true;
    $("#empty").hidden = true;
    if (!res.length) { feed.innerHTML = `<div class="empty"><p>NO MATCHES</p></div>`; return; }
    res.forEach((t) => {
      const art = document.createElement("article");
      art.className = "conv open" + (t.flights.length ? " matched" : "");
      art.dataset.conv = t.conversation_id;
      art.innerHTML = `<div class="conv-body" style="display:block;border:0"></div>`;
      $(".conv-body", art).appendChild(txEl(t));
      const d = document.createElement("div");
      d.className = "tx-raw";
      d.style.padding = "0 0 8px 54px";
      d.textContent = fmtDate.format(t.started_ms).toUpperCase();
      $(".conv-body", art).appendChild(d);
      feed.appendChild(art);
    });
  }

  // ------------------------------------------------------------------ audio player
  const audio = new Audio();
  audio.preload = "auto";
  const player = { list: [], idx: 0, tx: null, convEl: null };
  let cleanAudio = true;                 // static removal while listening; remembered per browser
  try { cleanAudio = localStorage.getItem("as_clean") !== "0"; } catch {}
  const audioUrl = (t) => (cleanAudio ? `/audio/${t.id}.clean.wav` : `/audio/${t.id}.ogg`);
  function syncClean() { $("#pClean").setAttribute("aria-pressed", String(cleanAudio)); }
  syncClean();
  $("#pClean").addEventListener("click", () => {
    cleanAudio = !cleanAudio;
    try { localStorage.setItem("as_clean", cleanAudio ? "1" : "0"); } catch {}
    syncClean();
    if (!player.tx) return;
    const at = audio.currentTime, wasPlaying = !audio.paused;   // swap source, keep position
    audio.src = audioUrl(player.tx);
    audio.addEventListener("loadedmetadata", () => { audio.currentTime = at; if (wasPlaying) audio.play().catch(() => {}); }, { once: true });
  });

  function playList(list, idx, convElement, single = false) {
    if (!list.length) return;
    player.list = single ? list : list;
    player.idx = idx;
    player.convEl = convElement;
    player.single = single;
    startTrack();
  }
  function startTrack() {
    const t = player.list[player.idx];
    if (!t) return stopPlayer();
    player.tx = t;
    audio.src = audioUrl(t);
    audio.play().catch(() => {});
    $("#player").hidden = false;
    $("#pTitle").textContent = `${fmtTime.format(t.started_ms)} ${tzName(t.started_ms)} · ${(t.callsigns || []).join(" ") || "TX"} · ${t.clean_text || t.raw_text}`;
    syncButtons();
  }
  function stopPlayer() { audio.pause(); player.tx = null; syncButtons(); $("#player").hidden = true; }
  function syncButtons() {
    document.querySelectorAll(".tx-play, .conv-play").forEach((b) => b.classList.remove("playing"));
    const playing = !audio.paused && player.tx;
    $("#pPlay").classList.toggle("playing", !!playing);
    if (!player.tx) return;
    document.querySelectorAll(`[data-tx="${player.tx.id}"] .tx-play`).forEach((b) => b.classList.toggle("playing", !!playing));
    if (player.convEl && !player.single) $(".conv-play", player.convEl)?.classList.toggle("playing", !!playing);
  }
  audio.addEventListener("play", syncButtons);
  audio.addEventListener("pause", syncButtons);
  audio.addEventListener("ended", () => {
    if (player.idx + 1 < player.list.length && !player.single) { player.idx++; startTrack(); }
    else { syncButtons(); $("#pFill").style.width = "100%"; }
  });
  audio.addEventListener("timeupdate", () => {
    if (!player.tx || !audio.duration || !isFinite(audio.duration)) return;
    const p = (audio.currentTime / audio.duration) * 100;
    $("#pFill").style.width = p + "%";
    document.querySelectorAll(`[data-tx="${player.tx.id}"] .tx-pbar div`).forEach((d) => (d.style.width = p + "%"));
    $("#pTime").textContent = `${Math.floor(audio.currentTime / 60)}:${String(Math.floor(audio.currentTime % 60)).padStart(2, "0")}`;
  });
  $("#pPlay").addEventListener("click", () => (audio.paused ? audio.play() : audio.pause()));
  $("#pClose").addEventListener("click", stopPlayer);
  $("#pBar").addEventListener("click", (e) => {
    if (!audio.duration) return;
    const r = e.currentTarget.getBoundingClientRect();
    audio.currentTime = ((e.clientX - r.left) / r.width) * audio.duration;
  });

  // ------------------------------------------------------------------ meter + scope
  const scope = $("#scope"), sctx = scope.getContext("2d");
  const hist = [];
  const pct = (dbv) => Math.max(0, Math.min(100, ((dbv + 90) / 90) * 100));
  let txProcessing = 0;
  function onLevel(m) {
    syncOffset(m.epoch_ms);
    lastLevel = m;
    $("#meterFill").style.width = pct(m.level_db) + "%";
    $("#meterThr").style.left = pct(m.threshold_db) + "%";
    $("#meterFloor").style.left = pct(m.floor_db) + "%";
    $("#lvlText").textContent = `${m.level_db.toFixed(1)} dBFS · floor ${m.floor_db.toFixed(0)} · thr ${m.threshold_db.toFixed(0)}`;
    const lamp = $("#rxLamp");
    lamp.classList.toggle("on", m.open);
    $("#clipBadge").hidden = !(m.clip_pct > 0.5);
    lamp.classList.toggle("proc", !m.open && txProcessing > 0);
    hist.push([m.level_db, m.threshold_db, m.open]);
    if (hist.length > 300) hist.shift();
    drawScope();
  }
  function drawScope() {
    const w = (scope.width = scope.clientWidth * devicePixelRatio), h = (scope.height = scope.clientHeight * devicePixelRatio);
    sctx.clearRect(0, 0, w, h);
    const y = (d) => h - (pct(d) / 100) * h;
    const step = w / 300;
    // open regions
    sctx.fillStyle = "rgba(255,59,78,.18)";
    hist.forEach((p, i) => { if (p[2]) sctx.fillRect(i * step, 0, step + 1, h); });
    // threshold
    sctx.strokeStyle = "rgba(255,59,78,.6)"; sctx.setLineDash([4, 4]); sctx.beginPath();
    hist.forEach((p, i) => (i ? sctx.lineTo(i * step, y(p[1])) : sctx.moveTo(0, y(p[1])))); sctx.stroke(); sctx.setLineDash([]);
    // level
    sctx.strokeStyle = "#00c853"; sctx.lineWidth = 1.5 * devicePixelRatio; sctx.shadowColor = "#00c853"; sctx.shadowBlur = 6;
    sctx.beginPath(); hist.forEach((p, i) => (i ? sctx.lineTo(i * step, y(p[0])) : sctx.moveTo(0, y(p[0])))); sctx.stroke();
    sctx.shadowBlur = 0;
  }

  // ------------------------------------------------------------------ status panel
  function setStatus(s) {
    syncOffset(s.clock.epoch_ms);
    lastStatus = s;
    readOnly = !!s.read_only;
    document.body.classList.toggle("ro", readOnly);
    if (!readOnly && !$("#drawer").hidden) renderStorage();
    if (s.relocation) renderReloc(s.relocation);
    applyProduct(s.product);
    if (s.station) {
      if (s.station.timezone && s.station.timezone !== TZ) setTZ(s.station.timezone);
      $("#stName").textContent = s.station.name; $("#stFreq").textContent = s.station.frequency;
      $("#stDesc").textContent = s.station.description; document.title = `${PRODUCT.name} · ${s.station.name} ${s.station.frequency}`;
      $("#demoBadge").hidden = !s.demo;
    }
    const b = $("#syncBadge");
    if (s.clock.synced) {
      b.className = "badge " + (s.clock.source.startsWith("NTP") ? "ok" : "warn");
      b.textContent = s.clock.source.startsWith("NTP") ? `NTP SYNC ±${s.clock.dispersion_ms ?? "?"}ms` : "HTTP TIME SYNC";
      b.title = `${s.clock.source}\nHost clock is off by ${s.clock.system_offset_s}s (ignored)\nLast sync ${s.clock.last_sync_age_s}s ago`;
    } else { b.className = "badge bad"; b.textContent = "CLOCK UNSYNCED"; }
    const a = s.audio, tr = s.transcriber, en = s.enrich;
    const cls = (ok, warn) => (ok ? "ok" : warn ? "warn" : "bad");
    const rows = [
      ["INPUT", a.error ? `<span class="bad">${esc(a.error)}</span>` : `<span class="ok">${esc(a.device || "…")}</span>`],
      ["HOST API", `${esc(a.hostapi || "-")} @ ${a.samplerate ? Math.round(a.samplerate) : "-"} Hz`],
      ["WHISPER", tr.error ? `<span class="bad">${esc(tr.error)}</span>` : `<span class="${cls(tr.ready, !tr.ready)}">${esc(tr.model || "loading…")}</span>`],
      ["COMPUTE", `<span class="${cls(tr.device && tr.device.startsWith("cuda"), true)}">${esc(tr.device || "…")}</span>`],
      ["LAST DECODE", tr.last_elapsed_s != null ? `${tr.last_elapsed_s}s` : "-"],
      ["LLM", en.enabled ? `<span class="${cls(en.available, en.available == null)}">${esc(en.model)}${en.available === false ? " ✕" : ""}</span>` : "off"],
      [L.tracker_source, s.flights.offline ? `<span class="bad" title="${esc(s.flights.error || "")}">offline</span>`
        : `<span class="${s.flights.stale ? "warn" : "ok"}" title="${esc(s.flights.error || "")}">${esc(s.flights.source || "-")} · ${ageText(s.flights.age_s)}${s.flights.stale ? " (stale)" : ""}</span>`
          + (s.flights.sources || []).filter((x) => !x.ok).map((x) => `<br><span class="warn">${esc(x.name)}: ${esc(x.error || "")} · retry ${x.retry_in_s}s</span>`).join("")],
      ["GROUPING", `${s.gap_s}s idle gap`],
    ];
    const so = s.storage;
    if (so) rows.push(["STORAGE", `<span class="${!so.ok ? "bad" : so.fallback ? "warn" : "ok"}" title="${esc(so.path)}">${esc(so.path)}${so.fallback ? " (FALLBACK)" : ""}</span>`]);
    if (tr.warning) rows.push(["NOTE", `<span class="warn">${esc(tr.warning)}</span>`]);
    if (so && (so.warning || so.last_error)) rows.push(["STORAGE ⚠", `<span class="bad">${esc(so.last_error || so.warning)}</span>`]);
    $("#sys").innerHTML = rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("");
    const up = s.uptime_s;
    $("#upt").textContent = `UP ${Math.floor(up / 3600)}h ${Math.floor((up % 3600) / 60)}m`;
    const st = s.stats;
    $("#stats").innerHTML = [
      [st.transmissions, "TRANSMISSIONS"], [st.conversations, "CONVERSATIONS"], [st.flights_matched, L.stat_matches],
      [st.static_rejects, "STATIC REJECTS"], [dur(st.audio_seconds), "VOICE LOGGED"], [bytes(st.audio_bytes), "AUDIO STORE"],
    ].map(([v, l]) => `<div class="stat"><b>${v}</b><span>${l}</span></div>`).join("");
    pipelineText(tr.queue, tr.busy);
  }
  function pipelineText(q, busy) {
    txProcessing = q + (busy ? 1 : 0);
    $("#pipeline").innerHTML = txProcessing ? `<span class="busy">◉ TRANSCRIBING ${txProcessing}</span>` : "◌ PIPELINE IDLE";
  }

  function event(cls, text, ms) {
    const ul = $("#events");
    const li = document.createElement("li");
    li.className = cls;
    li.innerHTML = `<time>${fmtTime.format(ms || now())}</time><span>${esc(text)}</span>`;
    ul.prepend(li);
    while (ul.children.length > 60) ul.lastChild.remove();
  }

  // ------------------------------------------------------------------ websocket
  function connect() {
    const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
    ws.onmessage = (ev) => {
      const m = JSON.parse(ev.data);
      switch (m.type) {
        case "level": onLevel(m); break;
        case "status": setStatus(m); break;
        case "segment": pipelineText(m.queue, false); event("", `SQUELCH BREAK · ${m.duration_s}s → transcribing`, m.start_ms); break;
        case "reject": event("rej", `DISCARDED ${m.duration_s}s · ${m.reason}`, m.at_ms); pipelineText(0, false); break;
        case "tx":
          upsertFromEvent(m);
          if (m.stage === "new") event("ok", `VOICE · ${m.transmission.raw_text.slice(0, 70)}`, m.transmission.started_ms);
          if (m.stage === "flight") (m.transmission.flights || []).forEach((f) => { matchedHex.set(f.hex, now()); event("fl", `MATCH ${f.heard_callsign} → ${f.registration || f.callsign} (${f.aircraft_type || "?"})`); });
          if (m.stage === "enriched" && m.transmission.callsigns.length) event("", `CALLSIGN ${m.transmission.callsigns.join(", ")}`);
          break;
        case "radar": onRadar(m); break;
        case "deleted": removeConv(m.conversation_id); break;
        case "storage": renderReloc(m); break;
        case "storage_error": event("rej", `STORAGE ERROR · ${m.error}`); break;
      }
    };
    ws.onopen = () => event("ok", "UPLINK ESTABLISHED");
    ws.onclose = () => { event("rej", "UPLINK LOST · retrying"); setTimeout(connect, 2000); };
  }

  // ------------------------------------------------------------------ radar
  // Centered on the chosen center place (Settings > RADAR); other places drawn at their true offsets. Data is pushed by the server over the
  // WebSocket ("radar" messages every poll), so background-tab timer throttling can't freeze it.
  const radar = $("#radar"), rctx = radar.getContext("2d");
  let radarData = { aircraft: [], radius_nm: 25, home: null, field: null, age_s: null, stale: true, offline: true };
  let radarRecvAt = 0;
  const ageText = (s) => (s == null ? "--" : s < 60 ? `${Math.round(s)}s` : `${Math.floor(s / 60)}m`);
  function onRadar(r) {
    radarData = r;
    radarRecvAt = performance.now();
    renderRadarInfo();
    const now_ = now();
    $("#radarList").innerHTML = `<div class="rhead"><span>${esc(L.col_ident)}</span><span>${esc(L.col_type)}</span><span>${esc(L.col_alt)}</span><span>NM FROM ${esc(centerLabel())}</span></div>` +
      radarData.aircraft.slice(0, 60).map((a) => {
        const hit = matchedHex.has(a.hex) && now_ - matchedHex.get(a.hex) < 900000;
        return `<div class="${hit ? "hit" : ""}${a.hex === selHex ? " sel" : ""}" data-hex="${esc(a.hex)}" title="Click for details"><span>${esc(identOf(a))}</span><span>${esc(a.t || "")}</span><span>${a.alt === "ground" ? "GND" : a.alt != null ? a.alt + " ft" : ""}</span><span>${a.dist ?? ""}</span></div>`;
      }).join("");
    if (selHex) updateCardLive();
  }
  const centerLabel = () => ((radarData.places || []).find((p) => p.center) || {}).label || "HOME";
  const fieldLabel = () => ((radarData.places || []).find((p) => p.field) || {}).label || "FIELD";
  // Airline flights show their flight number (UAL765) like ADS-B Exchange; private aircraft their registration.
  const identOf = (a) => { const f = (a.flight || "").trim(); return (/^[A-Z]{3}\d{1,4}[A-Z]{0,2}$/.test(f) && !/^N\d/.test(f)) ? f : (a.r || f || a.hex); };
  function renderRadarInfo() {
    const r = radarData, el = $("#radarInfo");
    // age grows locally between pushes
    const age = r.age_s == null ? null : r.age_s + (radarRecvAt ? (performance.now() - radarRecvAt) / 1000 : 0);
    const stale = r.offline || age == null || age > 45;
    el.className = r.offline || age == null || age > 300 ? "bad" : stale ? "warn" : "dim";
    el.textContent = r.offline || age == null || age > 300 ? L.tracker_offline
      : `${r.aircraft.length} ${L.contacts} · ${r.radius_nm} NM · ${r.source || "--"} · ${stale ? "STALE " : ""}${ageText(age)}`;
    el.title = r.error || "";
    radarStale = stale;
  }
  let radarStale = true;
  setInterval(renderRadarInfo, 1000);
  async function loadRadar() {
    try { onRadar(await api("/api/nearby")); } catch (e) { $("#radarInfo").textContent = L.tracker_offline; }
    const m = location.hash.match(/^#ac=([0-9a-f]{6})$/i);      // deep link: #ac=<icao hex> opens that aircraft
    if (m) selectAircraft(m[1].toLowerCase());
  }

  // ---- click an aircraft (radar or list) for its details card
  let selHex = null, selInfo = null, radarHits = [];
  radar.addEventListener("click", (e) => {
    const r = radar.getBoundingClientRect(), dpr = devicePixelRatio;
    const x = (e.clientX - r.left) * dpr, y = (e.clientY - r.top) * dpr;
    let best = null, bd = 16 * dpr;
    radarHits.forEach((h) => { const d = Math.hypot(h.x - x, h.y - y); if (d < bd) { bd = d; best = h; } });
    if (best) selectAircraft(best.hex); else closeCard();
  });
  radar.addEventListener("mousemove", (e) => {
    const r = radar.getBoundingClientRect(), dpr = devicePixelRatio;
    const x = (e.clientX - r.left) * dpr, y = (e.clientY - r.top) * dpr;
    radar.style.cursor = radarHits.some((h) => Math.hypot(h.x - x, h.y - y) < 16 * dpr) ? "pointer" : "default";
  });
  $("#radarList").addEventListener("click", (e) => { const row = e.target.closest("[data-hex]"); if (row) selectAircraft(row.dataset.hex); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && selHex && $("#modal").hidden && $("#drawer").hidden) closeCard(); });

  async function selectAircraft(hex) {
    selHex = hex; selInfo = null;
    document.querySelectorAll("#radarList [data-hex]").forEach((r) => r.classList.toggle("sel", r.dataset.hex === hex));
    const a = radarData.aircraft.find((x) => x.hex === hex);
    renderCard(a ? { hex, registration: a.r, flight: a.flight, icao_type: a.t, loading: true } : { hex, loading: true });
    try {
      const d = await api(`/api/aircraft/${encodeURIComponent(hex)}`);
      if (selHex !== hex) return;            // user picked another one meanwhile
      selInfo = d; renderCard(d);
    } catch (err) {
      if (selHex === hex) renderCard({ ...(a ? { hex, registration: a.r, flight: a.flight, icao_type: a.t } : { hex }), error: "Details unavailable right now." });
    }
  }
  function closeCard() {
    selHex = null; selInfo = null; $("#acCard").hidden = true;
    document.querySelectorAll("#radarList .sel").forEach((r) => r.classList.remove("sel"));
  }
  const apt = (p) => (p ? `<b>${esc(p.iata_code || p.icao_code || "")}</b> ${esc(p.name || "")}${p.municipality ? ` <span class="dim">(${esc(p.municipality)})</span>` : ""}` : "");
  function liveRows(L) {
    if (!L) return `<div class="ac-out">◌ No longer in range (last details shown)</div>`;
    const alt = L.alt === "ground" ? "ON GROUND" : L.alt != null ? `${Number(L.alt).toLocaleString()} ft` : "--";
    return `<dl class="ac-dl">
      <dt>ALT</dt><dd>${alt}</dd><dt>SPEED</dt><dd>${L.gs != null ? Math.round(L.gs) + " kt" : "--"}</dd>
      <dt>TRACK</dt><dd>${L.track != null ? Math.round(L.track) + "°" : "--"}</dd><dt>SQUAWK</dt><dd>${esc(L.squawk || "--")}</dd>
      <dt>FROM ${esc(centerLabel())}</dt><dd>${L.dist_home ?? "--"} NM</dd><dt>FROM ${esc(fieldLabel())}</dt><dd>${L.dist_field ?? "--"} NM</dd></dl>`;
  }
  function renderCard(d) {
    const card = $("#acCard");
    const ident = identOf({ flight: d.flight, r: d.registration, hex: d.hex });
    const typeLine = [d.manufacturer, d.type].filter(Boolean).join(" ") || "";
    const links = Object.entries(d.links || {}).map(([k, v]) => `<a href="${esc(v)}" target="_blank" rel="noopener">${esc(k)} ↗</a>`).join("");
    card.innerHTML = `
      <button class="xbtn ac-x" aria-label="Close details">✕</button>
      <div class="ac-top">
        ${d.photo ? `<a class="ac-photo" href="${esc(d.photo_full || d.photo)}" target="_blank" rel="noopener" title="Photo: airport-data.com">
          <img src="${esc(d.photo)}" alt="Photo of ${esc(d.registration || ident)}" referrerpolicy="no-referrer" loading="lazy"></a>` : ""}
        <div class="ac-id">
          <div class="ac-ident">${esc(ident)}</div>
          <div class="ac-sub">${esc([d.airline, d.registration && d.registration !== ident ? d.registration : null].filter(Boolean).join(" · "))}</div>
          <div class="ac-type">${esc(typeLine)}${d.icao_type ? ` <span class="chip">${esc(d.icao_type)}</span>` : ""}</div>
        </div>
      </div>
      ${d.origin || d.destination ? `<div class="ac-route">${apt(d.origin)} <span class="arrow">→</span> ${apt(d.destination)}
        <div class="dim small">Scheduled route for this flight number</div></div>` : ""}
      <div class="ac-live">${d.loading ? `<div class="dim">Loading details…</div>` : liveRows(d.live)}</div>
      ${d.owner ? `<div class="ac-owner"><span class="dim">REGISTERED OWNER</span> ${esc(d.owner)}</div>` : ""}
      ${d.error ? `<div class="msg bad">${esc(d.error)}</div>` : ""}
      ${links ? `<div class="links ac-links">${links}</div>` : ""}
      <div class="dim tiny">Passenger manifests aren't public. Details: adsbdb.com · positions: ${esc(radarData.source || "ADS-B")}</div>`;
    card.hidden = false;
    $(".ac-x", card).addEventListener("click", closeCard);
  }
  function updateCardLive() {
    // Keep altitude/speed/distance current as new radar data arrives, without refetching details.
    if (!selInfo) return;
    const a = radarData.aircraft.find((x) => x.hex === selHex);
    const live = a ? { alt: a.alt, gs: a.gs, track: a.track, squawk: selInfo.live && selInfo.live.squawk, dist_home: a.dist, dist_field: a.dist_field } : null;
    const box = $("#acCard .ac-live");
    if (box) box.innerHTML = liveRows(live);
  }

  function drawRadar(ts) {
    const W = (radar.width = radar.clientWidth * devicePixelRatio), H = (radar.height = W);
    const cx = W / 2, cy = H / 2, R = W / 2 - 16 * devicePixelRatio, dpr = devicePixelRatio;
    const rad = radarData.radius_nm || 25, home = radarData.home;
    rctx.clearRect(0, 0, W, H);
    // range rings (every 5 NM at the 25 NM radius)
    const ringStep = rad <= 10 ? 2 : rad <= 30 ? 5 : 10;            // 25 NM radius -> rings every 5 NM
    const nRings = Math.max(1, Math.round(rad / ringStep));
    rctx.lineWidth = 1 * dpr; rctx.font = `${10 * dpr}px JetBrains Mono, monospace`;
    for (let i = 1; i <= nRings; i++) {
      const rr = (R * i) / nRings;
      rctx.strokeStyle = i === nRings ? "rgba(0,200,83,.45)" : "rgba(0,200,83,.18)";
      rctx.beginPath(); rctx.arc(cx, cy, rr, 0, Math.PI * 2); rctx.stroke();
      rctx.fillStyle = i === nRings ? "rgba(0,200,83,.8)" : "rgba(0,200,83,.45)";
      rctx.fillText(`${Math.round((rad * i) / nRings)}`, cx + 3 * dpr, cy - rr + 11 * dpr);
    }
    rctx.strokeStyle = "rgba(0,200,83,.14)";
    rctx.beginPath(); rctx.moveTo(cx - R, cy); rctx.lineTo(cx + R, cy); rctx.moveTo(cx, cy - R); rctx.lineTo(cx, cy + R); rctx.stroke();
    rctx.fillStyle = "rgba(0,200,83,.55)";
    ["N", "E", "S", "W"].forEach((l, i) => { const a = (i * Math.PI) / 2; rctx.fillText(l, cx + Math.sin(a) * (R + 8 * dpr) - 3 * dpr, cy - Math.cos(a) * (R + 4 * dpr) + 4 * dpr); });
    rctx.fillText("NM", cx + R - 18 * dpr, cy - 4 * dpr);
    // sweep
    const ang = ((ts / 4000) % 1) * Math.PI * 2;
    const g = rctx.createConicGradient ? rctx.createConicGradient(ang - Math.PI / 2 - 0.9, cx, cy) : null;
    if (g && !radarStale) {
      g.addColorStop(0, "rgba(0,200,83,0)"); g.addColorStop(0.14, "rgba(0,200,83,.22)"); g.addColorStop(0.1401, "rgba(0,200,83,0)"); g.addColorStop(1, "rgba(0,200,83,0)");
      rctx.fillStyle = g; rctx.beginPath(); rctx.arc(cx, cy, R, 0, Math.PI * 2); rctx.fill();
    }
    if (!home) { requestAnimationFrame(drawRadar); return; }
    const kx = Math.cos((home.lat * Math.PI) / 180) * 60, ky = 60, sc = R / rad;
    const proj = (lat, lon) => [cx + (lon - home.lon) * kx * sc, cy - (lat - home.lat) * ky * sc];

    // aircraft (under the two fixed markers)
    const nowms = now();
    rctx.globalAlpha = radarStale ? 0.35 : 1;
    radarHits = [];
    radarData.aircraft.forEach((a) => {
      const [x, y] = proj(a.lat, a.lon);
      if (Math.hypot(x - cx, y - cy) > R) return;
      radarHits.push({ x, y, hex: a.hex });
      if (a.hex === selHex) {
        rctx.save(); rctx.strokeStyle = "#ffffff"; rctx.lineWidth = 1.5 * dpr; rctx.shadowColor = "#00c853"; rctx.shadowBlur = 10 * dpr;
        rctx.beginPath(); rctx.arc(x, y, 12 * dpr, 0, Math.PI * 2); rctx.stroke(); rctx.restore();
      }
      const hit = matchedHex.has(a.hex) && nowms - matchedHex.get(a.hex) < 900000;
      const col = hit ? "#ffb000" : a.alt === "ground" ? "#8a8a8a" : "#39ff9f";
      rctx.save(); rctx.translate(x, y); rctx.rotate(((a.track || 0) * Math.PI) / 180);
      rctx.fillStyle = col; rctx.shadowColor = col; rctx.shadowBlur = (hit ? 14 : 6) * dpr;
      rctx.beginPath(); rctx.moveTo(0, -7 * dpr); rctx.lineTo(4.5 * dpr, 5 * dpr); rctx.lineTo(0, 2.5 * dpr); rctx.lineTo(-4.5 * dpr, 5 * dpr); rctx.closePath(); rctx.fill();
      rctx.restore();
      rctx.fillStyle = col; rctx.font = `${9.5 * dpr}px JetBrains Mono, monospace`;
      rctx.fillText(identOf(a), x + 8 * dpr, y - 2 * dpr);
      if (a.alt != null) { rctx.fillStyle = "rgba(242,242,242,.55)"; rctx.fillText(a.alt === "ground" ? "GND" : `${Math.round(a.alt / 100)}`.padStart(3, "0"), x + 8 * dpr, y + 9 * dpr); }
    });
    rctx.globalAlpha = 1;

    // Places (Settings > RADAR): the center sits in the middle; airports amber, home cyan, landmarks violet.
    const places = (radarData.places && radarData.places.length) ? radarData.places : [
      { label: "HOME", lat: home.lat, lon: home.lon, kind: "home", center: true },
      ...(radarData.field ? [{ label: "FIELD", lat: radarData.field.lat, lon: radarData.field.lon, kind: "airport", field: true }] : [])];
    const PCOL = { home: ["#00c853", "rgba(0,30,12,.88)"], airport: ["#ffb000", "rgba(40,26,0,.88)"], landmark: ["#c58bff", "rgba(26,10,40,.88)"] };
    const ordered = [...places.filter((p) => !p.center), ...places.filter((p) => p.center)];   // center drawn last (on top)
    ordered.forEach((p) => {
      const [px, py] = p.center ? [cx, cy] : proj(p.lat, p.lon);
      if (!p.center && Math.hypot(px - cx, py - cy) > R) return;
      const [col, bg] = PCOL[p.kind] || PCOL.landmark;
      rctx.save();
      rctx.strokeStyle = col; rctx.fillStyle = col; rctx.shadowColor = col; rctx.shadowBlur = 12 * dpr;
      if (p.kind === "airport") {          // circle + runway bars
        rctx.lineWidth = 2 * dpr;
        rctx.beginPath(); rctx.arc(px, py, 6 * dpr, 0, Math.PI * 2); rctx.stroke();
        rctx.lineWidth = 2.2 * dpr;
        const a2 = (70 * Math.PI) / 180;
        rctx.beginPath(); rctx.moveTo(px, py - 9 * dpr); rctx.lineTo(px, py + 9 * dpr);
        rctx.moveTo(px - Math.sin(a2) * 9 * dpr, py + Math.cos(a2) * 9 * dpr); rctx.lineTo(px + Math.sin(a2) * 9 * dpr, py - Math.cos(a2) * 9 * dpr);
        rctx.stroke();
      } else if (p.kind === "home") {      // house
        const s = 7 * dpr;
        rctx.beginPath(); rctx.moveTo(px, py - s * 1.25); rctx.lineTo(px + s, py - s * 0.25); rctx.lineTo(px + s * 0.7, py - s * 0.25);
        rctx.lineTo(px + s * 0.7, py + s * 0.8); rctx.lineTo(px - s * 0.7, py + s * 0.8); rctx.lineTo(px - s * 0.7, py - s * 0.25);
        rctx.lineTo(px - s, py - s * 0.25); rctx.closePath(); rctx.fill();
      } else {                             // landmark: diamond
        const s = 6 * dpr;
        rctx.beginPath(); rctx.moveTo(px, py - s); rctx.lineTo(px + s, py); rctx.lineTo(px, py + s); rctx.lineTo(px - s, py); rctx.closePath(); rctx.fill();
      }
      if (p.center && p.kind !== "home") {  // crosshair so the center is obvious whatever its kind
        rctx.lineWidth = 1 * dpr; rctx.beginPath(); rctx.arc(px, py, 12 * dpr, 0, Math.PI * 2); rctx.stroke();
      }
      rctx.restore();
      if (p.center) tag(px - 12 * dpr, py - 10 * dpr, p.label, col, bg, "right");
      else tag(px + 12 * dpr, py + 8 * dpr, p.label, col, bg, "left");
    });

    function tag(x, y, text, col, bg, align) {
      rctx.save();
      rctx.font = `700 ${11 * dpr}px Orbitron, Rajdhani, sans-serif`;
      const w = rctx.measureText(text).width + 10 * dpr, h = 16 * dpr;
      const bx = align === "right" ? x - w : x, by = y - h / 2;
      rctx.fillStyle = bg; rctx.strokeStyle = col; rctx.lineWidth = 1 * dpr;
      rctx.fillRect(bx, by, w, h); rctx.strokeRect(bx, by, w, h);
      rctx.fillStyle = col; rctx.shadowColor = col; rctx.shadowBlur = 6 * dpr;
      rctx.fillText(text, bx + 5 * dpr, by + h - 4.5 * dpr);
      rctx.restore();
    }
    requestAnimationFrame(drawRadar);
  }

  // ------------------------------------------------------------------ settings drawer
  const drawer = $("#drawer");
  function openSettings() {
    drawer.hidden = false;
    renderStorage();
    adminApi("/api/storage").then((s) => { lastStatus && (lastStatus.storage = { ...lastStatus.storage, ...s }); renderStorage(s.library_bytes); }).catch(() => {});
    const active = $(".tab.active", drawer);
    if (active.dataset.tab === "station") loadStation();
    active.focus();
  }
  function closeSettings() { drawer.hidden = true; fsClose(); $("#setBtn").focus(); }
  $("#setBtn").addEventListener("click", openSettings);
  drawer.addEventListener("click", (e) => { if (e.target.closest("[data-close]")) closeSettings(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !drawer.hidden && $("#modal").hidden) closeSettings(); });
  drawer.querySelectorAll(".tab").forEach((t) => t.addEventListener("click", () => {
    drawer.querySelectorAll(".tab").forEach((x) => { x.classList.toggle("active", x === t); x.setAttribute("aria-selected", x === t); });
    drawer.querySelectorAll(".pane").forEach((p) => (p.hidden = p.dataset.pane !== t.dataset.tab));
    if (t.dataset.tab === "audio") loadAudio();
    if (t.dataset.tab === "radar") loadPlaces();
    if (t.dataset.tab === "station") loadStation();
  }));

  // ---- RADAR places editor
  let plDefaults = [];
  async function loadPlaces() {
    try {
      const r = await fetch("/api/places").then((x) => x.json());
      plDefaults = r.defaults || [];
      renderPlaces(r.places || []);
      showMsg($("#plMsg"), "", "");
    } catch (e) { showMsg($("#plMsg"), "bad", `Could not load places: ${esc(e.message)}`); }
  }
  // Shown to 6 decimals (~10 cm) so it fits; the exact saved value is kept unless the field is edited.
  const fmtCoord = (p) => (p.lat == null ? "" : `${+(+p.lat).toFixed(6)}, ${+(+p.lon).toFixed(6)}`);
  function parseCoords(text) {
    const n = (text || "").match(/[-+]?\d+(?:\.\d+)?/g);
    if (!n || n.length !== 2) return null;
    const lat = +n[0], lon = +n[1];
    return lat >= -90 && lat <= 90 && lon >= -180 && lon <= 180 ? { lat, lon } : null;
  }
  function renderPlaces(list) {
    $("#plList").innerHTML = "";
    list.forEach(addPlaceRow);
  }
  function addPlaceRow(p = {}) {
    const row = document.createElement("div");
    row.className = "pl-row";
    row.dataset.id = p.id || "";
    if (p.lat != null) { row.dataset.lat = p.lat; row.dataset.lon = p.lon; row.dataset.shown = fmtCoord(p); }
    row.innerHTML = `
      <input type="text" class="pl-label" maxlength="24" placeholder="e.g. KMDW" aria-label="Label" value="${esc(p.label || "")}">
      <input type="text" class="pl-coord" placeholder="41.8708, -87.6505" aria-label="Latitude, longitude" value="${esc(fmtCoord(p))}">
      <select class="pl-kind" aria-label="Type">
        <option value="home">HOME</option><option value="airport">AIRPORT</option><option value="landmark">LANDMARK</option>
      </select>
      <input type="radio" name="plCenter" class="pl-center" aria-label="Radar center" ${p.center ? "checked" : ""}>
      <input type="radio" name="plField" class="pl-field" aria-label="Radio field" ${p.field ? "checked" : ""}>
      <button type="button" class="pl-del" aria-label="Remove place" title="Remove">✕</button>`;
    $(".pl-kind", row).value = p.kind || "landmark";
    $(".pl-coord", row).addEventListener("input", (e) => e.target.classList.toggle("bad", !!e.target.value && !parseCoords(e.target.value)));
    $(".pl-del", row).addEventListener("click", () => row.remove());
    $("#plList").appendChild(row);
    return row;
  }
  $("#plAdd").addEventListener("click", () => $(".pl-label", addPlaceRow({ kind: "landmark" })).focus());
  $("#plReset").addEventListener("click", () => { renderPlaces(plDefaults); showMsg($("#plMsg"), "warn", "Reset to the defaults. Click <b>SAVE</b> to apply."); });
  $("#plSave").addEventListener("click", async () => {
    const rows = [...document.querySelectorAll("#plList .pl-row")];
    const out = [];
    for (const [i, r] of rows.entries()) {
      const raw = $(".pl-coord", r).value.trim(), label = $(".pl-label", r).value.trim();
      const c = raw === r.dataset.shown ? { lat: +r.dataset.lat, lon: +r.dataset.lon } : parseCoords(raw);
      if (!label) return showMsg($("#plMsg"), "bad", `Place ${i + 1} needs a label.`);
      if (!c) return showMsg($("#plMsg"), "bad", `${esc(label)}: enter coordinates as <b>latitude, longitude</b>, e.g. 41.9769, -87.9081.`);
      out.push({ id: r.dataset.id || undefined, label, ...c, kind: $(".pl-kind", r).value,
                 center: $(".pl-center", r).checked, field: $(".pl-field", r).checked });
    }
    try {
      const res = await adminApi("/api/places", { method: "POST", body: JSON.stringify({ places: out }) });
      renderPlaces(res.places);
      const c = res.places.find((p) => p.center), f = res.places.find((p) => p.field);
      showMsg($("#plMsg"), "ok", `Saved. Radar centered on <b>${esc(c.label)}</b>; radio field <b>${esc(f.label)}</b>. Aircraft around the new center appear within a few seconds.`);
    } catch (e) { showMsg($("#plMsg"), "bad", esc(e.message)); }
  });

  // ---- STATION (airport + frequency label)
  function fillStation(st) {
    $("#stIcao").value = st.name || "";
    $("#stF").value = st.frequency || "";
    $("#stFac").value = st.facility || "";
    $("#stAirport").value = st.airport || "";
    $("#stCity").value = st.city || "";
    $("#stDescIn").value = st.description || "";
    $("#stLatLon").value = st.lat != null ? `${st.lat}, ${st.lon}` : "";
    $("#stTz").value = st.timezone || "";
    $("#stRwy").value = (st.runways || []).join(", ");
    $("#stVocab").value = (st.vocabulary || []).join(", ");
  }
  let stDefaults = null;
  async function loadStation() {
    try {
      const r = await api("/api/station");
      stDefaults = r.defaults; fillStation(r.station);
      $("#stFreqs").hidden = true; showMsg($("#stMsg"), "", "");
    } catch (e) { showMsg($("#stMsg"), "bad", `Could not load the station: ${esc(e.message)}`); }
  }
  $("#stLookupForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const icao = $("#stIcao").value.trim();
    if (!icao) return;
    showMsg($("#stMsg"), "warn", `Looking up ${esc(icao.toUpperCase())}…`);
    try {
      const a = await fetch(`/api/station/lookup?icao=${encodeURIComponent(icao)}`).then(async (x) => {
        const j = await x.json().catch(() => ({}));
        if (!x.ok) throw new Error(j.detail || x.status);
        return j;
      });
      $("#stIcao").value = a.name; $("#stAirport").value = a.airport; $("#stCity").value = a.city;
      $("#stLatLon").value = `${a.lat}, ${a.lon}`; $("#stRwy").value = a.runways.join(", ");
      const box = $("#stFreqs");
      box.innerHTML = `<div class="fs-label">PUBLISHED FREQUENCIES</div>` + (a.frequencies.length
        ? a.frequencies.map((f) => `<button type="button" class="chip-btn" data-mhz="${esc(f.mhz)}" data-type="${esc(f.type)}">${esc(f.type)} ${esc(f.mhz)}</button>`).join("")
        : `<span class="dim">None listed. Type the frequency below.</span>`);
      box.hidden = false;
      showMsg($("#stMsg"), "ok", `Found <b>${esc(a.airport)}</b>. Pick a frequency, check the fields and click <b>SAVE</b>.`);
    } catch (err) { showMsg($("#stMsg"), "bad", esc(err.message)); }
  });
  $("#stFreqs").addEventListener("click", (e) => {
    const b = e.target.closest("[data-mhz]"); if (!b) return;
    $("#stF").value = b.dataset.mhz; $("#stFac").value = b.dataset.type;
    const short = ($("#stAirport").value || $("#stIcao").value).replace(/ International$/, "");
    $("#stDescIn").value = `${short} ${b.dataset.type}`;
    $("#stFreqs").querySelectorAll(".chip-btn").forEach((x) => x.classList.toggle("on", x === b));
  });
  $("#stReset").addEventListener("click", async () => {
    try {
      const r = await adminApi("/api/station", { method: "POST", body: JSON.stringify({ reset: true }) });
      fillStation(r.station); showMsg($("#stMsg"), "ok", "Station reset to the values in config.toml.");
    } catch (e) { showMsg($("#stMsg"), "bad", esc(e.message)); }
  });
  $("#stSave").addEventListener("click", async () => {
    const c = parseCoords($("#stLatLon").value);
    if (!c) return showMsg($("#stMsg"), "bad", "Enter the airport position as <b>latitude, longitude</b>.");
    const st = { name: $("#stIcao").value, frequency: $("#stF").value, facility: $("#stFac").value,
      airport: $("#stAirport").value, city: $("#stCity").value, description: $("#stDescIn").value,
      lat: c.lat, lon: c.lon, timezone: $("#stTz").value, runways: $("#stRwy").value, vocabulary: $("#stVocab").value };
    try {
      const r = await adminApi("/api/station", { method: "POST", body: JSON.stringify({ station: st }) });
      fillStation(r.station);
      showMsg($("#stMsg"), "ok", `Saved. Logging <b>${esc(r.station.name)} ${esc(r.station.frequency)} MHz</b>. The radar FIELD place moved to the airport.`);
    } catch (e) { showMsg($("#stMsg"), "bad", esc(e.message)); }
  });

  function showMsg(el, cls, html) { el.className = `msg ${cls}`; el.innerHTML = html; el.hidden = !html; }
  const driveLabel = (d) => (d && d.anchor ? `${d.anchor}${d.label ? ` “${d.label}”` : ""}${d.type ? ` · ${d.type.toUpperCase()}` : ""}` : "--");

  function renderStorage(libraryBytes) {
    if (!lastStatus || !lastStatus.storage) return;
    const s = lastStatus.storage, d = s.drive || {}, st = lastStatus.stats || {};
    const chip = !s.ok ? `<span class="chip red">UNREACHABLE</span>` : s.fallback ? `<span class="chip amber">FALLBACK</span>` : `<span class="chip green">ONLINE</span>`;
    const lowFree = d.free != null && d.free < 2e9;
    $("#stoCurrent").innerHTML = `
      <div class="sto-head"><span class="k">ACTIVE DATA FOLDER</span>${chip}</div>
      <div class="sto-path">${esc(s.path)}</div>
      <dl class="sto-dl">
        <dt>DRIVE</dt><dd>${esc(driveLabel(d))}</dd>
        <dt>FREE SPACE</dt><dd class="${lowFree ? "bad" : ""}">${d.free != null ? `${bytes(d.free)} of ${bytes(d.total)}` : "--"}</dd>
        <dt>LIBRARY</dt><dd>${st.conversations ?? "?"} conversations · ${st.transmissions ?? "?"} TX · ${bytes(libraryBytes ?? ((s.db_bytes || 0) + (st.audio_bytes || 0)))}</dd>
        <dt>CONTENTS</dt><dd class="dim">airscriber.db · audio\\ · exports\\</dd>
        <dt>LOGS</dt><dd class="dim">${esc(s.logs)}</dd>
      </dl>
      ${s.fallback ? `<div class="msg warn">${esc(s.warning)}<br>Recordings made meanwhile stay in the local folder.
         <div class="row"><button class="btn sm" id="stoReconnect">RECONNECT TO ${esc(s.configured)}</button></div></div>`
        : (!s.ok || s.last_error) ? `<div class="msg bad">${esc(s.last_error || s.warning)}</div>` : ""}`;
    const rc = $("#stoReconnect");
    if (rc) rc.addEventListener("click", () => applyStorage(s.configured, "switch", true));
  }

  let relocSeen = null;
  function renderReloc(r) {
    if (!r || !r.state || r.state === "idle") return;
    if (lastStatus) lastStatus.relocation = r;
    const box = $("#stoProgress"), running = r.state === "running";
    box.hidden = !running;
    $("#stoChange").disabled = running;
    $("#fsApply").disabled = running || !fsCur || fsCur.is_current || !fsCur.writable;
    if (running) {
      const frac = r.bytes_total ? r.bytes_done / r.bytes_total : r.files_total ? r.files_done / r.files_total : 0;
      $("#spPhase").textContent = `${r.mode.toUpperCase()} · ${String(r.phase || "").toUpperCase()}`;
      $("#spPct").textContent = r.files_total ? `${Math.round(frac * 100)}%` : "";
      $("#spFill").style.width = `${Math.round(frac * 100)}%`;
      $("#spDetail").textContent = r.files_total ? `${r.files_done} / ${r.files_total} files · ${bytes(r.bytes_done)} / ${bytes(r.bytes_total)} → ${r.to}` : `→ ${r.to}`;
      relocSeen = "running";
      return;
    }
    const key = `${r.state}:${r.to}:${r.finished_ms || r.error}`;
    if (relocSeen === key) return;
    const first = relocSeen === null;          // page load: show the last result only if the drawer is open
    relocSeen = key;
    if (first && drawer.hidden) return;
    if (r.state === "done") {
      showMsg($("#stoMsg"), "ok", `✔ ${r.mode.toUpperCase()} COMPLETE. The library is now at <b>${esc(r.to)}</b>.` +
        (r.mode === "copy" ? `<br>The original copy remains at ${esc(r.from)}.` : r.mode === "move" ? `<br>Originals removed from ${esc(r.from)}.` : ""));
      event("ok", `STORAGE → ${r.to}`);
      if (!first) { loadFeed(true); api("/api/status").then(setStatus).catch(() => {}); }
    } else if (r.state === "error") {
      showMsg($("#stoMsg"), "bad", `✕ ${r.mode.toUpperCase()} FAILED: ${esc(r.error)}<br>Nothing was changed. The library is still at ${esc(r.from)}.`);
      event("rej", `STORAGE MOVE FAILED · ${r.error}`);
    }
  }

  // ---- folder browser
  let fsCur = null;
  function fsClose() { $("#fsBox").hidden = true; $("#stoChange").hidden = false; $("#fsNewForm").hidden = true; }
  $("#stoChange").addEventListener("click", () => {
    $("#fsBox").hidden = false; $("#stoChange").hidden = true; showMsg($("#stoMsg"), "", "");
    fsLoad(lastStatus && lastStatus.storage ? lastStatus.storage.path : null);
  });
  $("#fsCancel").addEventListener("click", fsClose);
  $("#fsUp").addEventListener("click", () => fsCur && fsCur.parent && fsLoad(fsCur.parent));
  $("#fsForm").addEventListener("submit", (e) => { e.preventDefault(); fsLoad($("#fsPath").value.trim()); });
  async function fsLoad(path) {
    try {
      fsCur = await adminApi(`/api/fs${path ? `?path=${encodeURIComponent(path)}` : ""}`);
      renderFs();
    } catch (err) {
      $("#fsInfo").innerHTML = `<span class="bad">${esc(err.message)}</span>`;
    }
  }
  function renderFs() {
    const r = fsCur;
    $("#fsPath").value = r.path;
    $("#fsUp").disabled = !r.parent;
    $("#fsDrives").innerHTML = r.drives.map((d) => {
      const on = r.path.toUpperCase().startsWith(d.path.toUpperCase());
      return `<button type="button" class="drive ${on ? "on" : ""}" data-path="${esc(d.path)}" title="${esc(driveLabel(d))}">
        <b>${esc(d.path.replace(/\\$/, ""))}</b><span>${esc(d.label || (d.type || "").toUpperCase())}</span>
        <i>${bytes(d.free)} free${d.type === "removable" ? " · USB" : ""}</i></button>`;
    }).join("");
    $("#fsDrives").querySelectorAll(".drive").forEach((b) => b.addEventListener("click", () => fsLoad(b.dataset.path)));
    const sep = r.path.endsWith("\\") || r.path.endsWith("/") ? "" : (r.path.includes("\\") ? "\\" : "/");
    $("#fsList").innerHTML = r.dirs.length
      ? r.dirs.map((n) => `<li><button type="button" data-path="${esc(r.path + sep + n)}">▸ ${esc(n)}</button></li>`).join("")
      : `<li class="dim">(no subfolders)</li>`;
    $("#fsList").querySelectorAll("button").forEach((b) => b.addEventListener("click", () => fsLoad(b.dataset.path)));
    const isRoot = !r.parent;
    const notes = [
      `${esc(driveLabel(r.drive))} · ${r.drive.free != null ? bytes(r.drive.free) + " free" : ""}`,
      r.is_current ? `<span class="ok">THIS IS THE ACTIVE DATA FOLDER</span>` : "",
      r.has_library && !r.is_current ? `<span class="amber">CONTAINS AN AIRSCRIBER LIBRARY</span>` : "",
      !r.writable ? `<span class="bad">NOT WRITABLE</span>` : "",
      r.drive.type === "network" ? `<span class="bad">NETWORK DRIVE: NOT SUPPORTED</span>` : "",
      isRoot && !r.is_current ? `<span class="dim">Tip: create a folder (e.g. AirScriber) rather than using the drive root.</span>` : "",
    ].filter(Boolean);
    $("#fsInfo").innerHTML = notes.join("<br>");
    // Modes: a folder that already has a library can only be switched to.
    ["move", "copy"].forEach((m) => {
      const lab = $(`#fsModes [data-mode="${m}"]`);
      lab.classList.toggle("off", r.has_library);
      $("input", lab).disabled = r.has_library;
    });
    if (r.has_library) $(`#fsModes input[value="switch"]`).checked = true;
    else if ($(`#fsModes input[value="switch"]`).checked && !$("#fsModes").dataset.touched) $(`#fsModes input[value="move"]`).checked = true;
    $("#switchDesc").textContent = r.has_library
      ? "Use the existing library in that folder. The current library stays where it is."
      : "Start a new, empty library in that folder. The current library stays where it is.";
    const running = lastStatus && lastStatus.relocation && lastStatus.relocation.state === "running";
    $("#fsApply").disabled = running || r.is_current || !r.writable || r.drive.type === "network";
  }
  $("#fsModes").addEventListener("change", () => ($("#fsModes").dataset.touched = "1"));
  $("#fsNewBtn").addEventListener("click", () => { $("#fsNewForm").hidden = false; $("#fsNewName").focus(); });
  $("#fsNewForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const name = $("#fsNewName").value.trim();
    if (!name || !fsCur) return;
    try {
      const r = await adminApi("/api/fs/mkdir", { method: "POST", body: JSON.stringify({ path: fsCur.path, name }) });
      $("#fsNewName").value = ""; $("#fsNewForm").hidden = true;
      fsLoad(r.path);
    } catch (err) { $("#fsInfo").innerHTML = `<span class="bad">${esc(err.message)}</span>`; }
  });
  $("#fsApply").addEventListener("click", () => {
    if (!fsCur) return;
    applyStorage(fsCur.path, $("#fsModes input:checked").value, false, fsCur.has_library);
  });

  async function applyStorage(target, mode, reconnect, hasLib) {
    const cur = lastStatus.storage.path;
    const html = reconnect
      ? `<p>Switch back to <b>${esc(target)}</b>.</p><p>Recordings made while it was disconnected stay in the local folder <b>${esc(cur)}</b>.</p>`
      : {
        move: `<p>Move the library from <b>${esc(cur)}</b> to <b>${esc(target)}</b>.</p>
               <p>Everything is copied and verified first. The originals are deleted <i>only</i> after the copy checks out.
               Recording continues during the copy; saving pauses for a moment at the end.</p>`,
        copy: `<p>Copy the library from <b>${esc(cur)}</b> to <b>${esc(target)}</b> and use the new folder from now on.</p>
               <p>The original stays in place as a backup (it won't receive new recordings).</p>`,
        switch: hasLib
          ? `<p>Switch to the existing library in <b>${esc(target)}</b>.</p><p>The current library stays in <b>${esc(cur)}</b> and won't be shown until you switch back.</p>`
          : `<p>Start a new, <b>empty</b> library in <b>${esc(target)}</b>.</p><p>The current library stays in <b>${esc(cur)}</b> and won't be shown until you switch back.</p>`,
      }[mode];
    const okLabel = reconnect ? "RECONNECT" : { move: "MOVE LIBRARY", copy: "COPY LIBRARY", switch: "SWITCH" }[mode];
    if (!(await ask({ title: "CHANGE STORAGE LOCATION?", html, ok: okLabel, danger: mode === "move" }))) return;
    try {
      const r = await adminApi("/api/storage", { method: "POST", body: JSON.stringify({ path: target, mode }) });
      fsClose();
      showMsg($("#stoMsg"), "", "");
      renderReloc(r);
    } catch (err) {
      showMsg($("#stoMsg"), "bad", `✕ ${esc(err.message)}`);
    }
  }

  // ---- audio devices (input = server capture; output = this window's playback via setSinkId)
  let outLabel = null;                       // saved playback device label (settings.json)
  function renderAsrScores(sc) {
    if (!sc) return;
    const L = (m) => (m || "-").replace(/^whisper-/, "").replace(/-ct2$/, "");
    const rows = Object.entries(sc.models || {}).sort((a, b) => a[1].wer - b[1].wer)
      .map(([m, v]) => `<dt>${esc(L(m))}${m === sc.primary ? ' <span class="chip green">PRIMARY</span>' : ""}</dt>
        <dd>${Math.round(v.wer * 100)}% word error · ${v.clips} clip${v.clips === 1 ? "" : "s"}</dd>`).join("");
    $("#asrBox").innerHTML = `<dl class="sto-dl"><dt>PRIMARY</dt><dd>${esc(L(sc.primary))}</dd><dt>ALTERNATIVE</dt><dd>${esc(L(sc.alt) || "none")}</dd>
      ${rows || `<dt>SCORES</dt><dd class="dim">No corrections yet: correct a few transmissions to compare the models.</dd>`}
      <dt>CORRECTED</dt><dd>${sc.paired} transmission${sc.paired === 1 ? "" : "s"} with both transcripts</dd></dl>`;
    $("#asrAuto").checked = sc.auto !== false;
  }
  $("#asrAuto").addEventListener("change", async (e) => {
    try { renderAsrScores(await adminApi("/api/asr/settings", { method: "POST", body: JSON.stringify({ auto: e.target.checked }) })); } catch (_) { /* ignore */ }
  });
  async function loadAudio() {
    api("/api/asr/scores").then(renderAsrScores).catch(() => {});
    try {
      const r = await adminApi("/api/audio/devices");
      outLabel = r.output_label;
      $("#audIn").innerHTML = r.inputs.map((d) =>
        `<option value="${esc(d.name)}" ${d.active ? "selected" : ""}>${esc(d.name)}${d.active ? "  (in use)" : ""}</option>`).join("")
        || `<option value="">(no input devices found)</option>`;
      if (!r.active) showMsg($("#audInMsg"), "bad", `Selected input “${esc(r.selected)}” is not available.`);
    } catch (e) { showMsg($("#audInMsg"), "bad", esc(e.message)); }
    await loadOutputs();
  }
  $("#audInApply").addEventListener("click", async () => {
    const name = $("#audIn").value;
    if (!name) return;
    try {
      await adminApi("/api/audio/input", { method: "POST", body: JSON.stringify({ name }) });
      showMsg($("#audInMsg"), "ok", `✔ Recording from <b>${esc(name)}</b>. Measuring the noise floor…`);
      event("ok", `INPUT → ${name}`);
      setTimeout(loadAudio, 2500);
    } catch (e) { showMsg($("#audInMsg"), "bad", `✕ ${esc(e.message)}`); }
  });
  let lastLevel = null;
  setInterval(() => {
    if (drawer.hidden || $('.pane[data-pane="audio"]').hidden || !lastLevel) return;
    $("#audFill").style.width = pct(lastLevel.level_db) + "%";
    $("#audThr").style.left = pct(lastLevel.threshold_db) + "%";
    $("#audLvl").textContent = `${lastLevel.level_db.toFixed(1)} dB · floor ${lastLevel.floor_db.toFixed(0)} · opens ${lastLevel.threshold_db.toFixed(0)}`
      + ` · input peak ${lastLevel.raw_peak_db != null ? lastLevel.raw_peak_db.toFixed(0) : "--"} dB${lastLevel.clip_pct > 0.5 ? ` · CLIPPING ${lastLevel.clip_pct.toFixed(1)}%` : ""}`;
  }, 100);

  async function outputDevices() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.enumerateDevices) return [];
    return (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === "audiooutput");
  }
  async function applySink(label) {
    if (!audio.setSinkId) return false;
    const outs = await outputDevices();
    const dev = label ? outs.find((d) => d.label === label) : null;
    try { await audio.setSinkId(dev ? dev.deviceId : ""); return !!dev; } catch (_) { return false; }
  }
  async function loadOutputs() {
    const sel = $("#audOut");
    if (!audio.setSinkId) {
      sel.innerHTML = `<option>(this browser can't choose outputs)</option>`; sel.disabled = true;
      showMsg($("#audOutMsg"), "warn", "Use the AirScriber app window (Chrome) to choose speakers, or change the Windows default playback device.");
      return;
    }
    const outs = await outputDevices();
    const named = outs.some((d) => d.label);
    $("#audPerm").hidden = named;
    if (!named) {
      sel.innerHTML = `<option value="">System default</option>`;
      showMsg($("#audOutMsg"), "warn", "Chrome hides device names until you allow microphone access once. Click <b>ALLOW DEVICE NAMES</b> and accept the prompt (nothing is recorded by the browser).");
      return;
    }
    const cur = outLabel || "";
    sel.innerHTML = `<option value="">System default</option>` + outs.filter((d) => d.deviceId !== "default" && d.deviceId !== "communications")
      .map((d) => `<option value="${esc(d.label)}" ${d.label === cur ? "selected" : ""}>${esc(d.label)}</option>`).join("");
    const def = outs.find((d) => d.deviceId === "default");
    const using = cur || (def ? def.label : "");
    showMsg($("#audOutMsg"), /USB Audio Device/i.test(using) ? "warn" : "", /USB Audio Device/i.test(using)
      ? `Playback is going to <b>${esc(using)}</b>. That device is the radio sound card. Pick your speakers above.` : "");
  }
  $("#audPerm").addEventListener("click", async () => {
    try {
      const s = await navigator.mediaDevices.getUserMedia({ audio: true });
      s.getTracks().forEach((t) => t.stop());
    } catch (e) { showMsg($("#audOutMsg"), "bad", `Permission was not granted (${esc(e.message)}).`); return; }
    loadOutputs();
  });
  $("#audOut").addEventListener("change", async (e) => {
    const label = e.target.value || null;
    const ok = await applySink(label);
    outLabel = label;
    try { await adminApi("/api/settings/ui", { method: "POST", body: JSON.stringify({ audio_output_label: label }) }); } catch (_) { /* non-fatal */ }
    showMsg($("#audOutMsg"), label && !ok ? "bad" : "ok", label && !ok ? "Could not switch to that device." : `✔ Clips will play on <b>${esc(label || "the system default")}</b>.`);
  });
  $("#audTest").addEventListener("click", () => {
    // 0.6 s 880 Hz tone with fades, generated as a WAV so it plays through the same <audio> element.
    const sr = 16000, n = sr * 0.6, buf = new ArrayBuffer(44 + n * 2), v = new DataView(buf);
    const w = (o, s) => [...s].forEach((c, i) => v.setUint8(o + i, c.charCodeAt(0)));
    w(0, "RIFF"); v.setUint32(4, 36 + n * 2, true); w(8, "WAVEfmt "); v.setUint32(16, 16, true); v.setUint16(20, 1, true);
    v.setUint16(22, 1, true); v.setUint32(24, sr, true); v.setUint32(28, sr * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
    w(36, "data"); v.setUint32(40, n * 2, true);
    for (let i = 0; i < n; i++) { const env = Math.min(1, i / 800, (n - i) / 800); v.setInt16(44 + i * 2, Math.sin((2 * Math.PI * 880 * i) / sr) * 0.4 * env * 32767, true); }
    stopPlayer();
    audio.src = URL.createObjectURL(new Blob([buf], { type: "audio/wav" }));
    audio.play().catch((e) => showMsg($("#audOutMsg"), "bad", `Playback failed: ${esc(e.message)}`));
  });
  // Route playback to the saved device as soon as the page loads (needs the one-time permission for names).
  setTimeout(async () => {
    try { const r = await adminApi("/api/audio/devices"); outLabel = r.output_label; if (outLabel) await applySink(outLabel); } catch (_) { /* read-only or remote */ }
  }, 500);

  // ---- CSV export
  $("#expForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = $("button", e.target);
    btn.disabled = true;
    try {
      const r = await adminApi("/api/export", { method: "POST", body: JSON.stringify({ from: $("#expFrom").value, to: $("#expTo").value }) });
      const url = `/api/exports/${encodeURIComponent(r.file)}`;
      showMsg($("#expMsg"), "ok", `✔ Exported <b>${r.rows}</b> transmission${r.rows === 1 ? "" : "s"} (${bytes(r.bytes)}).<br>
        Saved to <span class="mono">${esc(r.path)}</span><br><a href="${url}" download>DOWNLOAD AGAIN ↓</a>`);
      const a = document.createElement("a");
      a.href = url; a.download = r.file; document.body.appendChild(a); a.click(); a.remove();
    } catch (err) {
      showMsg($("#expMsg"), "bad", `✕ ${esc(err.message)}`);
    } finally { btn.disabled = false; }
  });

  // ------------------------------------------------------------------ controls
  let qTimer;
  $("#q").addEventListener("input", (e) => {
    clearTimeout(qTimer);
    const q = e.target.value.trim();
    qTimer = setTimeout(() => {
      if (q.length >= 2) { mode = "search"; $("#liveBtn").classList.remove("active"); runSearch(q); }
      else if (!q && mode === "search") goLive();
    }, 300);
  });
  $("#date").addEventListener("change", (e) => {
    if (!e.target.value) return goLive();
    mode = "date"; $("#q").value = ""; $("#liveBtn").classList.remove("active");
    $("#feedTitle").textContent = `ARCHIVE // ${e.target.value}`;
    loadFeed(true);
  });
  function goLive() {
    mode = "live"; searchQ = ""; $("#q").value = ""; $("#date").value = "";
    $("#liveBtn").classList.add("active"); $("#feedTitle").textContent = "LIVE TRANSMISSION LOG";
    loadFeed(true);
  }
  $("#liveBtn").addEventListener("click", goLive);
  $("#more").addEventListener("click", () => loadFeed(false));

  // ------------------------------------------------------------------ boot
  api("/api/status").then(setStatus).catch(() => {}).finally(async () => {
    await loadFeed(true);
    tickClock();
    // Deep link: #c123 opens conversation 123
    const m = location.hash.match(/^#c(\d+)$/);
    if (m && convs.has(+m[1])) { await openConv(+m[1], true); convs.get(+m[1]).el.scrollIntoView({ block: "center" }); }
    // Deep link: #settings=radar opens Settings on that tab
    const st = location.hash.match(/^#settings(?:=(\w+))?$/);
    if (st) { openSettings(); if (st[1]) drawer.querySelector(`.tab[data-tab="${st[1]}"]`)?.click(); }
  });
  connect();
  loadRadar();
  requestAnimationFrame(drawRadar);
})();
