/* ClassPulse AI — Zero-Dependency Offline Canvas & SVG Charts Library */

const Charts = (() => {
  function themeColors() {
    const isLight = document.documentElement.getAttribute("data-theme") === "light";
    return {
      text: isLight ? "#475569" : "#94a3b8",
      textStrong: isLight ? "#0f172a" : "#eef2ff",
      grid: isLight ? "rgba(15, 23, 42, 0.08)" : "rgba(148, 163, 184, 0.12)",
      surface: isLight ? "#ffffff" : "#111b2e",
      bg: isLight ? "#f8fafc" : "#0e1627",
      indigo: isLight ? "#4f46e5" : "#6366f1",
      emerald: isLight ? "#059669" : "#10b981",
      sky: isLight ? "#0284c7" : "#38bdf8",
      amber: isLight ? "#d97706" : "#f59e0b",
      rose: isLight ? "#e11d48" : "#f43f5e",
    };
  }

  function prepCanvas(canvas) {
    const rect = canvas.getBoundingClientRect();
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = Math.max(120, Math.floor(rect.width));
    const h = Math.max(80, Math.floor(rect.height));
    if (canvas.width !== w * dpr || canvas.height !== h * dpr) {
      canvas.width = w * dpr;
      canvas.height = h * dpr;
    }
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    return { ctx, w, h };
  }

  function drawMultiLineChart(canvas, frames, options = {}) {
    if (!canvas) return;
    const { ctx, w, h } = prepCanvas(canvas);
    const c = themeColors();
    if (!frames || frames.length === 0) {
      ctx.fillStyle = c.text;
      ctx.font = "13px system-ui, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText("No telemetry recorded for this session yet.", w / 2, h / 2);
      return;
    }

    const pad = { top: 16, right: 16, bottom: 28, left: 38 };
    const pw = w - pad.left - pad.right;
    const ph = h - pad.top - pad.bottom;

    const minX = frames[0].minute_mark;
    const maxX = Math.max(minX + 1, frames[frames.length - 1].minute_mark);
    const xOf = (m) => pad.left + ((m - minX) / (maxX - minX)) * pw;
    const yOf = (v) => pad.top + (1 - Math.max(0, Math.min(100, v)) / 100) * ph;

    // Horizontal grid
    ctx.font = "11px system-ui, sans-serif";
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    for (const val of [0, 25, 50, 75, 100]) {
      const y = yOf(val);
      ctx.strokeStyle = c.grid;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(pad.left, y);
      ctx.lineTo(w - pad.right, y);
      ctx.stroke();
      ctx.fillStyle = c.text;
      ctx.fillText(`${val}`, pad.left - 8, y);
    }

    // Q&A highlight bands
    frames.forEach((f, idx) => {
      if (f.q_and_a_flag) {
        const x = xOf(f.minute_mark);
        const nextX = idx < frames.length - 1 ? xOf(frames[idx + 1].minute_mark) : x + 10;
        ctx.fillStyle = "rgba(245, 158, 11, 0.14)";
        ctx.fillRect(x - 4, pad.top, Math.max(10, nextX - x + 4), ph);
      }
    });

    // Optional target dashed line
    if (options.target) {
      const ty = yOf(options.target);
      ctx.save();
      ctx.setLineDash([5, 5]);
      ctx.strokeStyle = c.emerald;
      ctx.globalAlpha = 0.55;
      ctx.beginPath();
      ctx.moveTo(pad.left, ty);
      ctx.lineTo(w - pad.right, ty);
      ctx.stroke();
      ctx.restore();
    }

    const drawSeries = (getter, color, fillAlpha = 0) => {
      ctx.beginPath();
      frames.forEach((f, i) => {
        const x = xOf(f.minute_mark);
        const y = yOf(getter(f));
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.strokeStyle = color;
      ctx.lineWidth = 2.4;
      ctx.lineJoin = "round";
      ctx.lineCap = "round";
      ctx.stroke();

      if (fillAlpha > 0 && frames.length > 1) {
        const grad = ctx.createLinearGradient(0, pad.top, 0, pad.top + ph);
        grad.addColorStop(0, color + Math.round(fillAlpha * 255).toString(16).padStart(2, "0"));
        grad.addColorStop(1, color + "00");
        ctx.lineTo(xOf(frames[frames.length - 1].minute_mark), pad.top + ph);
        ctx.lineTo(xOf(frames[0].minute_mark), pad.top + ph);
        ctx.closePath();
        ctx.fillStyle = grad;
        ctx.fill();
      }
    };

    drawSeries((f) => f.engagement_score, c.indigo, 0.22);
    drawSeries((f) => f.attention_score, c.emerald, 0.08);
    if (options.showSpeaking) {
      drawSeries((f) => f.speaking_ratio * 100, c.sky, 0);
    }

    // X-axis labels
    ctx.fillStyle = c.text;
    ctx.textAlign = "center";
    ctx.textBaseline = "top";
    const step = Math.max(1, Math.floor(frames.length / 7));
    frames.forEach((f, i) => {
      if (i % step === 0 || i === frames.length - 1) {
        ctx.fillText(`${Math.round(f.minute_mark)}m`, xOf(f.minute_mark), pad.top + ph + 8);
      }
    });

    // Attach hover tooltip
    if (options.tooltipEl) {
      const tip = options.tooltipEl;
      canvas.onmousemove = (ev) => {
        const rect = canvas.getBoundingClientRect();
        const mx = ev.clientX - rect.left;
        let best = frames[0];
        let bestDist = Infinity;
        for (const f of frames) {
          const d = Math.abs(xOf(f.minute_mark) - mx);
          if (d < bestDist) {
            bestDist = d;
            best = f;
          }
        }
        tip.hidden = false;
        tip.innerHTML = `
          <div style="font-weight:700;margin-bottom:4px;">Minute ${Math.round(best.minute_mark)} ${best.q_and_a_flag ? '<span style="color:#f59e0b">• Q&amp;A</span>' : ''}</div>
          <div>Engagement: <b style="color:${c.indigo}">${best.engagement_score}%</b></div>
          <div>Attention: <b style="color:${c.emerald}">${best.attention_score}%</b></div>
          <div>Speaking: <b style="color:${c.sky}">${Math.round(best.speaking_ratio * 100)}%</b> (${best.audio_rms_db} dB)</div>
          <div>Zones F/M/B: ${Math.round(best.zone_front)} / ${Math.round(best.zone_middle)} / ${Math.round(best.zone_back)}%</div>
        `;
        const left = Math.min(rect.width - 185, Math.max(8, mx + 12));
        tip.style.left = `${left}px`;
        tip.style.top = `12px`;
      };
      canvas.onmouseleave = () => {
        tip.hidden = true;
      };
    }
  }

  function drawBarChart(canvas, items, options = {}) {
    if (!canvas) return;
    const { ctx, w, h } = prepCanvas(canvas);
    const c = themeColors();
    if (!items || items.length === 0) {
      ctx.fillStyle = c.text;
      ctx.font = "13px system-ui, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText("No data available.", w / 2, h / 2);
      return;
    }

    const pad = { top: 18, right: 14, bottom: 34, left: 34 };
    const pw = w - pad.left - pad.right;
    const ph = h - pad.top - pad.bottom;
    const maxVal = options.maxVal || 100;

    ctx.strokeStyle = c.grid;
    ctx.font = "10.5px system-ui, sans-serif";
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    for (const v of [0, 50, 100]) {
      const y = pad.top + (1 - v / maxVal) * ph;
      ctx.beginPath();
      ctx.moveTo(pad.left, y);
      ctx.lineTo(w - pad.right, y);
      ctx.stroke();
      ctx.fillStyle = c.text;
      ctx.fillText(`${v}`, pad.left - 6, y);
    }

    const slot = pw / items.length;
    const barW = Math.min(44, Math.max(18, slot * 0.56));
    items.forEach((item, i) => {
      const cx = pad.left + slot * i + slot / 2;
      const barH = (Math.max(0, Math.min(maxVal, item.value)) / maxVal) * ph;
      const x = cx - barW / 2;
      const y = pad.top + ph - barH;

      const grad = ctx.createLinearGradient(0, y, 0, pad.top + ph);
      grad.addColorStop(0, item.color || c.indigo);
      grad.addColorStop(1, (item.color || c.indigo) + "66");
      ctx.fillStyle = grad;

      const r = Math.min(7, barW / 3, barH);
      ctx.beginPath();
      ctx.moveTo(x, pad.top + ph);
      ctx.lineTo(x, y + r);
      ctx.quadraticCurveTo(x, y, x + r, y);
      ctx.lineTo(x + barW - r, y);
      ctx.quadraticCurveTo(x + barW, y, x + barW, y + r);
      ctx.lineTo(x + barW, pad.top + ph);
      ctx.closePath();
      ctx.fill();

      // Target marker line
      if (item.target) {
        const ty = pad.top + (1 - item.target / maxVal) * ph;
        ctx.strokeStyle = c.amber;
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.moveTo(x - 4, ty);
        ctx.lineTo(x + barW + 4, ty);
        ctx.stroke();
      }

      ctx.fillStyle = c.textStrong;
      ctx.font = "bold 11px system-ui, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "bottom";
      ctx.fillText(`${Math.round(item.value)}%`, cx, y - 4);

      ctx.fillStyle = c.text;
      ctx.font = "11px system-ui, sans-serif";
      ctx.textBaseline = "top";
      ctx.fillText(item.label, cx, pad.top + ph + 8);
    });
  }

  function drawAudioSpectrum(canvas, bins, isQa = false) {
    if (!canvas) return;
    const { ctx, w, h } = prepCanvas(canvas);
    const c = themeColors();
    const count = bins.length || 24;
    const gap = 3;
    const barW = (w - gap * (count - 1)) / count;
    for (let i = 0; i < count; i++) {
      const val = Math.max(0.05, Math.min(1, bins[i] || 0.08));
      const bh = val * (h - 14);
      const x = i * (barW + gap);
      const y = h - bh - 4;
      ctx.fillStyle = isQa ? c.amber : (i % 3 === 0 ? c.emerald : c.indigo);
      ctx.beginPath();
      ctx.roundRect ? ctx.roundRect(x, y, barW, bh, 3) : ctx.rect(x, y, barW, bh);
      ctx.fill();
    }
  }

  function renderDonutSVG(present, late, absent) {
    const total = Math.max(1, present + late + absent);
    const pctPresent = present / total;
    const pctLate = late / total;
    const pctAbsent = absent / total;
    const r = 56;
    const circ = 2 * Math.PI * r;
    const lenP = pctPresent * circ;
    const lenL = pctLate * circ;
    const lenA = pctAbsent * circ;
    const rate = Math.round(((present + late) / total) * 100);

    return `
      <svg viewBox="0 0 150 150" width="150" height="150">
        <circle cx="75" cy="75" r="${r}" fill="none" stroke="rgba(148,163,184,0.16)" stroke-width="15"/>
        <circle cx="75" cy="75" r="${r}" fill="none" stroke="#10b981" stroke-width="15"
          stroke-dasharray="${lenP} ${circ}" transform="rotate(-90 75 75)" stroke-linecap="butt"/>
        <circle cx="75" cy="75" r="${r}" fill="none" stroke="#f59e0b" stroke-width="15"
          stroke-dasharray="${lenL} ${circ}" stroke-dashoffset="${-lenP}" transform="rotate(-90 75 75)"/>
        <circle cx="75" cy="75" r="${r}" fill="none" stroke="#f43f5e" stroke-width="15"
          stroke-dasharray="${lenA} ${circ}" stroke-dashoffset="${-(lenP + lenL)}" transform="rotate(-90 75 75)"/>
        <text x="75" y="72" text-anchor="middle" fill="currentColor" font-size="24" font-weight="750">${rate}%</text>
        <text x="75" y="92" text-anchor="middle" fill="#94a3b8" font-size="10.5" font-weight="600">PRESENT RATE</text>
      </svg>
    `;
  }

  function renderZoneMapSVG(front, middle, back) {
    const colorOf = (v) => {
      if (v >= 78) return { fill: "rgba(16,185,129,0.22)", stroke: "#10b981", txt: "#10b981" };
      if (v >= 64) return { fill: "rgba(245,158,11,0.22)", stroke: "#f59e0b", txt: "#f59e0b" };
      return { fill: "rgba(244,63,94,0.22)", stroke: "#f43f5e", txt: "#f43f5e" };
    };
    const fC = colorOf(front);
    const mC = colorOf(middle);
    const bC = colorOf(back);

    return `
      <svg viewBox="0 0 360 190" width="100%" style="display:block;">
        <rect x="70" y="6" width="220" height="18" rx="6" fill="rgba(99,102,241,0.2)" stroke="#6366f1" stroke-width="1"/>
        <text x="180" y="18.5" text-anchor="middle" fill="currentColor" font-size="9.5" font-weight="700" letter-spacing="1">INSTRUCTOR PODIUM / BOARD</text>

        <rect x="24" y="34" width="312" height="44" rx="10" fill="${fC.fill}" stroke="${fC.stroke}" stroke-width="1.5"/>
        <text x="42" y="60" fill="currentColor" font-size="12" font-weight="650">Front Zone</text>
        <text x="318" y="61" text-anchor="end" fill="${fC.txt}" font-size="16" font-weight="750">${Math.round(front)}%</text>

        <rect x="24" y="86" width="312" height="44" rx="10" fill="${mC.fill}" stroke="${mC.stroke}" stroke-width="1.5"/>
        <text x="42" y="112" fill="currentColor" font-size="12" font-weight="650">Middle Zone</text>
        <text x="318" y="113" text-anchor="end" fill="${mC.txt}" font-size="16" font-weight="750">${Math.round(middle)}%</text>

        <rect x="24" y="138" width="312" height="44" rx="10" fill="${bC.fill}" stroke="${bC.stroke}" stroke-width="1.5"/>
        <text x="42" y="164" fill="currentColor" font-size="12" font-weight="650">Back Zone</text>
        <text x="318" y="165" text-anchor="end" fill="${bC.txt}" font-size="16" font-weight="750">${Math.round(back)}%</text>
      </svg>
    `;
  }

  function renderArchitectureSVG() {
    const nodes = [
      { x: 14, title: "Edge Capture", sub: "Camera & Mic RAM", color: "#38bdf8" },
      { x: 184, title: "Privacy Filter", sub: "Blur / Edge / No PCM", color: "#10b981" },
      { x: 354, title: "Feature DSP", sub: "Motion, Zones, FFT", color: "#6366f1" },
      { x: 524, title: "Local SQLite", sub: "Salted SHA-256 Vault", color: "#10b981" },
      { x: 694, title: "4 AI Agents", sub: "Reasoning & Insights", color: "#f59e0b" },
      { x: 864, title: "Educator UI", sub: "Offline Dashboard", color: "#6366f1" },
    ];
    let arrows = "";
    for (let i = 0; i < nodes.length - 1; i++) {
      const x1 = nodes[i].x + 148;
      const x2 = nodes[i + 1].x - 2;
      arrows += `<line x1="${x1}" y1="54" x2="${x2}" y2="54" stroke="#64748b" stroke-width="2" marker-end="url(#arr)"/>`;
    }
    const boxes = nodes
      .map(
        (n) => `
        <g>
          <rect x="${n.x}" y="16" width="146" height="76" rx="12" fill="rgba(99,102,241,0.08)" stroke="${n.color}" stroke-width="1.6"/>
          <circle cx="${n.x + 18}" cy="36" r="5" fill="${n.color}"/>
          <text x="${n.x + 30}" y="40" fill="currentColor" font-size="12.5" font-weight="700">${n.title}</text>
          <text x="${n.x + 16}" y="66" fill="#94a3b8" font-size="11">${n.sub}</text>
        </g>`
      )
      .join("");

    return `
      <svg viewBox="0 0 1024 108" width="100%" style="min-width:740px;display:block;">
        <defs>
          <marker id="arr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 0 L 10 5 L 0 10 z" fill="#64748b"/>
          </marker>
        </defs>
        ${arrows}
        ${boxes}
        <text x="512" y="103" text-anchor="middle" fill="#10b981" font-size="10.5" font-weight="700" letter-spacing="0.6">
          AIR-GAPPED LOCALHOST BOUNDARY — ZERO RAW VIDEO • ZERO RAW AUDIO • ZERO CLOUD CALLS
        </text>
      </svg>
    `;
  }

  return {
    drawMultiLineChart,
    drawBarChart,
    drawAudioSpectrum,
    renderDonutSVG,
    renderZoneMapSVG,
    renderArchitectureSVG,
  };
})();
