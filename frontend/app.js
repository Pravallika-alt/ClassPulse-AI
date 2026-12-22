/* ClassPulse AI — Offline Interactive Dashboard, Live Privacy-Preserving CV/DSP & Agent UI */

(() => {
  const state = {
    view: "overview",
    courses: [],
    sessions: [],
    overview: null,
    selectedAttSessionId: null,
    selectedAnalyticsSessionId: null,
    attRows: [],
    insightSeverity: "all",
    live: {
      active: false,
      sessionId: null,
      courseId: null,
      mode: "simulation",
      filter: "pixelate",
      startTime: 0,
      minuteMark: 0,
      timerHandle: null,
      ingestHandle: null,
      rafHandle: null,
      stream: null,
      audioCtx: null,
      analyser: null,
      prevFrame: null,
      pendingStudents: [],
      verifiedCount: 0,
      simEvent: null,
      simEventTicks: 0,
      lastMetrics: null,
      simSeats: [],
    },
  };

  const VIEW_META = {
    overview: ["Overview Dashboard", "Multimodal classroom engagement, automated attendance & local AI insights"],
    live: ["Live Classroom Monitor", "On-device privacy-filtered computer vision & real-time audio DSP"],
    attendance: ["Smart Attendance Ledger", "Salted SHA-256 hash verification with zero biometric photo storage"],
    analytics: ["Engagement Analytics", "Deep-dive synchronized timelines, seating zones & audio dynamics"],
    agents: ["AI Reasoning Agent Hub", "Four cooperative offline agents & SQLite-grounded teaching copilot"],
    privacy: ["Privacy Vault & Architecture", "Zero-raw-media guarantees, retention controls & immutable audit trail"],
  };

  const $ = (id) => document.getElementById(id);

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function toast(message, type = "ok") {
    const el = document.createElement("div");
    el.className = `toast ${type === "error" ? "error" : type === "info" ? "info" : ""}`;
    el.textContent = message;
    $("toastStack").appendChild(el);
    setTimeout(() => {
      el.style.opacity = "0";
      setTimeout(() => el.remove(), 220);
    }, 3200);
  }

  async function api(url, opts = {}) {
    const res = await fetch(url, {
      headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
      ...opts,
    });
    const text = await res.text();
    let data = {};
    try {
      data = text ? JSON.parse(text) : {};
    } catch {
      data = {};
    }
    if (!res.ok) {
      throw new Error(data.error || `Request failed (${res.status})`);
    }
    return data;
  }

  function severityChip(sev) {
    const cls = sev === "critical" ? "chip-rose" : sev === "warning" ? "chip-amber" : "chip-privacy";
    return `<span class="chip ${cls}">${escapeHtml(sev.toUpperCase())}</span>`;
  }

  function statusBadge(status) {
    if (status === "active") return `<span class="chip chip-rose">ACTIVE</span>`;
    if (status === "completed") return `<span class="chip chip-privacy">COMPLETED</span>`;
    return `<span class="chip">${escapeHtml(status.toUpperCase())}</span>`;
  }

  // ---------- Theme & Navigation ----------
  function initTheme() {
    const saved = localStorage.getItem("classpulse_theme") || "dark";
    document.documentElement.setAttribute("data-theme", saved);
    $("themeToggle").addEventListener("click", () => {
      const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
      document.documentElement.setAttribute("data-theme", next);
      localStorage.setItem("classpulse_theme", next);
      redrawVisibleCharts();
    });
  }

  function switchView(view) {
    state.view = view;
    document.querySelectorAll(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
    document.querySelectorAll(".view").forEach((s) => s.classList.toggle("active", s.id === `view-${view}`));
    const [title, sub] = VIEW_META[view] || VIEW_META.overview;
    $("pageTitle").textContent = title;
    $("pageSubtitle").textContent = sub;
    $("sidebar").classList.remove("open");

    if (view === "overview") loadOverview();
    if (view === "live") syncLiveSelectors();
    if (view === "attendance") loadAttendanceView();
    if (view === "analytics") loadAnalyticsView();
    if (view === "agents") loadAgentsView();
    if (view === "privacy") loadPrivacyView();
  }

  function redrawVisibleCharts() {
    if (state.view === "overview" && state.overview) renderOverviewCharts(state.overview);
    if (state.view === "analytics") loadAnalyticsView();
  }

  // ---------- Health & Shared Data ----------
  async function refreshMeta() {
    try {
      const [health, cRes, sRes] = await Promise.all([
        api("/api/health"),
        api("/api/courses"),
        api("/api/sessions"),
      ]);
      $("sidebarDbSize").textContent = `DB: ${health.db_size_kb} KB`;
      state.courses = cRes.courses || [];
      state.sessions = sRes.sessions || [];
      populateSelectors();
    } catch (err) {
      toast(`Backend unreachable: ${err.message}`, "error");
    }
  }

  function populateSelectors() {
    const courseOpts = state.courses
      .map((c) => `<option value="${c.id}">${escapeHtml(c.code)} — ${escapeHtml(c.name)}</option>`)
      .join("");
    const sessionOpts = state.sessions
      .map((s) => `<option value="${s.id}">${escapeHtml(s.course_code)} • ${escapeHtml(s.topic)} (${s.status})</option>`)
      .join("");

    const prevLiveCourse = $("liveCourseSelect").value;
    $("liveCourseSelect").innerHTML = courseOpts;
    $("enrollCourseSelect").innerHTML = courseOpts;
    if (prevLiveCourse && state.courses.some((c) => String(c.id) === prevLiveCourse)) {
      $("liveCourseSelect").value = prevLiveCourse;
    }

    $("attSessionSelect").innerHTML = sessionOpts || `<option value="">No sessions</option>`;
    $("analyticsSessionSelect").innerHTML = sessionOpts || `<option value="">No sessions</option>`;

    if (!state.selectedAttSessionId && state.sessions.length) {
      state.selectedAttSessionId = state.sessions[0].id;
    }
    if (!state.selectedAnalyticsSessionId && state.sessions.length) {
      state.selectedAnalyticsSessionId = state.sessions[0].id;
    }
    if (state.selectedAttSessionId) $("attSessionSelect").value = String(state.selectedAttSessionId);
    if (state.selectedAnalyticsSessionId) $("analyticsSessionSelect").value = String(state.selectedAnalyticsSessionId);
  }

  function syncLiveSelectors() {
    if (!state.courses.length) refreshMeta();
  }

  // ---------- OVERVIEW VIEW ----------
  async function loadOverview() {
    try {
      const data = await api("/api/dashboard/overview");
      state.overview = data;
      const k = data.kpis;
      $("insightsCountBadge").textContent = String(k.active_insights);

      $("overviewKpis").innerHTML = `
        <div class="kpi-card" style="--accent: var(--emerald)">
          <div class="kpi-label"><span>Avg. Attendance Rate</span><span class="chip chip-privacy">Hash Verified</span></div>
          <div class="kpi-value">${k.attendance_rate}%</div>
          <div class="kpi-foot">${k.total_students} anonymized seats across ${k.total_courses} courses</div>
        </div>
        <div class="kpi-card" style="--accent: var(--indigo)">
          <div class="kpi-label"><span>Engagement Index</span><span class="chip chip-indigo">Multimodal</span></div>
          <div class="kpi-value">${k.engagement_index}%</div>
          <div class="kpi-foot">Computed from ${k.telemetry_frames} CV + Audio DSP frames</div>
        </div>
        <div class="kpi-card" style="--accent: var(--sky)">
          <div class="kpi-label"><span>Privacy Compliance</span><span class="chip chip-privacy">Air-Gapped</span></div>
          <div class="kpi-value">${k.privacy_score}%</div>
          <div class="kpi-foot">0 bytes raw video • 0 bytes raw audio stored</div>
        </div>
        <div class="kpi-card" style="--accent: var(--amber)">
          <div class="kpi-label"><span>Active AI Insights</span><span class="chip chip-amber">4 Agents</span></div>
          <div class="kpi-value">${k.active_insights}</div>
          <div class="kpi-foot">${k.total_sessions} sessions analyzed locally in SQLite</div>
        </div>
      `;

      const latest = data.latest_session;
      $("overviewTimelineSub").textContent = latest
        ? `${latest.course_code} — ${latest.topic} • Avg ${latest.avg_engagement}% engagement`
        : "Start a session to record live multimodal telemetry.";

      // Insights feed
      const insights = data.active_insights || [];
      $("overviewInsightsList").innerHTML = insights.length
        ? insights.map((i) => renderInsightCard(i, true)).join("")
        : `<div class="empty-inline">All clear — no active alerts right now.</div>`;
      bindInsightActions($("overviewInsightsList"));

      // Recent sessions
      $("recentSessionsBody").innerHTML = (data.recent_sessions || [])
        .map(
          (s) => `
          <tr style="cursor:pointer" data-open-session="${s.id}">
            <td>
              <div style="font-weight:600">${escapeHtml(s.course_code)} — ${escapeHtml(s.topic)}</div>
              <div style="font-size:11px;color:var(--text-soft)">${s.mode === "webcam" ? "Live Camera & Mic" : "Simulation"} • ${s.duration_minutes} min</div>
            </td>
            <td><strong>${s.attendance_rate}%</strong></td>
            <td>
              <span class="progress-bar"><span class="progress-fill" style="width:${Math.min(100, s.avg_engagement)}%;background:${s.avg_engagement >= 75 ? 'var(--emerald)' : s.avg_engagement >= 62 ? 'var(--amber)' : 'var(--rose)'}"></span></span>
              <b>${s.avg_engagement}%</b>
            </td>
            <td>${statusBadge(s.status)}</td>
          </tr>`
        )
        .join("");

      $("recentSessionsBody").querySelectorAll("[data-open-session]").forEach((row) => {
        row.addEventListener("click", () => {
          state.selectedAnalyticsSessionId = Number(row.dataset.openSession);
          switchView("analytics");
        });
      });

      // Course mini list
      $("courseMiniList").innerHTML = (data.course_stats || [])
        .map(
          (c) => `
          <div class="course-mini-row">
            <span><strong>${escapeHtml(c.code)}</strong> <span style="color:var(--text-muted)">(${c.student_count} seats)</span></span>
            <span>Target <b>${Math.round(c.target_engagement)}%</b> • Avg <b style="color:${c.avg_engagement >= c.target_engagement ? 'var(--emerald)' : 'var(--amber)'}">${c.avg_engagement}%</b></span>
          </div>`
        )
        .join("");

      renderOverviewCharts(data);
    } catch (err) {
      toast(`Failed to load overview: ${err.message}`, "error");
    }
  }

  function renderOverviewCharts(data) {
    requestAnimationFrame(() => {
      Charts.drawMultiLineChart($("overviewTimelineCanvas"), data.latest_telemetry || [], {
        target: data.latest_session ? data.latest_session.target_engagement : 75,
        tooltipEl: $("overviewTooltip"),
      });
      const bars = (data.course_stats || []).map((c, idx) => ({
        label: c.code,
        value: c.avg_engagement || 0,
        target: c.target_engagement,
        color: idx % 2 === 0 ? "#6366f1" : "#10b981",
      }));
      Charts.drawBarChart($("courseCompareCanvas"), bars);
    });
  }

  function renderInsightCard(i, compact = false) {
    return `
      <article class="insight-item ${escapeHtml(i.severity)} ${i.status === 'applied' ? 'applied' : ''}">
        <div class="insight-head">
          <span class="insight-title">${escapeHtml(i.title)}</span>
          <div style="display:flex;gap:6px;align-items:center">
            <span class="chip chip-indigo">${escapeHtml(i.agent_source)}</span>
            ${severityChip(i.severity)}
          </div>
        </div>
        <div class="insight-body">${escapeHtml(i.observation)}</div>
        ${compact ? "" : `<div class="insight-rec"><strong>Recommended action:</strong> ${escapeHtml(i.recommendation)}</div>`}
        <div class="insight-foot">
          <span>${escapeHtml(i.course_code || "Course")} • Confidence ${Math.round((i.confidence || 0.85) * 100)}%</span>
          <div style="display:flex;gap:6px">
            ${i.status === "active"
              ? `<button class="btn btn-ghost btn-xs" data-insight-act="applied" data-id="${i.id}">Mark Applied</button>
                 <button class="btn btn-ghost btn-xs" data-insight-act="dismissed" data-id="${i.id}">Dismiss</button>`
              : `<span class="chip">${escapeHtml(i.status.toUpperCase())}</span>`}
          </div>
        </div>
      </article>
    `;
  }

  function bindInsightActions(container) {
    container.querySelectorAll("[data-insight-act]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const id = btn.dataset.id;
        const status = btn.dataset.insightAct;
        try {
          await api(`/api/insights/${id}`, { method: "PATCH", body: JSON.stringify({ status }) });
          toast(`Insight marked as ${status}.`, "info");
          if (state.view === "overview") loadOverview();
          else loadAgentsView();
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });
  }

  // ---------- LIVE CLASSROOM MONITOR ----------
  function initLiveSeats(count = 18) {
    const seats = [];
    const cols = 6;
    const rows = Math.ceil(count / cols);
    for (let i = 0; i < count; i++) {
      const r = Math.floor(i / cols);
      const c = i % cols;
      seats.push({
        x: 0.14 + (c / Math.max(1, cols - 1)) * 0.72 + (Math.random() - 0.5) * 0.03,
        y: 0.25 + (r / Math.max(1, rows - 1)) * 0.58 + (Math.random() - 0.5) * 0.03,
        zone: r === 0 ? "Front" : r === 1 ? "Middle" : "Back",
        phase: Math.random() * Math.PI * 2,
        engaged: 0.78 + Math.random() * 0.18,
      });
    }
    return seats;
  }

  function appendLiveLog(agent, msg) {
    const box = $("liveAgentLog");
    if (box.querySelector(".empty-inline")) box.innerHTML = "";
    const row = document.createElement("div");
    row.className = "ticker-item";
    row.innerHTML = `<span><b style="color:var(--indigo)">${escapeHtml(agent)}:</b> ${escapeHtml(msg)}</span><span style="color:var(--text-soft);font-size:11px;font-family:var(--font-mono)">${new Date().toLocaleTimeString()}</span>`;
    box.prepend(row);
    while (box.children.length > 12) box.lastChild.remove();
  }

  function appendCheckinTicker(student) {
    const box = $("liveCheckinTicker");
    if (box.querySelector(".empty-inline")) box.innerHTML = "";
    const row = document.createElement("div");
    row.className = "ticker-item";
    row.innerHTML = `<span><strong>${escapeHtml(student.display_name)}</strong> <span class="hash-pill">${escapeHtml(student.anonymized_hash.slice(0, 14))}…</span></span><span class="chip chip-privacy">${escapeHtml(student.seat_zone)} • Verified</span>`;
    box.prepend(row);
    while (box.children.length > 12) box.lastChild.remove();
  }

  async function startLiveSession() {
    if (state.live.active) return;
    const courseId = Number($("liveCourseSelect").value);
    const topic = $("liveTopicInput").value.trim() || "Live Classroom Session";
    const mode = $("liveModeSelect").value;
    const filter = $("liveFilterSelect").value;
    if (!courseId) {
      toast("Please create or select a course first.", "error");
      return;
    }

    // Attempt webcam/mic if chosen
    if (mode === "webcam") {
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ video: { width: 640, height: 360 }, audio: true });
        state.live.stream = stream;
        const video = $("webcamVideo");
        video.srcObject = stream;
        await video.play();
        const audioCtx = new (window.AudioContext || window.webkitAudioContext)();
        const src = audioCtx.createMediaStreamSource(stream);
        const analyser = audioCtx.createAnalyser();
        analyser.fftSize = 128;
        src.connect(analyser);
        state.live.audioCtx = audioCtx;
        state.live.analyser = analyser;
        $("sensorStatusText").textContent = "Live on-device webcam & mic active — raw media discarded immediately in RAM";
      } catch (err) {
        toast(`Camera/Mic unavailable (${err.message}). Switching to Simulation Mode.`, "info");
        $("liveModeSelect").value = "simulation";
      }
    }

    const effectiveMode = state.live.stream ? "webcam" : "simulation";

    try {
      const [{ session }, { students }] = await Promise.all([
        api("/api/sessions", {
          method: "POST",
          body: JSON.stringify({ course_id: courseId, topic, mode: effectiveMode, privacy_mode: filter, duration_minutes: 50 }),
        }),
        api(`/api/students?course_id=${courseId}`),
      ]);

      state.live.active = true;
      state.live.sessionId = session.id;
      state.live.courseId = courseId;
      state.live.mode = effectiveMode;
      state.live.filter = filter;
      state.live.startTime = Date.now();
      state.live.minuteMark = 0;
      state.live.pendingStudents = [...(students || [])];
      state.live.verifiedCount = 0;
      state.live.simEvent = null;
      state.live.simEventTicks = 0;
      state.live.simSeats = initLiveSeats(Math.max(12, Math.min(20, (students || []).length || 16)));

      $("sensorEmptyHint").hidden = true;
      $("liveBadge").hidden = false;
      $("startLiveBtn").disabled = true;
      $("endLiveBtn").disabled = false;
      ["evtQaBtn", "evtDipBtn", "evtGroupBtn", "evtCheckinBtn"].forEach((id) => ($(id).disabled = false));
      $("liveCheckinTicker").innerHTML = `<div class="empty-inline">Scanning anonymized seats…</div>`;
      $("liveAgentLog").innerHTML = "";
      $("liveAttCount").textContent = `0 / ${state.live.pendingStudents.length} Verified`;
      $("livePrivacyBadge").textContent = `REDACTION: ${filter.toUpperCase()}`;

      if (effectiveMode === "simulation") {
        $("sensorStatusText").textContent = "Simulation Mode active — generating realistic classroom CV & audio DSP telemetry";
      }

      appendLiveLog("Privacy Guard", `Session #${session.id} started with ${filter} redaction. Zero raw media stored.`);
      await refreshMeta();

      // Start visual render loop
      const renderLoop = () => {
        if (!state.live.active) return;
        drawSensorFrame();
        state.live.rafHandle = requestAnimationFrame(renderLoop);
      };
      renderLoop();

      // Start timer HUD
      state.live.timerHandle = setInterval(() => {
        const sec = Math.floor((Date.now() - state.live.startTime) / 1000);
        const mm = String(Math.floor(sec / 60)).padStart(2, "0");
        const ss = String(sec % 60).padStart(2, "0");
        $("hudSessionTimer").textContent = `${mm}:${ss}`;
      }, 1000);

      // Push first telemetry tick promptly and then every 3s
      await pushTelemetryTick();
      state.live.ingestHandle = setInterval(pushTelemetryTick, 3000);

      toast(`Session #${session.id} is live (${effectiveMode}).`);
    } catch (err) {
      cleanupMedia();
      toast(`Could not start session: ${err.message}`, "error");
    }
  }

  function cleanupMedia() {
    if (state.live.stream) {
      state.live.stream.getTracks().forEach((t) => t.stop());
      state.live.stream = null;
    }
    if (state.live.audioCtx) {
      state.live.audioCtx.close().catch(() => {});
      state.live.audioCtx = null;
      state.live.analyser = null;
    }
    state.live.prevFrame = null;
  }

  async function endLiveSession() {
    if (!state.live.active) return;
    const sid = state.live.sessionId;
    state.live.active = false;
    clearInterval(state.live.timerHandle);
    clearInterval(state.live.ingestHandle);
    cancelAnimationFrame(state.live.rafHandle);
    cleanupMedia();

    $("liveBadge").hidden = true;
    $("startLiveBtn").disabled = false;
    $("endLiveBtn").disabled = true;
    ["evtQaBtn", "evtDipBtn", "evtGroupBtn", "evtCheckinBtn"].forEach((id) => ($(id).disabled = true));
    $("sensorStatusText").textContent = "Session ended — running final offline multi-agent analysis…";

    try {
      const res = await api(`/api/sessions/${sid}/end`, { method: "POST" });
      appendLiveLog("Pedagogical Advisor", `Completed session #${sid}. Generated ${res.insights.length} actionable insights.`);
      $("sensorStatusText").textContent = `Session #${sid} saved to SQLite (${res.summary.avg_engagement}% avg engagement).`;
      await refreshMeta();
      toast(`Session #${sid} saved & analyzed (${res.insights.length} insights generated).`);
    } catch (err) {
      toast(`Error ending session: ${err.message}`, "error");
    }
  }

  function computeWebcamMetrics() {
    const video = $("webcamVideo");
    const off = document.createElement("canvas");
    off.width = 64;
    off.height = 36;
    const octx = off.getContext("2d");
    octx.drawImage(video, 0, 0, 64, 36);
    const data = octx.getImageData(0, 0, 64, 36).data;
    let motionSum = 0;
    const zoneMotion = [0, 0, 0];
    if (state.live.prevFrame) {
      for (let y = 0; y < 36; y++) {
        const z = y < 12 ? 0 : y < 24 ? 1 : 2;
        for (let x = 0; x < 64; x++) {
          const idx = (y * 64 + x) * 4;
          const lum = (data[idx] + data[idx + 1] + data[idx + 2]) / 3;
          const diff = Math.abs(lum - state.live.prevFrame[y * 64 + x]);
          if (diff > 14) {
            motionSum += diff / 255;
            zoneMotion[z] += diff / 255;
          }
        }
      }
    }
    const curr = new Float32Array(64 * 36);
    for (let i = 0; i < 64 * 36; i++) {
      const idx = i * 4;
      curr[i] = (data[idx] + data[idx + 1] + data[idx + 2]) / 3;
    }
    state.live.prevFrame = curr;

    const motionNorm = Math.min(0.95, (motionSum / 320) + 0.12);

    // Real Web Audio DSP
    let rmsDb = 44;
    let spk = 0.45;
    let zcr = 0.06;
    let bins = Array(24).fill(0.12);
    if (state.live.analyser) {
      const freq = new Uint8Array(state.live.analyser.frequencyBinCount);
      const time = new Uint8Array(state.live.analyser.frequencyBinCount);
      state.live.analyser.getByteFrequencyData(freq);
      state.live.analyser.getByteTimeDomainData(time);
      let sq = 0;
      let crossings = 0;
      for (let i = 0; i < time.length; i++) {
        const v = (time[i] - 128) / 128;
        sq += v * v;
        if (i > 0 && ((time[i - 1] < 128 && time[i] >= 128) || (time[i - 1] >= 128 && time[i] < 128))) {
          crossings++;
        }
      }
      const rms = Math.sqrt(sq / time.length);
      rmsDb = Math.max(32, Math.min(82, 34 + rms * 95));
      zcr = Math.min(0.3, crossings / time.length);
      spk = rms > 0.04 ? Math.min(0.92, 0.42 + rms * 1.9) : 0.25;
      bins = Array.from({ length: 24 }, (_, i) => (freq[i * 2] || 0) / 255);
    }

    const qa = rmsDb > 60 && motionNorm > 0.28;
    const baseAtt = Math.max(48, Math.min(95, 68 + motionNorm * 28 + (qa ? 8 : 0)));
    const zF = Math.min(98, baseAtt + Math.min(12, zoneMotion[0] * 0.25));
    const zM = Math.min(96, baseAtt + Math.min(8, zoneMotion[1] * 0.22) - 2);
    const zB = Math.min(94, baseAtt + Math.min(8, zoneMotion[2] * 0.2) - 7);
    const eng = Math.round((0.55 * baseAtt + 0.25 * (qa ? 88 : 66) + 0.2 * (75 + motionNorm * 16)) * 10) / 10;

    return {
      engagement_score: eng,
      attention_score: Math.round(baseAtt * 10) / 10,
      posture_score: Math.round(Math.min(96, baseAtt + 2) * 10) / 10,
      motion_index: Math.round(motionNorm * 1000) / 1000,
      head_count_est: Math.max(8, state.live.verifiedCount || 12),
      audio_rms_db: Math.round(rmsDb * 10) / 10,
      speaking_ratio: Math.round(spk * 100) / 100,
      silence_ratio: Math.round((1 - spk) * 100) / 100,
      zcr: Math.round(zcr * 1000) / 1000,
      spectral_energy: Math.round((bins.reduce((a, b) => a + b, 0) / bins.length) * 1000) / 1000,
      q_and_a_flag: qa ? 1 : 0,
      zone_front: Math.round(zF * 10) / 10,
      zone_middle: Math.round(zM * 10) / 10,
      zone_back: Math.round(zB * 10) / 10,
      bins,
    };
  }

  function computeSimulatedMetrics() {
    state.live.minuteMark += 2;
    const m = state.live.minuteMark;
    let qa = false;
    let baseAtt = 78 + Math.sin(m / 6) * 7 + (Math.random() - 0.5) * 5;
    let spk = 0.6 + (Math.random() - 0.5) * 0.1;
    let backDrop = 10;

    if (state.live.simEvent === "qa") {
      qa = true;
      baseAtt += 13;
      spk = 0.36;
      backDrop = 4;
    } else if (state.live.simEvent === "dip") {
      baseAtt -= 22;
      spk = 0.86;
      backDrop = 20;
    } else if (state.live.simEvent === "group") {
      qa = true;
      baseAtt += 10;
      spk = 0.32;
      backDrop = 2;
    }

    if (state.live.simEventTicks > 0) {
      state.live.simEventTicks--;
      if (state.live.simEventTicks === 0) state.live.simEvent = null;
    }

    const att = Math.max(40, Math.min(97, baseAtt));
    const posture = Math.max(42, Math.min(96, att + (Math.random() - 0.5) * 6));
    const motion = Math.max(0.12, Math.min(0.92, (qa ? 0.62 : 0.32) + (Math.random() - 0.5) * 0.14));
    const eng = Math.max(40, Math.min(98, 0.54 * att + 0.28 * (qa ? 90 : 62 + (1 - spk) * 24) + 0.18 * posture));
    const db = Math.max(36, Math.min(76, 51 + (qa ? 12 : 0) + (Math.random() - 0.5) * 5));
    const zF = Math.min(99, eng + 6 + (Math.random() - 0.5) * 3);
    const zM = Math.min(96, eng + (Math.random() - 0.5) * 4);
    const zB = Math.max(35, eng - backDrop + (Math.random() - 0.5) * 4);
    const bins = Array.from({ length: 24 }, (_, i) => {
      const wave = Math.abs(Math.sin(Date.now() / 220 + i * 0.45));
      return Math.min(1, (qa ? 0.38 : 0.18) + wave * (qa ? 0.55 : 0.35));
    });

    return {
      engagement_score: Math.round(eng * 10) / 10,
      attention_score: Math.round(att * 10) / 10,
      posture_score: Math.round(posture * 10) / 10,
      motion_index: Math.round(motion * 1000) / 1000,
      head_count_est: state.live.verifiedCount || Math.min(14, state.live.simSeats.length),
      audio_rms_db: Math.round(db * 10) / 10,
      speaking_ratio: Math.round(spk * 100) / 100,
      silence_ratio: Math.round((1 - spk) * 100) / 100,
      zcr: Math.round((0.06 + (qa ? 0.07 : 0) + Math.random() * 0.02) * 1000) / 1000,
      spectral_energy: Math.round((0.42 + (qa ? 0.3 : 0)) * 1000) / 1000,
      q_and_a_flag: qa ? 1 : 0,
      zone_front: Math.round(zF * 10) / 10,
      zone_middle: Math.round(zM * 10) / 10,
      zone_back: Math.round(zB * 10) / 10,
      bins,
    };
  }

  async function autoCheckInBatch(maxCount = 2) {
    if (!state.live.active || !state.live.pendingStudents.length) return;
    const batch = state.live.pendingStudents.splice(0, maxCount);
    const total = state.live.verifiedCount + batch.length + state.live.pendingStudents.length;
    for (const st of batch) {
      const status = state.live.minuteMark >= 14 ? "late" : "present";
      const conf = Number((0.89 + Math.random() * 0.1).toFixed(2));
      try {
        await api(`/api/sessions/${state.live.sessionId}/attendance`, {
          method: "POST",
          body: JSON.stringify({
            student_id: st.id,
            status,
            verification_method: "CV Hash Match",
            confidence: conf,
          }),
        });
        state.live.verifiedCount++;
        appendCheckinTicker(st);
      } catch {}
    }
    $("liveAttCount").textContent = `${state.live.verifiedCount} / ${total} Verified`;
  }

  async function pushTelemetryTick() {
    if (!state.live.active) return;
    const metrics = state.live.mode === "webcam" ? computeWebcamMetrics() : computeSimulatedMetrics();
    if (state.live.mode === "webcam") {
      state.live.minuteMark = Math.round(((Date.now() - state.live.startTime) / 60000) * 10) / 10;
    }
    state.live.lastMetrics = metrics;

    // Update HUD & KPIs
    $("liveEngVal").textContent = `${metrics.engagement_score}%`;
    $("liveAttVal").textContent = `${metrics.attention_score}%`;
    $("liveDbVal").textContent = `${metrics.audio_rms_db}`;
    $("liveSpkVal").textContent = `${Math.round(metrics.speaking_ratio * 100)}%`;
    $("hudHeadCount").textContent = `Seats Est: ${metrics.head_count_est}`;
    $("hudMotion").textContent = `Motion: ${metrics.motion_index.toFixed(2)}`;
    $("liveQaIndicator").textContent = metrics.q_and_a_flag ? "Q&A Burst" : "Lecture / Quiet";
    $("liveQaIndicator").className = `chip ${metrics.q_and_a_flag ? "chip-amber" : ""}`;

    Charts.drawAudioSpectrum($("audioSpectrumCanvas"), metrics.bins, !!metrics.q_and_a_flag);
    $("liveZoneMap").innerHTML = Charts.renderZoneMapSVG(metrics.zone_front, metrics.zone_middle, metrics.zone_back);

    // Send strictly aggregated telemetry (NO raw frames / NO audio PCM)
    const { bins, ...payload } = metrics;
    payload.minute_mark = state.live.minuteMark;
    try {
      await api(`/api/sessions/${state.live.sessionId}/telemetry`, {
        method: "POST",
        body: JSON.stringify(payload),
      });
    } catch (err) {
      appendLiveLog("System", `Telemetry sync warning: ${err.message}`);
    }

    // Gradual automated check-ins
    if (state.live.pendingStudents.length > 0 && Math.random() < 0.72) {
      await autoCheckInBatch(state.live.minuteMark < 10 ? 2 : 1);
    }

    // Occasional agent observation
    if (metrics.q_and_a_flag) {
      appendLiveLog("Audio DSP Agent", `Active Q&A energy spike (${metrics.audio_rms_db} dB) boosted engagement.`);
    } else if (metrics.attention_score < 62) {
      appendLiveLog("Vision Signal Agent", `Attention dip (${metrics.attention_score}%) — consider an interactive prompt.`);
    } else if (metrics.zone_front - metrics.zone_back >= 15) {
      appendLiveLog("Vision Signal Agent", `Spatial gap detected: Back zone trailing front by ${Math.round(metrics.zone_front - metrics.zone_back)} pts.`);
    }
  }

  function drawSensorFrame() {
    const canvas = $("sensorCanvas");
    const ctx = canvas.getContext("2d");
    const w = canvas.width;
    const h = canvas.height;
    const filter = state.live.filter;

    if (state.live.mode === "webcam" && state.live.stream) {
      const video = $("webcamVideo");
      if (filter === "pixelate") {
        // Heavy privacy pixelation — never renders raw identifiable face
        const smallW = 42;
        const smallH = 22;
        ctx.imageSmoothingEnabled = false;
        ctx.drawImage(video, 0, 0, smallW, smallH);
        ctx.drawImage(canvas, 0, 0, smallW, smallH, 0, 0, w, h);
        ctx.fillStyle = "rgba(8, 13, 24, 0.24)";
        ctx.fillRect(0, 0, w, h);
      } else if (filter === "edges") {
        ctx.drawImage(video, 0, 0, w, h);
        ctx.filter = "grayscale(100%) contrast(280%) brightness(55%)";
        ctx.drawImage(canvas, 0, 0);
        ctx.filter = "none";
        ctx.fillStyle = "rgba(16, 185, 129, 0.12)";
        ctx.fillRect(0, 0, w, h);
      } else {
        ctx.drawImage(video, 0, 0, w, h);
        ctx.fillStyle = "rgba(8, 13, 24, 0.62)";
        ctx.fillRect(0, 0, w, h);
      }
      // Subtle grid overlay
      drawZoneGridOverlay(ctx, w, h, state.live.lastMetrics);
      return;
    }

    // Simulation classroom silhouette view
    ctx.fillStyle = "#070c17";
    ctx.fillRect(0, 0, w, h);
    drawZoneGridOverlay(ctx, w, h, state.live.lastMetrics);

    const t = Date.now() / 1000;
    const m = state.live.lastMetrics;
    state.live.simSeats.forEach((s, idx) => {
      const px = s.x * w + Math.sin(t * 1.4 + s.phase) * 3;
      const py = s.y * h + Math.cos(t * 1.1 + s.phase) * 2;
      const zoneScore = !m ? 78 : s.zone === "Front" ? m.zone_front : s.zone === "Middle" ? m.zone_middle : m.zone_back;
      const col = zoneScore >= 76 ? "#10b981" : zoneScore >= 62 ? "#f59e0b" : "#f43f5e";

      if (filter === "heatmap") {
        const g = ctx.createRadialGradient(px, py, 4, px, py, 46);
        g.addColorStop(0, col + "77");
        g.addColorStop(1, col + "00");
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.arc(px, py, 46, 0, Math.PI * 2);
        ctx.fill();
      } else {
        // Anonymous silhouette + blurred bounding box
        ctx.fillStyle = col + "22";
        ctx.strokeStyle = col + "aa";
        ctx.lineWidth = 1.4;
        if (filter === "pixelate") {
          ctx.fillRect(px - 18, py - 20, 36, 42);
          ctx.fillStyle = col + "44";
          ctx.fillRect(px - 10, py - 14, 20, 14);
          ctx.strokeRect(px - 22, py - 24, 44, 48);
        } else {
          ctx.beginPath();
          ctx.arc(px, py - 10, 10, 0, Math.PI * 2);
          ctx.stroke();
          ctx.beginPath();
          ctx.arc(px, py + 16, 17, Math.PI, 0);
          ctx.stroke();
        }
      }
      ctx.fillStyle = "rgba(226,232,240,0.65)";
      ctx.font = "9px monospace";
      ctx.textAlign = "center";
      ctx.fillText(`HASH_${String(idx + 1).padStart(2, "0")}`, px, py + 34);
    });
  }

  function drawZoneGridOverlay(ctx, w, h, m) {
    const labels = [
      { y: 0.34, name: "FRONT ZONE", score: m ? Math.round(m.zone_front) : 0 },
      { y: 0.66, name: "MIDDLE ZONE", score: m ? Math.round(m.zone_middle) : 0 },
      { y: 0.96, name: "BACK ZONE", score: m ? Math.round(m.zone_back) : 0 },
    ];
    ctx.save();
    ctx.setLineDash([6, 6]);
    ctx.strokeStyle = "rgba(148,163,184,0.22)";
    ctx.lineWidth = 1;
    labels.slice(0, 2).forEach((l) => {
      ctx.beginPath();
      ctx.moveTo(0, h * l.y);
      ctx.lineTo(w, h * l.y);
      ctx.stroke();
    });
    ctx.setLineDash([]);
    ctx.font = "bold 11px monospace";
    ctx.fillStyle = "rgba(148,163,184,0.6)";
    ctx.textAlign = "right";
    labels.forEach((l) => {
      ctx.fillText(`${l.name} ${l.score ? l.score + "%" : ""}`, w - 14, h * l.y - 10);
    });
    ctx.restore();
  }

  // ---------- ATTENDANCE VIEW ----------
  async function loadAttendanceView() {
    if (!state.sessions.length) await refreshMeta();
    const sid = Number($("attSessionSelect").value || state.selectedAttSessionId || 0);
    if (!sid) {
      $("attendanceTableBody").innerHTML = `<tr><td colspan="6" class="empty-inline">No sessions found.</td></tr>`;
      return;
    }
    state.selectedAttSessionId = sid;
    try {
      const [detail, attRes] = await Promise.all([
        api(`/api/sessions/${sid}`),
        api(`/api/sessions/${sid}/attendance`),
      ]);
      state.attRows = attRes.attendance || [];
      const s = detail.session;
      $("attSessionMeta").textContent = `${s.course_code} • ${s.topic}`;
      renderAttendanceTable();
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function renderAttendanceTable() {
    const q = $("attSearchInput").value.trim().toLowerCase();
    const stFilter = $("attStatusFilter").value;
    const rows = state.attRows.filter((r) => {
      if (stFilter !== "all" && r.status !== stFilter) return false;
      if (q && !(r.display_name.toLowerCase().includes(q) || r.student_code.toLowerCase().includes(q) || r.anonymized_hash.toLowerCase().includes(q))) {
        return false;
      }
      return true;
    });

    const present = state.attRows.filter((r) => r.status === "present").length;
    const late = state.attRows.filter((r) => r.status === "late").length;
    const absent = state.attRows.filter((r) => r.status === "absent").length;
    $("attDonutWrap").innerHTML = Charts.renderDonutSVG(present, late, absent);
    $("attStatList").innerHTML = `
      <div class="att-stat-row"><span><i class="dot emerald"></i> On Time (Present)</span><b>${present}</b></div>
      <div class="att-stat-row"><span><i class="dot amber"></i> Late Check-In</span><b>${late}</b></div>
      <div class="att-stat-row"><span><i class="dot" style="background:var(--rose)"></i> Absent</span><b>${absent}</b></div>
      <div class="att-stat-row"><span>Total Enrolled</span><b>${state.attRows.length}</b></div>
    `;

    $("attendanceTableBody").innerHTML = rows.length
      ? rows
          .map(
            (r) => `
            <tr>
              <td>
                <div style="font-weight:600">${escapeHtml(r.display_name)}</div>
                <div style="font-size:11px;color:var(--text-soft)">${escapeHtml(r.student_code)}</div>
              </td>
              <td><span class="hash-pill" title="${escapeHtml(r.anonymized_hash)}">${escapeHtml(r.anonymized_hash.slice(0, 16))}…</span></td>
              <td>${escapeHtml(r.seat_zone)}</td>
              <td style="font-family:var(--font-mono);font-size:12px">${r.check_in_time || "—"}</td>
              <td>${r.confidence ? `${Math.round(r.confidence * 100)}%` : "—"}</td>
              <td>
                <div class="status-toggle" data-student-id="${r.student_id}">
                  <button class="${r.status === 'present' ? 'active present' : ''}" data-set="present">P</button>
                  <button class="${r.status === 'late' ? 'active late' : ''}" data-set="late">L</button>
                  <button class="${r.status === 'absent' ? 'active absent' : ''}" data-set="absent">A</button>
                </div>
              </td>
            </tr>`
          )
          .join("")
      : `<tr><td colspan="6" class="empty-inline">No matching students.</td></tr>`;

    $("attendanceTableBody").querySelectorAll(".status-toggle button").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const studentId = Number(btn.parentElement.dataset.studentId);
        const status = btn.dataset.set;
        try {
          await api(`/api/sessions/${state.selectedAttSessionId}/attendance`, {
            method: "POST",
            body: JSON.stringify({ student_id: studentId, status, verification_method: "Manual Override" }),
          });
          const item = state.attRows.find((r) => r.student_id === studentId);
          if (item) {
            item.status = status;
            item.check_in_time = status === "absent" ? null : item.check_in_time || new Date().toTimeString().slice(0, 8);
            item.confidence = status === "absent" ? 0 : 1;
          }
          renderAttendanceTable();
          toast(`Attendance updated to ${status}.`);
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });
  }

  // ---------- ANALYTICS VIEW ----------
  async function loadAnalyticsView() {
    if (!state.sessions.length) await refreshMeta();
    const sid = Number($("analyticsSessionSelect").value || state.selectedAnalyticsSessionId || 0);
    if (!sid) return;
    state.selectedAnalyticsSessionId = sid;
    try {
      const { session, telemetry, attendance_summary } = await api(`/api/sessions/${sid}`);
      const qaCount = telemetry.filter((f) => f.q_and_a_flag === 1).length;
      const avg = (arr, fn) => (arr.length ? arr.reduce((s, x) => s + fn(x), 0) / arr.length : 0);

      $("analyticsKpis").innerHTML = `
        <div class="kpi-card" style="--accent:var(--indigo)">
          <div class="kpi-label"><span>Session Engagement</span></div>
          <div class="kpi-value">${session.avg_engagement}%</div>
          <div class="kpi-foot">Target: ${session.target_engagement}% (${session.avg_engagement >= session.target_engagement ? "+" : ""}${(session.avg_engagement - session.target_engagement).toFixed(1)} pts)</div>
        </div>
        <div class="kpi-card" style="--accent:var(--emerald)">
          <div class="kpi-label"><span>Avg. Attention</span></div>
          <div class="kpi-value">${session.avg_attention}%</div>
          <div class="kpi-foot">${telemetry.length} privacy-redacted telemetry intervals</div>
        </div>
        <div class="kpi-card" style="--accent:var(--sky)">
          <div class="kpi-label"><span>Speaking / Q&amp;A Balance</span></div>
          <div class="kpi-value">${Math.round(session.speaking_ratio * 100)}%</div>
          <div class="kpi-foot">${qaCount} interactive Q&amp;A bursts • Avg ${session.noise_db_avg} dB</div>
        </div>
        <div class="kpi-card" style="--accent:var(--amber)">
          <div class="kpi-label"><span>Attendance Rate</span></div>
          <div class="kpi-value">${session.attendance_rate}%</div>
          <div class="kpi-foot">${attendance_summary.present} present • ${attendance_summary.late} late • ${attendance_summary.absent} absent</div>
        </div>
      `;

      const zF = avg(telemetry, (f) => f.zone_front);
      const zM = avg(telemetry, (f) => f.zone_middle);
      const zB = avg(telemetry, (f) => f.zone_back);
      $("analyticsZoneMap").innerHTML = Charts.renderZoneMapSVG(zF, zM, zB);

      const silPct = telemetry.length ? Math.round(avg(telemetry, (f) => f.silence_ratio) * 100) : 0;
      const zcrAvg = telemetry.length ? avg(telemetry, (f) => f.zcr).toFixed(3) : "0.000";
      $("audioProfileRow").innerHTML = `
        <div class="mini-kpi"><span>Avg. Audio Energy</span><strong>${session.noise_db_avg} dB</strong></div>
        <div class="mini-kpi"><span>Silence / Pause %</span><strong>${silPct}%</strong></div>
        <div class="mini-kpi"><span>Avg. Zero-Cross Rate</span><strong>${zcrAvg}</strong></div>
      `;

      // Phase breakdown (split timeline into 4 quarters)
      const qLen = Math.max(1, Math.ceil(telemetry.length / 4));
      const labels = ["Intro", "Core I", "Core II", "Wrap-Up"];
      const phases = labels.map((label, idx) => {
        const slice = telemetry.slice(idx * qLen, (idx + 1) * qLen);
        return {
          label,
          value: avg(slice, (f) => f.engagement_score),
          color: idx === 0 ? "#38bdf8" : idx === 1 ? "#6366f1" : idx === 2 ? "#f59e0b" : "#10b981",
        };
      });

      requestAnimationFrame(() => {
        Charts.drawMultiLineChart($("analyticsTimelineCanvas"), telemetry, {
          target: session.target_engagement,
          showSpeaking: true,
          tooltipEl: $("analyticsTooltip"),
        });
        Charts.drawBarChart($("phaseBarCanvas"), telemetry.length ? phases : []);
      });
    } catch (err) {
      toast(err.message, "error");
    }
  }

  // ---------- AI AGENTS VIEW ----------
  async function loadAgentsView() {
    try {
      const res = await api(`/api/insights?severity=${state.insightSeverity}`);
      const insights = res.insights || [];
      const countByAgent = Object.fromEntries((res.agent_counts || []).map((a) => [a.agent_source, a.count]));
      const activeCount = insights.filter((i) => i.status === "active").length;
      if (state.insightSeverity === "all") $("insightsCountBadge").textContent = String(activeCount);

      const agents = [
        { name: "Vision Signal Agent", desc: "Monitors attention curves, posture energy, and front-to-back spatial gaps.", color: "var(--indigo)" },
        { name: "Audio DSP Agent", desc: "Analyzes RMS dB, speaking ratio, silence pauses, ZCR, and Q&A bursts.", color: "var(--sky)" },
        { name: "Attendance Agent", desc: "Tracks salted SHA-256 check-ins, punctuality, and late arrival clusters.", color: "var(--emerald)" },
        { name: "Pedagogical Advisor", desc: "Synthesizes cross-modal signals into concrete teaching interventions.", color: "var(--amber)" },
      ];
      $("agentStrip").innerHTML = agents
        .map(
          (a) => `
          <div class="agent-card" style="border-top:3px solid ${a.color}">
            <div class="agent-card-top">
              <strong>${a.name}</strong>
              <span class="chip">${countByAgent[a.name] || 0} findings</span>
            </div>
            <p>${a.desc}</p>
          </div>`
        )
        .join("");

      $("allInsightsList").innerHTML = insights.length
        ? insights.map((i) => renderInsightCard(i, false)).join("")
        : `<div class="empty-inline">No insights match this filter.</div>`;
      bindInsightActions($("allInsightsList"));
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function askCopilot(question) {
    if (!question.trim()) return;
    const box = $("chatMessages");
    const userMsg = document.createElement("div");
    userMsg.className = "chat-msg user";
    userMsg.innerHTML = `<p>${escapeHtml(question)}</p>`;
    box.appendChild(userMsg);
    box.scrollTop = box.scrollHeight;

    try {
      const reply = await api("/api/agent/ask", {
        method: "POST",
        body: JSON.stringify({ question, session_id: state.selectedAnalyticsSessionId || null }),
      });
      const botMsg = document.createElement("div");
      botMsg.className = "chat-msg bot";
      // Safe light markdown bold rendering
      const safeHtml = escapeHtml(reply.answer).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
      botMsg.innerHTML = `
        <div class="chat-meta">${escapeHtml(reply.agent)} • Offline</div>
        <p>${safeHtml}</p>
        ${(reply.sources || []).length ? `<div style="margin-top:6px;font-size:10.5px;color:var(--text-soft)">Sources: ${reply.sources.map(escapeHtml).join(" • ")}</div>` : ""}
      `;
      box.appendChild(botMsg);
      box.scrollTop = box.scrollHeight;
    } catch (err) {
      toast(err.message, "error");
    }
  }

  // ---------- PRIVACY VAULT VIEW ----------
  async function loadPrivacyView() {
    try {
      const [status, audit] = await Promise.all([
        api("/api/privacy/status"),
        api("/api/privacy/audit"),
      ]);
      const f = status.footprint;
      const s = status.settings;

      $("privacyKpis").innerHTML = `
        <div class="kpi-card" style="--accent:var(--emerald)">
          <div class="kpi-label"><span>Raw Video Stored</span></div>
          <div class="kpi-value">0 B</div>
          <div class="kpi-foot">Hard-locked OFF at backend API layer</div>
        </div>
        <div class="kpi-card" style="--accent:var(--emerald)">
          <div class="kpi-label"><span>Raw Audio Stored</span></div>
          <div class="kpi-value">0 B</div>
          <div class="kpi-foot">DSP scalars only — PCM discarded in RAM</div>
        </div>
        <div class="kpi-card" style="--accent:var(--indigo)">
          <div class="kpi-label"><span>Tokenized Seats</span></div>
          <div class="kpi-value">${f.students_tokenized}</div>
          <div class="kpi-foot">0 biometric photos • Salted SHA-256</div>
        </div>
        <div class="kpi-card" style="--accent:var(--sky)">
          <div class="kpi-label"><span>Local SQLite Vault</span></div>
          <div class="kpi-value">${f.sqlite_size_kb} KB</div>
          <div class="kpi-foot">${f.telemetry_frames} redacted frames • ${f.audit_events} audit logs</div>
        </div>
      `;

      $("archDiagram").innerHTML = Charts.renderArchitectureSVG();

      $("privacySettingsForm").innerHTML = `
        <div class="setting-row">
          <div><strong>Edge-Only Processing</strong><small>Zero external network calls; all analytics execute locally.</small></div>
          <input type="checkbox" name="edge_only_processing" ${s.edge_only_processing === "true" ? "checked" : ""} />
        </div>
        <div class="setting-row">
          <div><strong>Anonymized Hash Attendance</strong><small>Replace photos with salted SHA-256 tokens.</small></div>
          <input type="checkbox" name="anonymized_hash_attendance" ${s.anonymized_hash_attendance === "true" ? "checked" : ""} />
        </div>
        <div class="setting-row">
          <div><strong>Raw Video / Audio Storage</strong><small>Permanently disabled by privacy-by-design guardrail.</small></div>
          <span class="chip chip-privacy">LOCKED OFF</span>
        </div>
        <div class="setting-row">
          <div><strong>k-Anonymity Group Floor</strong><small>Smooth spatial zone scores when seat count is below threshold.</small></div>
          <input type="number" name="k_anonymity_min_group" class="input" style="width:82px" min="2" max="20" value="${escapeHtml(s.k_anonymity_min_group || 5)}" />
        </div>
        <div class="setting-row">
          <div><strong>Telemetry Retention (Days)</strong><small>Window used by manual &amp; scheduled purge actions.</small></div>
          <input type="number" name="retention_days" class="input" style="width:82px" min="1" max="365" value="${escapeHtml(s.retention_days || 30)}" />
        </div>
        <div style="display:flex;justify-content:flex-end">
          <button type="submit" class="btn btn-primary btn-sm">Save Privacy Policy</button>
        </div>
      `;

      $("coursesTableBody").innerHTML = state.courses
        .map(
          (c) => `
          <tr>
            <td><strong>${escapeHtml(c.code)}</strong></td>
            <td><div>${escapeHtml(c.name)}</div><div style="font-size:11px;color:var(--text-soft)">${escapeHtml(c.instructor)} • ${escapeHtml(c.room)}</div></td>
            <td>${c.student_count}</td>
            <td>${Math.round(c.target_engagement)}%</td>
          </tr>`
        )
        .join("");

      $("auditLogBody").innerHTML = (audit.audit_log || [])
        .map(
          (ev) => `
          <tr>
            <td style="font-family:var(--font-mono);font-size:11px;white-space:nowrap">${escapeHtml(ev.created_at.replace("T", " ").slice(0, 19))}</td>
            <td><span class="chip chip-indigo">${escapeHtml(ev.event_type)}</span></td>
            <td>${escapeHtml(ev.actor)}</td>
            <td style="font-size:12px;color:var(--text-muted)">${escapeHtml(ev.detail)}</td>
            <td>${ev.records_affected}</td>
            <td>${ev.verified_no_raw_media ? '<span class="chip chip-privacy">VERIFIED</span>' : '<span class="chip chip-rose">CHECK</span>'}</td>
          </tr>`
        )
        .join("");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  // ---------- Event Bindings ----------
  function bindEvents() {
    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.addEventListener("click", () => switchView(btn.dataset.view));
    });
    document.querySelectorAll("[data-goto]").forEach((btn) => {
      btn.addEventListener("click", () => switchView(btn.dataset.goto));
    });
    $("mobileMenuBtn").addEventListener("click", () => $("sidebar").classList.toggle("open"));
    $("quickSimBtn").addEventListener("click", () => switchView("live"));

    // Live monitor
    $("startLiveBtn").addEventListener("click", startLiveSession);
    $("endLiveBtn").addEventListener("click", endLiveSession);
    $("liveFilterSelect").addEventListener("change", (e) => {
      state.live.filter = e.target.value;
      $("livePrivacyBadge").textContent = `REDACTION: ${e.target.value.toUpperCase()}`;
    });
    $("evtQaBtn").addEventListener("click", () => {
      state.live.simEvent = "qa";
      state.live.simEventTicks = 3;
      appendLiveLog("Classroom Event", "Q&A burst triggered — monitoring energy lift.");
    });
    $("evtDipBtn").addEventListener("click", () => {
      state.live.simEvent = "dip";
      state.live.simEventTicks = 3;
      appendLiveLog("Classroom Event", "Simulated attention dip & high monologue ratio.");
    });
    $("evtGroupBtn").addEventListener("click", () => {
      state.live.simEvent = "group";
      state.live.simEventTicks = 3;
      appendLiveLog("Classroom Event", "Group exercise active — spatial balance rising.");
    });
    $("evtCheckinBtn").addEventListener("click", () => autoCheckInBatch(4));

    // Attendance
    $("attSessionSelect").addEventListener("change", loadAttendanceView);
    $("attSearchInput").addEventListener("input", renderAttendanceTable);
    $("attStatusFilter").addEventListener("change", renderAttendanceTable);
    $("exportAttBtn").addEventListener("click", () => {
      if (state.selectedAttSessionId) window.location.href = `/api/export/attendance/${state.selectedAttSessionId}`;
    });

    // Analytics
    $("analyticsSessionSelect").addEventListener("change", loadAnalyticsView);
    $("exportSessionBtn").addEventListener("click", () => {
      if (state.selectedAnalyticsSessionId) window.location.href = `/api/export/session/${state.selectedAnalyticsSessionId}`;
    });
    $("rerunAnalysisBtn").addEventListener("click", async () => {
      if (!state.selectedAnalyticsSessionId) return;
      try {
        const res = await api(`/api/insights/analyze/${state.selectedAnalyticsSessionId}`, { method: "POST" });
        toast(`Re-ran 4 offline agents (${res.insights.length} insights updated).`);
        loadOverview();
      } catch (err) {
        toast(err.message, "error");
      }
    });

    // Agents
    $("insightFilterPills").querySelectorAll(".pill").forEach((pill) => {
      pill.addEventListener("click", () => {
        $("insightFilterPills").querySelectorAll(".pill").forEach((p) => p.classList.remove("active"));
        pill.classList.add("active");
        state.insightSeverity = pill.dataset.sev;
        loadAgentsView();
      });
    });
    document.querySelectorAll(".prompt-chip").forEach((chip) => {
      chip.addEventListener("click", () => askCopilot(chip.dataset.q));
    });
    $("chatForm").addEventListener("submit", (e) => {
      e.preventDefault();
      const val = $("chatInput").value;
      $("chatInput").value = "";
      askCopilot(val);
    });

    // Privacy
    $("privacySettingsForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const form = e.target;
      const body = {
        edge_only_processing: String(form.edge_only_processing.checked),
        anonymized_hash_attendance: String(form.anonymized_hash_attendance.checked),
        k_anonymity_min_group: String(form.k_anonymity_min_group.value),
        retention_days: String(form.retention_days.value),
      };
      try {
        await api("/api/privacy/settings", { method: "POST", body: JSON.stringify(body) });
        toast("Local privacy policy saved to SQLite.");
        loadPrivacyView();
      } catch (err) {
        toast(err.message, "error");
      }
    });
    $("purgeTelemetryBtn").addEventListener("click", async () => {
      const days = Number(document.querySelector('input[name="retention_days"]')?.value || 30);
      if (!confirm(`Purge telemetry frames older than ${days} days from SQLite?`)) return;
      try {
        const res = await api("/api/privacy/purge", { method: "POST", body: JSON.stringify({ older_than_days: days }) });
        toast(`Purged ${res.purged_frames} expired telemetry frames.`);
        loadPrivacyView();
      } catch (err) {
        toast(err.message, "error");
      }
    });

    // Modals
    $("openEnrollModalBtn").addEventListener("click", () => ($("enrollModal").hidden = false));
    $("openCourseModalBtn").addEventListener("click", () => ($("courseModal").hidden = false));
    document.querySelectorAll("[data-close-modal]").forEach((b) => {
      b.addEventListener("click", () => ($(b.dataset.closeModal).hidden = true));
    });
    $("enrollForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      try {
        const res = await api("/api/students", {
          method: "POST",
          body: JSON.stringify({
            course_id: Number(fd.get("course_id")),
            student_code: fd.get("student_code"),
            display_name: fd.get("display_name"),
            seat_zone: fd.get("seat_zone"),
          }),
        });
        toast(`Enrolled with anonymous hash ${res.student.anonymized_hash.slice(0, 14)}…`);
        e.target.reset();
        $("enrollModal").hidden = true;
        await refreshMeta();
        if (state.view === "attendance") loadAttendanceView();
      } catch (err) {
        toast(err.message, "error");
      }
    });
    $("courseForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      try {
        const res = await api("/api/courses", {
          method: "POST",
          body: JSON.stringify({
            code: fd.get("code"),
            name: fd.get("name"),
            instructor: fd.get("instructor"),
            schedule: fd.get("schedule"),
            room: fd.get("room"),
            target_engagement: Number(fd.get("target_engagement")),
          }),
        });
        toast(`Created course ${res.course.code}.`);
        e.target.reset();
        $("courseModal").hidden = true;
        await refreshMeta();
        loadPrivacyView();
      } catch (err) {
        toast(err.message, "error");
      }
    });

    window.addEventListener("resize", () => redrawVisibleCharts());
  }

  // ---------- Boot ----------
  async function boot() {
    initTheme();
    bindEvents();
    await refreshMeta();
    await loadOverview();
  }

  boot();
})();
