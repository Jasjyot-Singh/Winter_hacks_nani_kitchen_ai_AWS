/* Nani's Kitchen AI - showcase interactions. Plain JS, no libraries, works offline. */
(() => {
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  /* ---------------- page-wide snowfall (canvas) ---------------- */
  const canvas = document.getElementById("snow");
  const ctx = canvas.getContext("2d");
  let W = 0, H = 0, DPR = 1, flakes = [], wind = 0, windTarget = 0;

  function resize() {
    DPR = Math.min(window.devicePixelRatio || 1, 2);
    W = window.innerWidth; H = window.innerHeight;
    canvas.width = W * DPR; canvas.height = H * DPR;
    ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
    const target = reduceMotion ? 25 : Math.round(Math.min(150, W / 9));
    while (flakes.length < target) flakes.push(makeFlake(true));
    flakes.length = target;
  }
  function makeFlake(anywhere) {
    const glyph = Math.random() < 0.18;
    return {
      x: Math.random() * W,
      y: anywhere ? Math.random() * H : -20,
      r: glyph ? 8 + Math.random() * 8 : 1 + Math.random() * 2.6,
      vy: 0.35 + Math.random() * 0.9,
      sway: Math.random() * Math.PI * 2,
      swaySpeed: 0.004 + Math.random() * 0.01,
      rot: Math.random() * Math.PI, vr: (Math.random() - 0.5) * 0.01,
      glyph,
      alpha: 0.45 + Math.random() * 0.5,
    };
  }
  function tick() {
    ctx.clearRect(0, 0, W, H);
    wind += (windTarget - wind) * 0.02;
    for (const f of flakes) {
      f.sway += f.swaySpeed;
      f.x += Math.sin(f.sway) * 0.4 + wind * (f.r / 4);
      f.y += f.vy * (f.glyph ? 0.7 : 1);
      f.rot += f.vr;
      if (f.y > H + 20) Object.assign(f, makeFlake(false));
      if (f.x > W + 20) f.x = -20; else if (f.x < -20) f.x = W + 20;
      ctx.globalAlpha = f.alpha;
      if (f.glyph) {
        ctx.save(); ctx.translate(f.x, f.y); ctx.rotate(f.rot);
        ctx.font = `${f.r * 2}px Georgia, serif`;
        ctx.fillStyle = "#AFC6F0"; ctx.textAlign = "center"; ctx.textBaseline = "middle";
        ctx.fillText("❄", 0, 0); ctx.restore();
      } else {
        ctx.beginPath(); ctx.arc(f.x, f.y, f.r, 0, Math.PI * 2);
        ctx.fillStyle = "#C7D8F5"; ctx.fill();
      }
    }
    ctx.globalAlpha = 1;
    if (!reduceMotion) requestAnimationFrame(tick);
  }
  window.addEventListener("resize", resize);
  window.addEventListener("mousemove", (e) => { windTarget = ((e.clientX / W) - 0.5) * 1.6; });
  resize(); tick();

  /* ---------------- snow inside every animated card ---------------- */
  document.querySelectorAll(".flurry").forEach((box) => {
    const n = parseInt(box.dataset.flakes || "10", 10);
    for (let i = 0; i < n; i++) {
      const el = document.createElement("i");
      const isGlyph = Math.random() < 0.35;
      if (isGlyph) { el.className = "flake"; el.textContent = "❄"; el.style.fontSize = (9 + Math.random() * 9) + "px"; }
      else { const s = 3 + Math.random() * 4; el.style.width = el.style.height = s + "px"; }
      el.style.left = (Math.random() * 100) + "%";
      el.style.animationDuration = (5 + Math.random() * 7) + "s";
      el.style.animationDelay = (-Math.random() * 10) + "s";
      el.style.setProperty("--drift", ((Math.random() - 0.5) * 80) + "px");
      el.style.opacity = (0.5 + Math.random() * 0.5).toFixed(2);
      box.appendChild(el);
    }
  });

  /* ---------------- reveal on scroll ---------------- */
  const revealObs = new IntersectionObserver((entries) => {
    entries.forEach((e) => { if (e.isIntersecting) { e.target.classList.add("visible"); revealObs.unobserve(e.target); } });
  }, { threshold: 0.15, rootMargin: "0px 0px -40px 0px" });
  document.querySelectorAll(".reveal:not(.visible)").forEach((el) => revealObs.observe(el));

  /* ---------------- top bar: shadow on scroll, active section, mobile menu ---------------- */
  const topbar = document.getElementById("topbar");
  window.addEventListener("scroll", () => topbar.classList.toggle("scrolled", window.scrollY > 30), { passive: true });
  const links = [...document.querySelectorAll(".nav a")];
  const sections = links.map((a) => document.querySelector(a.getAttribute("href")));
  const navObs = new IntersectionObserver((entries) => {
    entries.forEach((e) => {
      if (e.isIntersecting) links.forEach((a) => a.classList.toggle("active", a.getAttribute("href") === "#" + e.target.id));
    });
  }, { rootMargin: "-45% 0px -50% 0px" });
  sections.forEach((s) => s && navObs.observe(s));
  const nav = document.getElementById("nav");
  document.getElementById("menuToggle").addEventListener("click", () => nav.classList.toggle("open"));
  links.forEach((a) => a.addEventListener("click", () => nav.classList.remove("open")));

  /* ---------------- hero scene: gentle 3D tilt with the mouse ---------------- */
  const scene = document.getElementById("scene");
  if (!reduceMotion && scene) {
    scene.addEventListener("mousemove", (e) => {
      const r = scene.getBoundingClientRect();
      const x = (e.clientX - r.left) / r.width - 0.5, y = (e.clientY - r.top) / r.height - 0.5;
      scene.style.transform = `perspective(1000px) rotateY(${x * 6}deg) rotateX(${-y * 6}deg)`;
    });
    scene.addEventListener("mouseleave", () => { scene.style.transform = ""; });
  }

  /* helper: run a looping demo only while it is on screen */
  function whenVisible(el, start) {
    let running = false;
    new IntersectionObserver(([e]) => {
      if (e.isIntersecting && !running) { running = true; start(() => running = false); }
    }, { threshold: 0.3 }).observe(el);
  }
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  /* ---------------- automatic editing: raw clips -> AI editor -> reel ---------------- */
  const editor = document.getElementById("editor");
  if (editor) {
    const $ = (id) => document.getElementById(id);
    const track = $("track"), wave = $("wavebars"), playhead = $("playhead"), status = $("edStatus");
    const stepPills = [...$("edSteps").children], raws = [...$("rawRow").querySelectorAll(".raw")], tags = [...$("edTags").children];
    const monitor = $("monitor"), mFrame = $("mFrame"), mUse = $("mUse"), mTag = $("mTag"), mWhy = $("mWhy");
    const BG = { "art-wait": "bg-pot", "art-carrot": "bg-carrot", "art-pot": "bg-pot", "art-ghee": "bg-ghee", "art-bowl": "bg-hook" };
    function showFrame(art, kind, tag, why) {
      mUse.setAttribute("href", "#" + art);
      mFrame.setAttribute("class", "mframe " + (BG[art] || "") + " " + kind);
      mTag.className = "mtag " + kind; mTag.textContent = tag; mWhy.textContent = why;
    }
    const bar = $("edBar"), durNow = $("durNow");
    const screen = $("rscreen"), flash = $("rflash"), cap = $("rCap"), rStep = $("rStep");
    const likeBox = $("rLike"), likesEl = $("rLikes"), commentsEl = $("rComments"), prog = $("rProg");
    const render = $("rRender"), ring = $("rRing"), pct = $("rPct"), rmsg = $("rMsg");
    const sceneEl = (key) => screen.querySelector(`.rs[data-s="${key}"]`);

    // raw footage timeline: what the AI keeps (orange) and what it cuts
    const SEGS = [
      { w: 8, why: "Waiting for the milk to boil" },
      { w: 6, keep: "Hook", art: "art-bowl", why: "The big reveal - a perfect opener" },
      { w: 10, why: "Long silence" },
      { w: 7, keep: "Step 1", art: "art-carrot", why: "Grating carrots while she explains" },
      { w: 9, why: "Shaky camera" },
      { w: 6, keep: "Step 2", art: "art-pot", why: "Simmering in milk, clear voice" },
      { w: 12, why: "Phone call in the middle" },
      { w: 5, keep: "LOL", art: "art-ghee", why: "Nani laughs - a fun moment" },
      { w: 8, why: "Nothing happening" },
      { w: 6, keep: "Step 3", art: "art-ghee", why: "Ghee roast, glossy close-up" },
      { w: 9, why: "Blurry frames" },
      { w: 6, keep: "Final dish", art: "art-bowl", why: "Final dish close-up" },
      { w: 8, why: "Cleaning up" },
    ];
    const segEls = SEGS.map((s) => {
      const d = document.createElement("div");
      d.className = "seg";
      if (s.keep) { const l = document.createElement("span"); l.className = "lbl"; l.textContent = s.keep; d.appendChild(l); }
      track.appendChild(d);
      return d;
    });
    const total = SEGS.reduce((a, s) => a + s.w, 0);
    let acc = 0;
    const centers = SEGS.map((s) => { const c = (acc + s.w / 2) / total; acc += s.w; return c; });
    const BARS = 64;
    const bars = [];
    for (let i = 0; i < BARS; i++) {
      const b = document.createElement("i");
      b.style.height = (22 + Math.abs(Math.sin(i * 1.7) * 60) + (i % 5) * 4) + "%";
      wave.appendChild(b); bars.push(b);
    }

    // the finished reel, shot by shot
    const SHOTS = [
      { el: "hook", scene: "hook", cap: "Nani's SECRET winter halwa" },
      { el: "carrot", scene: "carrot", step: 1, cap: "Grate the red winter carrots" },
      { el: "pot", scene: "pot", step: 2, cap: "Simmer slowly in full-cream milk" },
      { el: "lol", scene: "lol", cap: "Arre! Thoda aur ghee daalo!" },
      { el: "lol", scene: "ghee", step: 3, cap: "Roast in ghee till it shines" },
      { el: "final", scene: "final", cap: "Garma-garam halwa is ready!" },
    ];
    const SHOT_MS = 2300;
    const fmt = (sec) => `${Math.floor(sec / 60)}:${String(Math.round(sec % 60)).padStart(2, "0")}`;
    const kfmt = (n) => (n >= 1000 ? (n / 1000).toFixed(1) + "K" : String(n));
    const restart = (el, cls) => { el.classList.remove(cls); void el.offsetWidth; el.classList.add(cls); };
    const stage = (i) => stepPills.forEach((p, j) => { p.classList.toggle("on", j === i); p.classList.toggle("done", j < i); });
    const setRing = (p) => { ring.style.strokeDashoffset = String(264 * (1 - p / 100)); pct.textContent = Math.round(p) + "%"; };

    function reset() {
      raws.forEach((r) => r.classList.remove("in", "drop"));
      track.classList.remove("show");
      segEls.forEach((d, i) => { d.className = "seg"; d.style.flexGrow = SEGS[i].w; });
      bars.forEach((b) => b.classList.remove("lit"));
      playhead.style.transition = "none"; playhead.style.opacity = "0"; playhead.style.left = "0px";
      tags.forEach((t) => t.classList.remove("on"));
      bar.style.width = "0%"; durNow.textContent = "--:--";
      render.classList.remove("hide"); setRing(0); rmsg.textContent = "Waiting for raw clips";
      screen.querySelectorAll(".rs").forEach((s) => s.classList.remove("on"));
      screen.dataset.scene = ""; screen.classList.remove("has-step");
      cap.innerHTML = ""; likesEl.textContent = "0"; commentsEl.textContent = "0"; prog.style.width = "0%";
      stage(-1); status.textContent = "Waiting for clips…";
      monitor.classList.remove("show");
      showFrame("art-wait", "", "AI is watching…", "Looking for the moments worth keeping");
    }

    async function runOnce() {
      reset();
      await sleep(600);
      // 1. import
      stage(0); status.textContent = "Importing 3 raw clips…";
      for (const r of raws) { r.classList.add("in"); await sleep(380); }
      status.textContent = "14:32 of raw footage received"; rmsg.textContent = "Clips received - editing";
      bar.style.width = "12%";
      await sleep(900);
      raws.forEach((r) => r.classList.add("drop"));
      await sleep(450);
      track.classList.add("show");
      monitor.classList.add("show");
      await sleep(500);

      // 2. scan for the best moments
      stage(1); status.textContent = "Watching every second for the best moments…";
      const SCAN = 6500;
      const starts = []; { let a = 0; SEGS.forEach((s) => { starts.push(a / total); a += s.w; }); }
      let cur = -1;
      playhead.style.opacity = "1";
      void playhead.offsetWidth;
      playhead.style.transition = `left ${SCAN}ms linear`;
      playhead.style.left = "calc(100% - 2px)";
      const t0 = performance.now();
      for (;;) {
        const f = Math.min(1, (performance.now() - t0) / SCAN);
        bars.forEach((b, i) => b.classList.toggle("lit", i / BARS < f));
        let idx = 0; starts.forEach((st, i) => { if (f >= st) idx = i; });
        if (idx !== cur) {
          cur = idx; const sg = SEGS[idx];
          if (sg.keep) showFrame(sg.art, "keep", "✓ Keep · " + sg.keep, sg.why);
          else showFrame("art-wait", "cut", "✂ Cut", sg.why);
        }
        segEls.forEach((d, i) => { if (centers[i] < f && !d.classList.contains("keep") && !d.classList.contains("cut")) d.classList.add(SEGS[i].keep ? "keep" : "cut"); });
        bar.style.width = (12 + f * 38) + "%";
        if (f >= 1) break;
        await sleep(60);
      }
      status.textContent = "Found 6 great moments";
      await sleep(500);
      playhead.style.transition = "opacity .3s"; playhead.style.opacity = "0";

      // 3. cut the rest away
      stage(2); status.textContent = "Cutting the waiting, silences and shaky bits ✂";
      segEls.forEach((d, i) => { if (!SEGS[i].keep) d.classList.add("gone"); });
      showFrame("art-wait", "cut", "✂ Removing 14:02", "Waiting, silences, shaky and blurry bits");
      bars.forEach((b) => b.classList.remove("lit"));
      const from = 14 * 60 + 32, to = 30;
      for (let k = 0; k <= 20; k++) {
        durNow.textContent = fmt(from + (to - from) * (1 - Math.pow(1 - k / 20, 2)));
        bar.style.width = (50 + k) + "%";
        await sleep(60);
      }
      await sleep(500);

      // 4. polish: hook, captions, music... while the reel renders
      stage(3); status.textContent = "Adding hook, captions, step numbers and music";
      rmsg.textContent = "Rendering 9:16 reel";
      showFrame("art-bowl", "keep", "✨ Polishing", "Hook, captions, step numbers and music");
      for (let k = 0; k <= 24; k++) {
        setRing((k / 24) * 100);
        if (k % 4 === 0 && tags[k / 4]) tags[k / 4].classList.add("on");
        bar.style.width = (70 + (k / 24) * 30) + "%";
        await sleep(110);
      }
      stage(4); status.textContent = "Reel ready ✓ 0:30 · 9:16 · ready to post";
      rmsg.textContent = "Reel ready";
      await sleep(500);
      render.classList.add("hide");

      // 5. play the finished reel; the timeline follows along
      const keepSegs = segEls.filter((d, i) => SEGS[i].keep);
      let likes = 0, comments = 0;
      for (let s = 0; s < SHOTS.length; s++) {
        const shot = SHOTS[s];
        screen.querySelectorAll(".rs").forEach((x) => x.classList.remove("on"));
        const el = sceneEl(shot.el);
        void el.offsetWidth; el.classList.add("on");
        restart(flash, "go");
        screen.dataset.scene = shot.scene;
        screen.classList.toggle("has-step", !!shot.step);
        if (shot.step) rStep.textContent = String(shot.step);
        if (shot.scene === "lol") restart(screen, "shake");

        keepSegs.forEach((d, i) => d.classList.toggle("live", i === s));
        const seg = keepSegs[s];
        const sg = SEGS[segEls.indexOf(seg)];
        showFrame(sg.art, "keep", "▶ In the reel · " + sg.keep, sg.why);
        playhead.style.transition = "none"; playhead.style.opacity = "1";
        playhead.style.left = seg.offsetLeft + "px";
        void playhead.offsetWidth;
        playhead.style.transition = `left ${SHOT_MS}ms linear`;
        playhead.style.left = (seg.offsetLeft + seg.offsetWidth - 2) + "px";

        const words = shot.cap.split(" ");
        cap.innerHTML = words.map((w) => `<span>${w}</span>`).join(" ");
        const spans = cap.querySelectorAll("span");
        const per = (SHOT_MS - 200) / words.length;
        for (let w = 0; w < words.length; w++) {
          spans.forEach((x, j) => x.classList.toggle("on", j === w));
          likes += 40 + Math.floor(Math.random() * 90);
          likesEl.textContent = kfmt(likes);
          if (w % 2 === 0) { comments += 1 + Math.floor(Math.random() * 4); commentsEl.textContent = kfmt(comments); }
          likeBox.classList.toggle("hit", w % 3 === 0);
          prog.style.width = ((s + (w + 1) / words.length) / SHOTS.length) * 100 + "%";
          await sleep(per);
        }
        await sleep(200);
      }
      keepSegs.forEach((d) => d.classList.remove("live"));
      likeBox.classList.remove("hit");
      await sleep(1200);
    }
    whenVisible(editor, async () => { for (;;) await runOnce(); });
  }

  /* ---------------- chat demos ---------------- */
  function chatLoop(bodyId, script, festId) {
    const body = document.getElementById(bodyId);
    const fest = festId ? document.getElementById(festId) : null;
    const typing = async () => {
      const t = document.createElement("div");
      t.className = "msg ai typing"; t.innerHTML = "<i></i><i></i><i></i>";
      body.appendChild(t); await sleep(1100); t.remove();
    };
    whenVisible(body, async () => {
      for (;;) {
        body.innerHTML = "";
        if (fest) fest.querySelectorAll("span").forEach((s) => s.classList.remove("hot"));
        for (const [kind, a, b] of script) {
          if (kind === "fest") {
            fest.querySelector(`[data-f="${a}"]`).classList.add("hot");
            await sleep(500);
          } else if (kind === "scan") {
            const m = document.createElement("div");
            m.className = "msg ai scan";
            m.innerHTML = a.map((s) => `<span class="src">${s}</span>`).join("");
            body.appendChild(m);
            for (const src of m.querySelectorAll(".src")) { await sleep(520); src.classList.add("done"); }
            await sleep(500);
          } else if (kind === "cards") {
            await typing();
            const m = document.createElement("div");
            m.className = "msg ai cards";
            m.innerHTML = `<div>${a}</div>` + b.map(([e, n, t, c]) =>
              `<div class="trend"><span class="e">${e}</span>${n}<span class="t ${c}">${t}</span></div>`).join("");
            body.appendChild(m);
            await sleep(2600);
          } else {
            if (kind === "ai") await typing();
            const m = document.createElement("div");
            m.className = "msg " + kind; m.textContent = a;
            body.appendChild(m);
            await sleep(kind === "me" ? 1000 : 1800);
          }
        }
        await sleep(3400);
      }
    });
  }
  chatLoop("editChatBody", [
    ["me", "Isko catchy bana do, gold captions aur thoda fast music 🎶"],
    ["ai", "Ho gaya Nani! Gold captions, bouncy music aur fast cuts laga diye. Reel ban rahi hai..."],
    ["me", "Font thoda handwritten wala?"],
    ["ai", "Handwritten font download karke laga diya ✨ Preview ready hai."],
  ]);
  chatLoop("askChatBody", [
    ["me", "Is winter mein kya naya banaun? Lohri bhi aa rahi hai 🔥"],
    ["fest", "lohri"],
    ["scan", ["Instagram Reels", "YouTube", "Google Trends", "Food blogs"]],
    ["cards", "Abhi ye sabse zyada chal raha hai:", [
      ["🥕", "Gajar ka halwa", "Trending on Reels", ""],
      ["🥬", "Sarson da saag", "Winter favourite", "g"],
      ["🍬", "Til-gud gajak", "Lohri special", "r"],
    ]],
    ["ai", "Gajak aapke menu mein nahi hai. Lohri se pehle add kar dein?"],
    ["me", "Haan, ₹160 pe add kar do"],
    ["ai", "Til-gud gajak ₹160 pe menu mein add ho gaya 🧡"],
  ], "fest");

  /* ---------------- menu: search typing + switching a dish on/off ---------------- */
  const searchText = document.getElementById("searchText");
  const laddoo = document.getElementById("laddooToggle");
  const laddooRow = document.getElementById("laddooRow");
  const laddooSub = document.getElementById("laddooSub");
  const activeCount = document.getElementById("activeCount");
  const offCount = document.getElementById("offCount");
  function setLaddoo(on) {
    laddoo.classList.toggle("on", on);
    laddooRow.classList.toggle("off", !on);
    laddooSub.textContent = on ? "On the menu · ₹150" : "Not on the menu";
    activeCount.textContent = on ? "3" : "2";
    offCount.textContent = on ? "1" : "2";
    [activeCount, offCount].forEach((el) => { el.classList.remove("bump"); void el.offsetWidth; el.classList.add("bump"); });
  }
  whenVisible(searchText, async () => {
    const words = ["halwa", "saag", "laddoo"];
    for (let k = 0; ; k = (k + 1) % words.length) {
      for (let i = 1; i <= words[k].length; i++) { searchText.textContent = words[k].slice(0, i); await sleep(140); }
      if (words[k] === "laddoo") { await sleep(500); setLaddoo(true); }
      await sleep(1800);
      for (let i = words[k].length; i >= 0; i--) { searchText.textContent = words[k].slice(0, i); await sleep(60); }
      if (words[k] === "laddoo") setLaddoo(false);
      await sleep(400);
    }
  });

  /* ---------------- download: real file size + friendly toast ---------------- */
  const sizeEl = document.getElementById("apkSize");
  const dlBtn = document.getElementById("dlBtn");
  fetch(dlBtn.getAttribute("href"), { method: "HEAD" })
    .then((r) => {
      if (!r.ok) throw new Error("missing");
      const n = parseInt(r.headers.get("content-length") || "0", 10);
      sizeEl.textContent = n ? `📦 ${(n / 1048576).toFixed(1)} MB` : "📦 ready";
    })
    .catch(() => { sizeEl.textContent = "📦 APK not found on this server"; });
  dlBtn.addEventListener("click", () => {
    document.getElementById("dlToast").textContent = "❄ Downloading... open it from your downloads when it finishes.";
  });
})();
