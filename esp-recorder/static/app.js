/* Nani's Recording Studio - talks only to the local server (127.0.0.1). */
(() => {
  const $ = (id) => document.getElementById(id);
  const api = async (path, body) => {
    const r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || r.statusText);
    return j;
  };
  const toast = (msg) => { const t = $("toast"); t.textContent = msg; t.classList.add("show"); clearTimeout(toast.h); toast.h = setTimeout(() => t.classList.remove("show"), 3200); };
  const mmss = (s) => `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const media = (kind, file) => `/media/${kind}/${encodeURIComponent(file)}`;

  let st = null, busy = false, liveOn = false, gainTimer = null, recStartLocal = 0;

  /* ---------------- live status ---------------- */
  async function poll() {
    try { st = await api("/api/status"); render(); }
    catch { $("recHint").textContent = "The studio server is not running - start recorder_server.py"; $("recBtn").disabled = true; }
    setTimeout(poll, 400);
  }

  function render() {
    const cam = st.camera, mic = st.mic, rec = st.recording;
    $("outDir").textContent = st.outDir;

    // camera
    $("camLed").className = "led " + (cam.connected ? "ok" : (cam.port ? "bad" : ""));
    $("camPort").textContent = cam.port || "auto";
    $("camLine").textContent = cam.connected ? `${cam.size || "?"} · ${cam.fps || 0} fps · ${cam.droppedFrames || 0} bad frames` : (cam.error || "Looking for the camera…");
    if (cam.connected && !liveOn) { $("live").src = "/api/live.mjpg?" + Date.now(); liveOn = true; }
    if (!cam.connected && liveOn) { $("live").removeAttribute("src"); liveOn = false; }
    $("noFeed").style.display = cam.connected ? "none" : "grid";
    $("camErr").textContent = cam.connected ? "" : (cam.error || "");
    $("live").style.transform = `rotate(${cam.rotation || 0}deg)`;
    $("flashBtn").textContent = cam.flash ? "💡 Turn light off" : "💡 Turn light on";
    $("camTools").classList.toggle("off", !cam.connected || cam.source !== "usb");

    // mic
    $("micLed").className = "led " + (mic.streaming ? "ok" : (mic.port ? "bad" : ""));
    $("micPort").textContent = mic.port || (mic.simulated ? "test tone" : "auto");
    const pct = (db) => Math.max(0, Math.min(100, (db + 60) / 60 * 100));
    $("micMeter").style.width = (mic.streaming ? pct(mic.levelDbfs) : 0) + "%";
    $("micPeak").style.left = (mic.streaming ? pct(mic.peakDbfs) : 0) + "%";
    $("micLine").textContent = mic.streaming
      ? `Level ${Math.round(mic.levelDbfs)} dBFS · peak ${Math.round(mic.peakDbfs)}${mic.clipping ? " · TOO LOUD - lower the gain" : ""} · lost ${mic.lostPackets}`
      : (mic.error || "Looking for the mic…");

    // record button
    const btn = $("recBtn"), hint = $("recHint");
    $("preview").classList.toggle("rec", !!rec);
    btn.classList.toggle("on", !!rec);
    if (rec) {
      if (!recStartLocal) recStartLocal = performance.now() - rec.elapsed * 1000;
      const sec = (performance.now() - recStartLocal) / 1000;
      $("recLabel").textContent = "Stop recording";
      $("recTime").textContent = mmss(sec);
      $("recName").textContent = `Recording ${rec.id}`;
      hint.className = "rec-hint";
      hint.textContent = `Recording ${rec.id} · ${[rec.camera && "camera", rec.mic && "mic"].filter(Boolean).join(" + ")}`;
      btn.disabled = busy;
    } else {
      recStartLocal = 0;
      $("recLabel").textContent = `Start recording ${st.next}`;
      const both = cam.connected && mic.streaming, none = !cam.connected && !mic.streaming;
      btn.disabled = busy || none;
      hint.className = "rec-hint" + (both ? "" : " warn");
      hint.textContent = both ? "Camera and mic are ready - both will be recorded and merged."
        : none ? "Connect the camera and the mic to record."
        : cam.connected ? "Mic not connected - this take would be camera only." : "Camera not connected - this take would be mic only.";
    }
  }

  /* ---------------- record / stop ---------------- */
  $("recBtn").addEventListener("click", async () => {
    if (!st || busy) return;
    busy = true; $("recBtn").disabled = true;
    try {
      if (st.recording) {
        const r = await api("/api/record/stop", {});
        toast(`Recording ${r.recording.id} saved - merging now…`);
        loadList();
      } else {
        const cam = st.camera.connected, mic = st.mic.streaming;
        if (!(cam && mic) && !confirm(cam ? "The mic is not connected. Record the camera only?" : "The camera is not connected. Record the mic only?")) return;
        const r = await api("/api/record/start", { mic: true, camera: true });
        toast(`Recording ${r.recording.id} started`);
        loadList();
      }
    } catch (e) { toast(e.message); }
    finally { busy = false; }
  });
  document.addEventListener("keydown", (e) => {   // space bar = record / stop (when not typing)
    if (e.code === "Space" && !/INPUT|SELECT|TEXTAREA/.test(e.target.tagName) && $("player").hidden) { e.preventDefault(); $("recBtn").click(); }
  });

  /* ---------------- camera + mic controls ---------------- */
  $("flashBtn").addEventListener("click", () => api("/api/camera/control", { flash: true }).catch((e) => toast(e.message)));
  $("rotBtn").addEventListener("click", () => api("/api/camera/control", { rotation: ((st?.camera.rotation || 0) + 90) % 360 }).catch((e) => toast(e.message)));
  $("sizeSel").addEventListener("change", (e) => api("/api/camera/control", { size: +e.target.value }).then(() => toast("Camera size changed")).catch((er) => toast(er.message)));
  $("qualSel").addEventListener("change", (e) => api("/api/camera/control", { quality: +e.target.value }).catch((er) => toast(er.message)));
  $("gain").addEventListener("input", (e) => {
    $("gainVal").textContent = e.target.value;
    clearTimeout(gainTimer);
    gainTimer = setTimeout(() => api("/api/mic/gain", { level: +e.target.value }).catch((er) => toast(er.message)), 200);
  });
  document.querySelectorAll("[data-reconnect]").forEach((b) => b.addEventListener("click", async () => {
    const which = b.dataset.reconnect;
    const port = $(which === "mic" ? "micPortSel" : "camPortSel").value;
    try { await api("/api/reconnect", { [which]: port }); toast(`Reconnecting the ${which === "mic" ? "mic" : "camera"} (${port || "auto"})…`); }
    catch (e) { toast(e.message); }
  }));
  async function loadPorts() {
    try {
      const { ports } = await api("/api/ports");
      const opts = `<option value="">Auto-detect</option>` + ports.map((p) => `<option value="${esc(p.port)}">${esc(p.port)}</option>`).join("");
      $("micPortSel").innerHTML = opts; $("camPortSel").innerHTML = opts;
    } catch { /* server not up yet */ }
  }

  /* ---------------- recordings list ---------------- */
  let lastJson = "", editing = null;
  async function loadList() {
    try {
      const { items } = await api("/api/recordings");
      const json = JSON.stringify(items);
      if (json !== lastJson && editing === null) { lastJson = json; drawList(items); }
      const pending = items.some((i) => i.status === "merging" || i.status === "recording");
      clearTimeout(loadList.h); loadList.h = setTimeout(loadList, pending ? 1000 : 4000);
    } catch { clearTimeout(loadList.h); loadList.h = setTimeout(loadList, 3000); }
  }

  function drawList(items) {
    $("count").textContent = items.length ? `${items.length} take${items.length > 1 ? "s" : ""}` : "";
    if (!items.length) { $("items").innerHTML = `<p class="empty">No takes yet - press <b>Start recording</b>.</p>`; return; }
    $("items").innerHTML = items.map((it) => {
      const f = it.files || {};
      const vid = f.merged ? media("merged", f.merged) : f.camera ? media("camera", f.camera) : null;
      let thumb;
      if (it.status === "recording") thumb = `<div class="busy"><div class="spin"></div>Recording…</div>`;
      else if (it.status === "merging") thumb = `<div class="busy"><div class="spin"></div>Merging mic + camera…</div>`;
      else if (vid) thumb = `<video src="${vid}#t=0.4" preload="metadata" muted></video><span class="play">▶</span>`;
      else if (f.mic) thumb = `<div class="busy" style="font-size:2rem">🎙️</div><span class="play">▶</span>`;
      else thumb = `<div class="busy">⚠️ Not saved</div>`;
      const date = new Date(it.createdAt).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
      const chip = (k, label) => `<span class="${f[k] ? "" : "miss"}">${f[k] ? "✓" : "–"} ${label}</span>`;
      return `<div class="item" data-id="${it.id}">
        <div class="thumb" data-play="${it.id}">${thumb}<span class="num">#${it.id}</span></div>
        <div class="meta">
          <div class="name-row"><b title="${esc(it.name)}">${esc(it.name)}</b><button class="icon-btn" data-rename="${it.id}" title="Rename">✎ Rename</button></div>
          <div class="sub">${date} · ${mmss(it.durationSec || 0)}${it.fps ? ` · ${it.fps} fps` : ""}</div>
          <div class="chips">${chip("merged", "Merged")}${chip("camera", "Camera")}${chip("mic", "Mic")}</div>
          ${it.error ? `<div class="err">${esc(it.error)}</div>` : ""}
        </div></div>`;
    }).join("");
    window.__items = items;
  }

  $("items").addEventListener("click", (e) => {
    const play = e.target.closest("[data-play]");
    if (play) return openPlayer(+play.dataset.play);
    const ren = e.target.closest("[data-rename]");
    if (ren) return startRename(+ren.dataset.rename);
  });

  function startRename(id) {
    const it = (window.__items || []).find((x) => x.id === id);
    if (!it) return;
    if (it.status === "recording" || it.status === "merging") return toast("Wait until this take has finished saving");
    editing = id;
    const row = document.querySelector(`.item[data-id="${id}"] .name-row`);
    row.innerHTML = `<input value="${esc(it.name)}" maxlength="80"><button class="icon-btn">Save</button>`;
    const input = row.querySelector("input");
    input.focus(); input.select();
    let done = false;
    const finish = async (save) => {
      if (done) return; done = true;
      const name = input.value.trim();
      if (save && name && name !== it.name) {
        try { await api(`/api/recordings/${id}/rename`, { name }); toast(`Renamed to "${name}" - files renamed too`); }
        catch (er) { toast(er.message); }
      }
      editing = null; lastJson = ""; loadList();
    };
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") finish(true); if (e.key === "Escape") finish(false); });
    row.querySelector("button").addEventListener("mousedown", (e) => { e.preventDefault(); finish(true); });
    input.addEventListener("blur", () => finish(true));
  }

  /* ---------------- player ---------------- */
  function openPlayer(id) {
    const it = (window.__items || []).find((x) => x.id === id);
    if (!it || it.status !== "ready") return toast(it && it.status === "merging" ? "Still merging - one moment" : "Nothing to play for this take");
    const f = it.files;
    const tabs = [["merged", "Merged"], ["camera", "Camera only"], ["mic", "Mic only"]];
    $("plTitle").textContent = `#${it.id} · ${it.name}`;
    $("plTabs").innerHTML = tabs.map(([k, l]) => `<button data-k="${k}" ${f[k] ? "" : "disabled"}>${l}</button>`).join("");
    const show = (k) => {
      $("plTabs").querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.k === k));
      const src = media(k, f[k]);
      $("plBody").innerHTML = k === "mic" ? `<audio src="${src}" controls autoplay></audio>` : `<video src="${src}" controls autoplay playsinline></video>`;
      $("plFile").textContent = `${st ? st.outDir : ""}\\${k}\\${f[k]}`;
    };
    $("plTabs").onclick = (e) => { const b = e.target.closest("button"); if (b && !b.disabled) show(b.dataset.k); };
    show(f.merged ? "merged" : f.camera ? "camera" : "mic");
    $("player").hidden = false;
  }
  const closePlayer = () => { $("player").hidden = true; $("plBody").innerHTML = ""; };
  $("plClose").addEventListener("click", closePlayer);
  $("player").addEventListener("click", (e) => { if (e.target.id === "player") closePlayer(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("player").hidden) closePlayer(); });

  loadPorts(); poll(); loadList();
})();
