(() => {
  "use strict";

  const STATIC_CFG = window.__KPL_STATIC__ || null;
  const IS_STATIC = Boolean(STATIC_CFG && STATIC_CFG.enabled);
  const SHOW_REPORTS = !IS_STATIC || Boolean(STATIC_CFG && STATIC_CFG.showReports);

  const PALETTE = [
    "#f59e0b", "#38bdf8", "#10b981", "#f43f5e", "#a78bfa",
    "#fb923c", "#2dd4bf", "#e879f9", "#84cc16", "#60a5fa",
    "#facc15", "#fb7185",
  ];

  const state = {
    activeTab: "standings",
    stages: [],
    currentStageId: "",
    stageDetail: null,
    eloData: null,
    selectedTeams: [],
    eloMode: "date",       // "date" | "event"
    eloYear: "all",        // "all" | "2024" | "2025" | "2026" | "2027"
    matchStatus: "all",
    matchGroup: "all",
    matchQuery: "",
    predBo: 5,
    reports: [],
    activeReportName: "",
    activeReportRaw: "",
    analyzing: false,
  };

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  async function apiGet(url) {
    const res = await fetch(url, { cache: "no-store" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  }

  async function apiPost(url, body) {
    const res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  }

  // ====== 主题与 Tab 导航 ======
  function syncThemeColor(theme) {
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute("content", theme === "dark" ? "#0b101b" : "#f3f6fb");
  }

  function initTheme() {
    const saved = localStorage.getItem("kpl_theme") || "dark";
    document.documentElement.setAttribute("data-theme", saved);
    syncThemeColor(saved);
    $("#btn-theme").textContent = saved === "dark" ? "☀" : "☾";
    $("#btn-theme").addEventListener("click", () => {
      const cur = document.documentElement.getAttribute("data-theme") || "dark";
      const next = cur === "dark" ? "light" : "dark";
      document.documentElement.setAttribute("data-theme", next);
      syncThemeColor(next);
      localStorage.setItem("kpl_theme", next);
      $("#btn-theme").textContent = next === "dark" ? "☀" : "☾";
      if (state.activeTab === "elo") renderEloChart();
    });
  }

  function switchTab(tabName) {
    if (tabName === "reports" && !SHOW_REPORTS) tabName = "standings";
    state.activeTab = tabName;
    $$("#main-tabs .tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tabName));
    $$(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${tabName}`));
    // 仅在积分榜、对阵图、报告中心展示阶段摘要条
    $("#stage-banner").style.display =
      tabName === "standings" || tabName === "bracket" || tabName === "reports" ? "flex" : "none";
    if (tabName === "elo" && state.eloData) {
      requestAnimationFrame(renderEloChart);
    }
    if (tabName === "reports" && SHOW_REPORTS) {
      loadReports();
    }
  }

  // ====== 阶段选择与加载 ======
  async function loadStages() {
    const res = await apiGet(IS_STATIC ? "./data/stages.json" : "/api/stages");
    state.stages = res.stages || [];
    const sel = $("#global-stage-select");
    sel.innerHTML = "";
    const active = state.stages.filter((s) => s.category === "active");
    const hist = state.stages.filter((s) => s.category === "history");

    if (active.length) {
      const og = document.createElement("optgroup");
      og.label = "当前进行中阶段";
      active.forEach((s) => {
        const opt = document.createElement("option");
        opt.value = s.id;
        opt.textContent = `${s.event} · ${s.stage}`;
        og.appendChild(opt);
      });
      sel.appendChild(og);
    }
    if (hist.length) {
      const og = document.createElement("optgroup");
      og.label = "2024–2026 历史归档";
      hist.forEach((s) => {
        const opt = document.createElement("option");
        opt.value = s.id;
        opt.textContent = `${s.event}（${s.done_count}场）`;
        og.appendChild(opt);
      });
      sel.appendChild(og);
    }

    if (!state.currentStageId && state.stages.length) {
      state.currentStageId = state.stages[0].id;
    }
    if (state.currentStageId) sel.value = state.currentStageId;
  }

  async function loadStageDetail(stageId) {
    state.currentStageId = stageId || state.currentStageId;
    let url;
    if (IS_STATIC) {
      const map = (STATIC_CFG && STATIC_CFG.stageMap) || {};
      url = map[state.currentStageId] || Object.values(map)[0];
      if (!url) throw new Error("静态数据中未找到对应阶段");
    } else {
      url = state.currentStageId
        ? `/api/stage-detail?id=${encodeURIComponent(state.currentStageId)}`
        : "/api/stage-detail";
    }
    state.stageDetail = await apiGet(url);
    renderStageBanner();
    renderStandings();
    renderBracketAndMatches();
  }

  function renderStageBanner() {
    const d = state.stageDetail;
    if (!d) return;
    $("#banner-tag").textContent = d.category === "active" ? "进行中" : "历史归档";
    $("#banner-tag").className = d.category === "active" ? "pill pill-gold" : "pill pill-cyan";
    $("#banner-title").textContent = `${d.event} · ${d.stage}`;
    $("#banner-desc").textContent = `${d.stage_title}（数据日期 ${d.data_date || "-"}）`;
    $("#banner-done").textContent = `${d.done_count} 场`;
    $("#banner-rem").textContent = `${d.remaining_count} 场`;
    $("#banner-bo").textContent = `BO${d.best_of}`;
  }

  // ====== 模块 1：实时积分榜 ======
  function promoPillClass(label) {
    if (!label) return "pill-muted";
    if (["S组", "直接晋级", "胜者组", "KPL"].includes(label)) return "pill-gold";
    if (["A组", "留在A组", "SA卡位赛", "败者组", "K甲"].includes(label)) return "pill-cyan";
    if (["B组", "直接淘汰", "淘汰", "AB卡位赛"].includes(label)) return "pill-red";
    return "pill-muted";
  }

  function renderStandings() {
    const d = state.stageDetail;
    const grid = $("#standings-grid");
    if (!d || !d.standings) {
      grid.innerHTML = `<div class="card"><p class="muted-text">暂无积分榜数据</p></div>`;
      return;
    }
    grid.innerHTML = Object.entries(d.standings)
      .map(([group, rows]) => {
        const avgElo = rows.length
          ? (rows.reduce((s, r) => s + r.elo, 0) / rows.length).toFixed(1)
          : "-";
        const trs = rows
          .map((r) => {
            const rkCls = r.rank === 1 ? "rank-num rank-1" : r.rank === 2 ? "rank-num rank-2" : "rank-num";
            const netCls = r.net > 0 ? "pos-val" : r.net < 0 ? "neg-val" : "";
            const netStr = r.net > 0 ? `+${r.net}` : `${r.net}`;
            const wrStr = r.win_rate === null ? "—" : `${r.win_rate.toFixed(1)}%`;
            const tierBadge = r.tier === "K甲" ? `<span class="pill pill-cyan">K甲</span>` : "";
            return `
              <tr>
                <td><span class="${rkCls} mono">${r.rank}</span></td>
                <td>
                  <div class="team-cell">
                    <a href="javascript:void(0)" class="team-link" data-team="${esc(r.team)}" style="color:inherit;text-decoration:none;">${esc(r.team)}</a>
                    ${tierBadge}
                  </div>
                </td>
                <td class="num mono">${r.wins}W-${r.losses}L</td>
                <td class="num mono">${wrStr}</td>
                <td class="num mono ${netCls}">${netStr}</td>
                <td class="num mono"><strong>${r.points}</strong></td>
                <td class="num mono" style="color:var(--gold);font-weight:700;">${r.elo.toFixed(1)}</td>
                <td><span class="pill ${promoPillClass(r.promo)}">${esc(r.promo || "—")}</span></td>
              </tr>`;
          })
          .join("");
        return `
          <div class="card">
            <div class="section-head">
              <h2 class="section-title">${esc(group)}</h2>
              <span class="pill pill-muted mono">均分 ${avgElo}</span>
            </div>
            <div class="table-wrap">
              <table class="data-table">
                <thead>
                  <tr>
                    <th>#</th><th>战队</th><th class="num">战绩</th><th class="num">胜率</th>
                    <th class="num">净胜</th><th class="num">积分</th><th class="num">ELO v4</th><th>状态/去向</th>
                  </tr>
                </thead>
                <tbody>${trs}</tbody>
              </table>
            </div>
          </div>`;
      })
      .join("");

    grid.querySelectorAll(".team-link").forEach((a) => {
      a.addEventListener("click", () => {
        const t = a.dataset.team;
        if (!state.selectedTeams.includes(t)) state.selectedTeams.push(t);
        renderTeamPills();
        switchTab("elo");
      });
    });
  }

  // ====== 模块 2：多战队 ELO 折线对比 ======
  async function loadEloHistory() {
    state.eloData = await apiGet(IS_STATIC ? "./data/elo-history.json" : "/api/elo-history");
    if (!state.selectedTeams.length) {
      const def = state.eloData.presets["当前 Top 5"] || state.eloData.teams.slice(0, 5).map((t) => t.name);
      state.selectedTeams = [...def];
    }
    renderEloPresets();
    renderTeamPills();
    populatePredictorSelects();
    if (state.activeTab === "elo") renderEloChart();
  }

  function teamColor(name) {
    const idx = state.selectedTeams.indexOf(name);
    return idx >= 0 ? PALETTE[idx % PALETTE.length] : "#64748b";
  }

  function renderEloPresets() {
    const box = $("#elo-presets");
    if (!state.eloData) return;
    box.innerHTML = Object.entries(state.eloData.presets)
      .map(([label]) => `<button class="preset-btn" data-preset="${esc(label)}">${esc(label)}</button>`)
      .join("");
    box.querySelectorAll(".preset-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const list = state.eloData.presets[btn.dataset.preset] || [];
        state.selectedTeams = [...list];
        renderTeamPills();
        renderEloChart();
      });
    });
  }

  function renderTeamPills() {
    if (!state.eloData) return;
    const q = ($("#team-search").value || "").trim().toLowerCase();
    const box = $("#team-pills");
    // 优先展示 KPL 和 K甲，搜关键字时展示全部赛道
    const teams = state.eloData.teams.filter((t) => {
      if (q) return t.name.toLowerCase().includes(q);
      return t.tier === "KPL" || t.tier === "K甲" || state.selectedTeams.includes(t.name);
    });

    box.innerHTML = teams
      .map((t) => {
        const sel = state.selectedTeams.includes(t.name);
        const col = sel ? teamColor(t.name) : "var(--border-strong)";
        const style = sel ? `border-color:${col};` : "";
        return `
          <button class="team-pill ${sel ? "selected" : ""}" data-team="${esc(t.name)}" style="${style}">
            <span class="team-dot" style="background:${col};"></span>
            <span>${esc(t.name)}</span>
            <span class="mono" style="opacity:0.75;">${t.elo.toFixed(0)}</span>
          </button>`;
      })
      .join("");

    box.querySelectorAll(".team-pill").forEach((btn) => {
      btn.addEventListener("click", () => {
        const name = btn.dataset.team;
        if (state.selectedTeams.includes(name)) {
          state.selectedTeams = state.selectedTeams.filter((x) => x !== name);
        } else {
          if (state.selectedTeams.length >= 12) state.selectedTeams.shift();
          state.selectedTeams.push(name);
        }
        renderTeamPills();
        renderEloChart();
      });
    });
  }

  function parseDateMs(s) {
    if (!s) return NaN;
    const t = Date.parse(s + "T00:00:00Z");
    return Number.isFinite(t) ? t : NaN;
  }

  function renderEloChart() {
    const svg = $("#elo-svg");
    const legend = $("#elo-legend");
    const meta = $("#elo-meta");
    const readout = $("#elo-hover-readout");
    if (!state.eloData) return;

    const selected = state.selectedTeams;
    meta.textContent = `总计 ${state.eloData.total_matches} 场 · 换届 λ=${state.eloData.event_decay} · ρ=${state.eloData.series_rho}`;

    if (!selected.length) {
      legend.innerHTML = `<span class="muted-text">请在上方勾选至少 1 支战队查看 ELO 折线</span>`;
      svg.innerHTML = "";
      return;
    }

    const teamMap = new Map(state.eloData.teams.map((t) => [t.name, t]));
    legend.innerHTML = selected
      .map((name) => {
        const tm = teamMap.get(name);
        const col = teamColor(name);
        return `<span class="legend-item"><span class="team-dot" style="background:${col};"></span>${esc(name)} <span class="mono" style="color:${col};">${tm ? tm.elo.toFixed(1) : ""}</span></span>`;
      })
      .join("");

    const isMobile = window.innerWidth <= 768;
    const width = Math.max(svg.clientWidth || (isMobile ? 340 : 920), isMobile ? 310 : 640);
    const height = isMobile ? 290 : 400;
    const pad = isMobile
      ? { top: 18, right: 14, bottom: 30, left: 42 }
      : { top: 24, right: 24, bottom: 34, left: 52 };
    const plotW = width - pad.left - pad.right;
    const plotH = height - pad.top - pad.bottom;
    svg.setAttribute("viewBox", `0 0 ${width} ${height}`);

    if (state.eloMode === "event") {
      drawEventModeChart(svg, readout, selected, width, height, pad, plotW, plotH);
    } else {
      drawDateModeChart(svg, readout, selected, width, height, pad, plotW, plotH);
    }
  }

  function drawEventModeChart(svg, readout, selected, width, height, pad, plotW, plotH) {
    const events = state.eloData.events.filter(
      (ev) => state.eloYear === "all" || ev.key.startsWith(state.eloYear + ":")
    );
    if (!events.length) {
      svg.innerHTML = "";
      return;
    }
    const snaps = state.eloData.event_snapshots;
    const allVals = [1500];
    selected.forEach((t) => {
      events.forEach((ev) => {
        const v = snaps[ev.key]?.[t];
        if (v !== undefined) allVals.push(v);
      });
    });

    const yMin = Math.floor((Math.min(...allVals) - 25) / 50) * 50;
    const yMax = Math.ceil((Math.max(...allVals) + 25) / 50) * 50;
    const xScale = (i) => pad.left + (events.length <= 1 ? plotW / 2 : (i / (events.length - 1)) * plotW);
    const yScale = (v) => pad.top + ((yMax - v) / (yMax - yMin)) * plotH;

    let grid = buildYGrid(yMin, yMax, yScale, pad, width);
    const xLabelStep = width < 440 && events.length > 6 ? 2 : 1;
    events.forEach((ev, i) => {
      const x = xScale(i);
      grid += `<line x1="${x}" y1="${pad.top}" x2="${x}" y2="${height - pad.bottom}" stroke="var(--border)" stroke-width="0.8" stroke-dasharray="2 3" opacity="0.55" />`;
      if (i % xLabelStep === 0 || i === events.length - 1) {
        grid += `<text x="${x}" y="${height - 10}" text-anchor="middle" font-size="${width < 440 ? 10 : 12}" fill="var(--text-muted)">${esc(ev.label)}</text>`;
      }
    });

    let paths = "";
    selected.forEach((t) => {
      const col = teamColor(t);
      const pts = [];
      events.forEach((ev, i) => {
        const v = snaps[ev.key]?.[t];
        if (v !== undefined) pts.push([xScale(i), yScale(v), v]);
      });
      if (!pts.length) return;
      const d = pts.map((p, k) => `${k === 0 ? "M" : "L"}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" ");
      paths += `<path d="${d}" fill="none" stroke="${col}" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round" />`;
      pts.forEach((p) => {
        paths += `<circle cx="${p[0].toFixed(1)}" cy="${p[1].toFixed(1)}" r="3.6" fill="${col}" stroke="var(--card)" stroke-width="1.4" />`;
      });
    });

    svg.innerHTML = `
      ${grid}
      ${paths}
      <line id="elo-cross" x1="0" y1="${pad.top}" x2="0" y2="${height - pad.bottom}" stroke="var(--text)" stroke-width="1" stroke-dasharray="3 3" opacity="0" />
      <rect id="elo-hit" x="${pad.left}" y="${pad.top}" width="${plotW}" height="${plotH}" fill="transparent" style="cursor:crosshair;" />
    `;

    const hit = $("#elo-hit");
    const cross = $("#elo-cross");
    const handleClientX = (clientX) => {
      const rect = svg.getBoundingClientRect();
      const mx = (clientX - rect.left) * (width / rect.width);
      let bestI = 0, bestD = Infinity;
      events.forEach((_, i) => {
        const dist = Math.abs(xScale(i) - mx);
        if (dist < bestD) { bestD = dist; bestI = i; }
      });
      const ev = events[bestI];
      cross.setAttribute("x1", xScale(bestI));
      cross.setAttribute("x2", xScale(bestI));
      cross.setAttribute("opacity", "0.55");
      const items = selected
        .map((t) => ({ t, v: snaps[ev.key]?.[t] }))
        .filter((x) => x.v !== undefined)
        .sort((a, b) => b.v - a.v)
        .map((x) => `<span style="color:${teamColor(x.t)};font-weight:700;">${esc(x.t)} <span class="mono">${x.v.toFixed(1)}</span></span>`)
        .join(" · ");
      readout.innerHTML = `<strong class="mono">[${esc(ev.label)}]</strong> ${items || "该届暂无数据"}`;
    };
    const handleMouse = (evt) => handleClientX(evt.clientX);
    const handleTouch = (evt) => {
      if (evt.touches && evt.touches.length) handleClientX(evt.touches[0].clientX);
    };
    hit.addEventListener("mousemove", handleMouse);
    hit.addEventListener("click", handleMouse);
    hit.addEventListener("touchstart", handleTouch, { passive: true });
    hit.addEventListener("touchmove", handleTouch, { passive: true });
    hit.addEventListener("mouseleave", () => cross.setAttribute("opacity", "0"));
  }

  function drawDateModeChart(svg, readout, selected, width, height, pad, plotW, plotH) {
    const filteredSeries = new Map();
    const allDates = [];
    const allVals = [1500];

    selected.forEach((t) => {
      const raw = state.eloData.series[t] || [];
      const pts = raw
        .filter((p) => {
          if (state.eloYear === "all") return true;
          return p.event.startsWith(state.eloYear + ":") || (p.date && p.date.startsWith(state.eloYear));
        })
        .map((p) => ({ ...p, ms: parseDateMs(p.date) }))
        .filter((p) => Number.isFinite(p.ms));
      filteredSeries.set(t, pts);
      pts.forEach((p) => {
        allDates.push(p.ms);
        allVals.push(p.elo);
      });
    });

    if (!allDates.length) {
      svg.innerHTML = "";
      readout.textContent = "当前年份区间内暂无已选战队的比赛记录";
      return;
    }

    const minMs = Math.min(...allDates);
    const maxMs = Math.max(...allDates);
    const spanMs = Math.max(maxMs - minMs, 86400000);
    const yMin = Math.floor((Math.min(...allVals) - 25) / 50) * 50;
    const yMax = Math.ceil((Math.max(...allVals) + 25) / 50) * 50;

    const xScale = (ms) => pad.left + ((ms - minMs) / spanMs) * plotW;
    const yScale = (v) => pad.top + ((yMax - v) / (yMax - yMin)) * plotH;

    let grid = buildYGrid(yMin, yMax, yScale, pad, width);

    // 赛事日期竖线与底部年份/届次刻度（窄屏自动抽稀避免文字重叠）
    let lastLabelX = -Infinity;
    const minLabelGap = width < 440 ? 44 : 36;
    state.eloData.events.forEach((ev) => {
      const ms = parseDateMs(ev.date);
      if (!Number.isFinite(ms) || ms < minMs || ms > maxMs) return;
      const x = xScale(ms);
      grid += `<line x1="${x.toFixed(1)}" y1="${pad.top}" x2="${x.toFixed(1)}" y2="${height - pad.bottom}" stroke="var(--border)" stroke-width="0.8" stroke-dasharray="3 3" opacity="0.55" />`;
      if (x - lastLabelX >= minLabelGap) {
        grid += `<text x="${x.toFixed(1)}" y="${height - 10}" text-anchor="middle" font-size="${width < 440 ? 9.5 : 11}" fill="var(--text-muted)">${esc(ev.label)}</text>`;
        lastLabelX = x;
      }
    });

    let paths = "";
    let decayMarks = "";
    selected.forEach((t) => {
      const col = teamColor(t);
      const pts = filteredSeries.get(t) || [];
      if (!pts.length) return;
      const d = pts.map((p, k) => `${k === 0 ? "M" : "L"}${xScale(p.ms).toFixed(1)},${yScale(p.elo).toFixed(1)}`).join(" ");
      paths += `<path d="${d}" fill="none" stroke="${col}" stroke-width="2.1" stroke-linejoin="round" stroke-linecap="round" opacity="0.92" />`;
      const last = pts[pts.length - 1];
      paths += `<circle cx="${xScale(last.ms).toFixed(1)}" cy="${yScale(last.elo).toFixed(1)}" r="3.8" fill="${col}" stroke="var(--card)" stroke-width="1.5" />`;
      if (selected.length <= 4) {
        pts.forEach((p) => {
          if (p.type === "decay") {
            const cx = xScale(p.ms), cy = yScale(p.elo);
            decayMarks += `<polygon points="${cx},${cy - 4} ${cx + 4},${cy} ${cx},${cy + 4} ${cx - 4},${cy}" fill="var(--bg)" stroke="${col}" stroke-width="1.4" />`;
          }
        });
      }
    });

    svg.innerHTML = `
      ${grid}
      ${paths}
      ${decayMarks}
      <line id="elo-cross" x1="0" y1="${pad.top}" x2="0" y2="${height - pad.bottom}" stroke="var(--text)" stroke-width="1" stroke-dasharray="3 3" opacity="0" />
      <g id="elo-active-dots"></g>
      <rect id="elo-hit" x="${pad.left}" y="${pad.top}" width="${plotW}" height="${plotH}" fill="transparent" style="cursor:crosshair;" />
    `;

    const hit = $("#elo-hit");
    const cross = $("#elo-cross");
    const dotsG = $("#elo-active-dots");
    const handleClientX = (clientX) => {
      const rect = svg.getBoundingClientRect();
      const mx = Math.max(pad.left, Math.min(width - pad.right, (clientX - rect.left) * (width / rect.width)));
      const targetMs = minMs + ((mx - pad.left) / plotW) * spanMs;
      cross.setAttribute("x1", mx);
      cross.setAttribute("x2", mx);
      cross.setAttribute("opacity", "0.55");

      const dateStr = new Date(targetMs).toISOString().slice(0, 10);
      const snapItems = [];
      let dotsHtml = "";

      selected.forEach((t) => {
        const pts = filteredSeries.get(t) || [];
        if (!pts.length) return;
        // 找到距离 targetMs 最近的节点（优先不晚于 targetMs）
        let chosen = pts[0];
        for (let i = 0; i < pts.length; i++) {
          if (pts[i].ms <= targetMs) chosen = pts[i];
          else break;
        }
        const col = teamColor(t);
        dotsHtml += `<circle cx="${xScale(chosen.ms).toFixed(1)}" cy="${yScale(chosen.elo).toFixed(1)}" r="4.5" fill="${col}" stroke="var(--bg)" stroke-width="1.8" />`;
        snapItems.push({ t, chosen, col });
      });
      dotsG.innerHTML = dotsHtml;
      snapItems.sort((a, b) => b.chosen.elo - a.chosen.elo);

      if (snapItems.length === 1) {
        const { t, chosen, col } = snapItems[0];
        const sign = chosen.delta > 0 ? "+" : "";
        const info = chosen.type === "match"
          ? `${chosen.win ? "胜" : "负"} ${esc(chosen.opp)} ${esc(chosen.score)} (${sign}${chosen.delta.toFixed(1)})`
          : `${esc(chosen.opp)} (${sign}${chosen.delta.toFixed(1)})`;
        readout.innerHTML = `<strong class="mono">${esc(chosen.date)}</strong> <span style="color:${col};font-weight:700;">${esc(t)}</span> <strong class="mono">${chosen.elo.toFixed(1)}</strong> · ${info}`;
      } else {
        const listHtml = snapItems
          .map(({ t, chosen, col }) => `<span style="color:${col};font-weight:700;">${esc(t)} <span class="mono">${chosen.elo.toFixed(1)}</span></span>`)
          .join(" · ");
        readout.innerHTML = `<strong class="mono">${dateStr}</strong> ${listHtml}`;
      }
    };
    const handleMouse = (evt) => handleClientX(evt.clientX);
    const handleTouch = (evt) => {
      if (evt.touches && evt.touches.length) handleClientX(evt.touches[0].clientX);
    };
    hit.addEventListener("mousemove", handleMouse);
    hit.addEventListener("click", handleMouse);
    hit.addEventListener("touchstart", handleTouch, { passive: true });
    hit.addEventListener("touchmove", handleTouch, { passive: true });
    hit.addEventListener("mouseleave", () => {
      cross.setAttribute("opacity", "0");
      dotsG.innerHTML = "";
    });
  }

  function buildYGrid(yMin, yMax, yScale, pad, width) {
    let out = "";
    for (let v = Math.ceil(yMin / 50) * 50; v <= yMax; v += 50) {
      const y = yScale(v);
      const isBase = v === 1500;
      out += `<line x1="${pad.left}" y1="${y.toFixed(1)}" x2="${width - pad.right}" y2="${y.toFixed(1)}"
                    stroke="${isBase ? "var(--gold)" : "var(--border)"}"
                    stroke-width="${isBase ? 1.2 : 0.75}"
                    stroke-dasharray="${isBase ? "5 4" : "2 3"}"
                    opacity="${isBase ? 0.75 : 0.55}" />`;
      if (v % 100 === 0 || isBase) {
        out += `<text x="${pad.left - 8}" y="${(y + 4).toFixed(1)}" text-anchor="end" font-size="11.5"
                      fill="${isBase ? "var(--gold)" : "var(--text-muted)"}"
                      font-family="Consolas, ui-monospace, monospace">${v}</text>`;
      }
    }
    return out;
  }

  // ====== 模块 3：对阵图（交手矩阵 / 淘汰赛 Bracket）+ 赛程列表 ======
  function renderBracketAndMatches() {
    const d = state.stageDetail;
    const area = $("#bracket-visual-area");
    if (!d) return;

    // 1. 可视化区：淘汰赛 Bracket 优先，否则展示常规赛交手矩阵
    if (d.bracket && d.bracket.columns && d.bracket.columns.length) {
      const colsHtml = d.bracket.columns
        .map((col) => {
          const cards = col.matches
            .map((m) => {
              const w1 = m.winner && m.winner === m.t1;
              const w2 = m.winner && m.winner === m.t2;
              const scores = m.score ? m.score.split(":") : ["-", "-"];
              const sub = m.status === "done"
                ? `<span>${esc(m.date || "已完赛")}</span><span>BO${m.bo}</span>`
                : `<span>${esc(m.date || "待定")}</span><span>${m.p1 !== null ? `预测 ${m.p1}% · ${esc(m.best_score)}` : `BO${m.bo}`}</span>`;
              return `
                <div class="bracket-match" data-ta="${esc(m.t1)}" data-tb="${esc(m.t2)}" data-bo="${m.bo}">
                  <div class="bm-head mono">${sub}</div>
                  <div class="bm-row ${w1 ? "winner" : ""}"><span>${esc(m.t1)}</span><span class="bm-score mono">${scores[0]}</span></div>
                  <div class="bm-row ${w2 ? "winner" : ""}"><span>${esc(m.t2)}</span><span class="bm-score mono">${scores[1]}</span></div>
                </div>`;
            })
            .join("");
          return `<div class="bracket-col"><div class="bracket-col-title">${esc(col.name)}</div>${cards}</div>`;
        })
        .join("");
      area.innerHTML = `<div class="card" style="margin-bottom:16px;"><div class="section-head"><h2 class="section-title">淘汰赛对阵图（Bracket）</h2><span class="muted-text">点击任意对阵卡片可跳转比分预测</span></div><div class="bracket-board">${colsHtml}</div></div>`;
    } else if (d.matrices && Object.keys(d.matrices).length) {
      const matsHtml = Object.entries(d.matrices)
        .map(([grp, mat]) => {
          const ts = mat.teams;
          const head = `<tr><th>${esc(grp)}</th>${ts.map((t) => `<th title="${esc(t)}">${esc(shortName(t))}</th>`).join("")}</tr>`;
          const body = ts
            .map((t1) => {
              const tds = ts
                .map((t2) => {
                  if (t1 === t2) return `<td class="matrix-diag">—</td>`;
                  const cell = mat.cells[`${t1}|${t2}`];
                  if (!cell) return `<td></td>`;
                  if (cell.status === "done") {
                    return `<td class="${cell.win ? "matrix-win" : "matrix-loss"} mono" title="${esc(cell.date)} ${esc(t1)} ${esc(cell.score)} ${esc(t2)}">${esc(cell.score)}</td>`;
                  }
                  return `<td class="matrix-pend mono" data-ta="${esc(t1)}" data-tb="${esc(t2)}" data-bo="${d.best_of}" title="点击预测 ${esc(t1)} vs ${esc(t2)}"><span class="m-prob">${cell.prob.toFixed(0)}%</span><span class="m-best">${esc(cell.best)}</span></td>`;
                })
                .join("");
              return `<tr><th title="${esc(t1)}">${esc(shortName(t1))}</th>${tds}</tr>`;
            })
            .join("");
          return `
            <div class="card">
              <div class="section-head">
                <h2 class="section-title">${esc(grp)} 交手矩阵（行视角 · BO${d.best_of}）</h2>
                <span class="muted-text">绿/红=已完赛比分 · 灰=预测胜率（点击直达预测器）</span>
              </div>
              <div class="table-wrap"><table class="matrix-table"><thead>${head}</thead><tbody>${body}</tbody></table></div>
            </div>`;
        })
        .join("");
      area.innerHTML = `<div class="matrices-grid">${matsHtml}</div>`;
    } else {
      area.innerHTML = "";
    }

    // 绑定点击跳转预测器
    area.querySelectorAll("[data-ta][data-tb]").forEach((el) => {
      el.addEventListener("click", () => jumpToPredictor(el.dataset.ta, el.dataset.tb, Number(el.dataset.bo || 5)));
    });

    // 2. 更新组别下拉选项 & 渲染赛程列表
    const grpSel = $("#match-group-filter");
    const groups = Array.from(new Set((d.matches || []).map((m) => m.group).filter(Boolean)));
    grpSel.innerHTML = `<option value="all">全部组别 (${d.matches.length})</option>` +
      groups.map((g) => `<option value="${esc(g)}">${esc(g)}</option>`).join("");
    state.matchGroup = "all";
    renderMatchesList();
  }

  function shortName(name) {
    return name
      .replace(/^(北京|上海|广州|深圳|重庆|成都|杭州|武汉|南京|南通|济南|西安|长沙|佛山|常山|桐乡|九江|无锡|郑州)/, "")
      .replace(/超玩会$/, "")
      .slice(0, 6);
  }

  function renderMatchesList() {
    const d = state.stageDetail;
    const list = $("#matches-list");
    if (!d) return;
    const q = (state.matchQuery || "").trim().toLowerCase();
    const filtered = (d.matches || []).filter((m) => {
      if (state.matchStatus !== "all" && m.status !== state.matchStatus) return false;
      if (state.matchGroup !== "all" && m.group !== state.matchGroup) return false;
      if (q && !(m.t1.toLowerCase().includes(q) || m.t2.toLowerCase().includes(q))) return false;
      return true;
    });

    if (!filtered.length) {
      list.innerHTML = `<p class="muted-text">没有符合条件的比赛记录。</p>`;
      return;
    }

    list.innerHTML = filtered
      .map((m) => {
        const w1 = m.winner && m.winner === m.t1;
        const w2 = m.winner && m.winner === m.t2;
        const center = m.status === "done"
          ? `<span class="match-center mono">${esc(m.score)}</span>`
          : `<span class="match-center" style="color:var(--cyan);">VS</span>`;
        const sub = m.status === "done"
          ? `<span>已完赛</span><span>${esc(m.date)} ${esc(m.time)}</span>`
          : `<span>${m.p1 !== null ? `预测 ${m.p1.toFixed(1)}% vs ${(100 - m.p1).toFixed(1)}%` : "对手待定"}</span><span class="mono">${m.best_score ? `最可能 ${esc(m.best_score)}` : ""}</span>`;
        return `
          <div class="match-item" data-ta="${esc(m.t1)}" data-tb="${esc(m.t2)}" data-bo="${d.best_of}">
            <div class="match-meta"><span>${esc(m.group || d.stage)}</span><span class="mono">${esc(m.date || "赛程待定")}</span></div>
            <div class="match-vs">
              <span class="${w1 ? "win-name" : ""}">${esc(m.t1)}</span>
              ${center}
              <span class="right ${w2 ? "win-name" : ""}">${esc(m.t2)}</span>
            </div>
            <div class="match-sub">${sub}</div>
          </div>`;
      })
      .join("");

    list.querySelectorAll(".match-item").forEach((el) => {
      el.addEventListener("click", () => {
        const ta = el.dataset.ta, tb = el.dataset.tb;
        if (ta && tb && !ta.includes("待定") && !tb.includes("待定")) {
          jumpToPredictor(ta, tb, Number(el.dataset.bo || 5));
        }
      });
    });
  }

  // ====== 模块 4：自定义两队比分预测 ======
  function populatePredictorSelects() {
    if (!state.eloData) return;
    const teams = state.eloData.teams;
    const opts = teams
      .map((t) => `<option value="${esc(t.name)}">${esc(t.name)} (${t.elo.toFixed(1)} · ${esc(t.tier)})</option>`)
      .join("");
    const selA = $("#pred-team-a");
    const selB = $("#pred-team-b");
    const prevA = selA.value;
    const prevB = selB.value;
    selA.innerHTML = opts;
    selB.innerHTML = opts;
    selA.value = prevA && teams.some((t) => t.name === prevA) ? prevA : (teams[0]?.name || "");
    selB.value = prevB && teams.some((t) => t.name === prevB) ? prevB : (teams[1]?.name || "");
    runPredict();
  }

  function jumpToPredictor(ta, tb, bo = 5) {
    if (!ta || !tb || ta === tb || ta.includes("待定") || tb.includes("待定")) return;
    $("#pred-team-a").value = ta;
    $("#pred-team-b").value = tb;
    state.predBo = [1, 3, 5, 7, 9].includes(bo) ? bo : 5;
    $$("#pred-bo-group .seg").forEach((b) => b.classList.toggle("active", Number(b.dataset.bo) === state.predBo));
    switchTab("predictor");
    runPredict();
  }

  // ====== 静态模式同口径预测器（与 elo_engine.py / predictor.py 数学等价） ======
  function lgamma(z) {
    // Lanczos 近似（g=7, n=9），正实数精度 < 1e-13
    const p = [
      0.99999999999980993, 676.5203681218851, -1259.1392167224028,
      771.32342877765313, -176.61502916214059, 12.507343278686905,
      -0.13857109526572012, 9.9843695780195716e-6, 1.5056327351493116e-7,
    ];
    if (z < 0.5) {
      return Math.log(Math.PI / Math.sin(Math.PI * z)) - lgamma(1 - z);
    }
    z -= 1;
    let x = p[0];
    for (let i = 1; i < p.length; i++) x += p[i] / (z + i);
    const t = z + 7.5;
    return 0.5 * Math.log(2 * Math.PI) + (z + 0.5) * Math.log(t) - t + Math.log(x);
  }

  function logBeta(a, b) {
    return lgamma(a) + lgamma(b) - lgamma(a + b);
  }

  function predictSeriesLocal(teamA, teamB, bestOf) {
    const teamMap = new Map((state.eloData?.teams || []).map((t) => [t.name, t]));
    const infoA = teamMap.get(teamA);
    const infoB = teamMap.get(teamB);
    const ea = infoA ? infoA.elo : 1500.0;
    const eb = infoB ? infoB.elo : 1500.0;
    const rho = state.eloData?.series_rho ?? 0.05;
    const nWin = Math.floor((bestOf + 1) / 2);
    const qRaw = 1.0 / (1.0 + Math.pow(10.0, (eb - ea) / 400.0));
    const q = Math.min(Math.max(qRaw, 1e-9), 1.0 - 1e-9);

    let aProbs = [];
    let bProbs = [];
    if (nWin === 1) {
      aProbs = [q];
      bProbs = [1.0 - q];
    } else if (rho <= 1e-9) {
      for (let k = 0; k < nWin; k++) {
        const logC = lgamma(nWin + k) - lgamma(nWin) - lgamma(k + 1);
        aProbs.push(Math.exp(logC + nWin * Math.log(q) + k * Math.log(1 - q)));
        bProbs.push(Math.exp(logC + nWin * Math.log(1 - q) + k * Math.log(q)));
      }
    } else {
      const m = (1.0 - rho) / rho;
      const alpha = q * m;
      const beta = (1.0 - q) * m;
      const logB0 = logBeta(alpha, beta);
      for (let k = 0; k < nWin; k++) {
        const logC = lgamma(nWin + k) - lgamma(nWin) - lgamma(k + 1);
        aProbs.push(Math.exp(logC + logBeta(alpha + nWin, beta + k) - logB0));
        bProbs.push(Math.exp(logC + logBeta(alpha + k, beta + nWin) - logB0));
      }
    }

    const outcomes = [];
    let pA = 0;
    let best = null;
    for (let k = 0; k < nWin; k++) {
      const prob = aProbs[k];
      pA += prob;
      const item = { winner: teamA, winner_side: "a", score: `${nWin}:${k}`, prob: Math.round(prob * 10000) / 100, _raw: prob };
      outcomes.push(item);
      if (!best || prob > best._raw) best = item;
    }
    for (let k = 0; k < nWin; k++) {
      const prob = bProbs[k];
      const item = { winner: teamB, winner_side: "b", score: `${k}:${nWin}`, prob: Math.round(prob * 10000) / 100, _raw: prob };
      outcomes.push(item);
      if (!best || prob > best._raw) best = item;
    }

    return {
      team_a: teamA,
      team_b: teamB,
      elo_a: Math.round(ea * 10) / 10,
      elo_b: Math.round(eb * 10) / 10,
      tier_a: infoA?.tier || "KPL",
      tier_b: infoB?.tier || "KPL",
      best_of: bestOf,
      rho,
      map_prob_a: Math.round(qRaw * 10000) / 100,
      map_prob_b: Math.round((1.0 - qRaw) * 10000) / 100,
      series_prob_a: Math.round(pA * 10000) / 100,
      series_prob_b: Math.round((1.0 - pA) * 10000) / 100,
      best_label: best.score,
      best_winner: best.winner,
      best_prob: best.prob,
      outcomes,
    };
  }

  async function runPredict() {
    const ta = $("#pred-team-a").value;
    const tb = $("#pred-team-b").value;
    const box = $("#pred-result");
    if (!ta || !tb || ta === tb) {
      box.innerHTML = `<p class="muted-text">请选择两支不同的战队进行对阵预测。</p>`;
      return;
    }
    try {
      const r = IS_STATIC
        ? predictSeriesLocal(ta, tb, state.predBo)
        : await apiGet(`/api/predict?team_a=${encodeURIComponent(ta)}&team_b=${encodeURIComponent(tb)}&bo=${state.predBo}`);
      $("#pred-elo-a").textContent = `Map-ELO ${r.elo_a.toFixed(1)} · ${r.tier_a}`;
      $("#pred-elo-b").textContent = `Map-ELO ${r.elo_b.toFixed(1)} · ${r.tier_b}`;

      const outsA = r.outcomes.filter((o) => o.winner_side === "a");
      const outsB = r.outcomes.filter((o) => o.winner_side === "b");
      const maxP = Math.max(...r.outcomes.map((o) => o.prob), 1);

      const renderSide = (title, list, barCls) => `
        <div>
          <h3 style="margin:0 0 10px;font-size:13.5px;">${esc(title)}</h3>
          ${list
            .map(
              (o) => `
            <div class="outcome-row mono">
              <strong>${esc(o.score)}</strong>
              <div class="bar-track"><div class="${barCls}" style="width:${(o.prob / maxP) * 100}%;"></div></div>
              <span style="text-align:right;">${o.prob.toFixed(1)}%</span>
            </div>`
            )
            .join("")}
        </div>`;

      box.innerHTML = `
        <div class="prob-bar-wrap">
          <div class="prob-labels">
            <span style="color:var(--gold);">${esc(r.team_a)} <span class="mono">${r.series_prob_a.toFixed(1)}%</span></span>
            <span style="color:var(--cyan);"><span class="mono">${r.series_prob_b.toFixed(1)}%</span> ${esc(r.team_b)}</span>
          </div>
          <div class="prob-bar">
            <div class="prob-a" style="width:${r.series_prob_a}%;"></div>
            <div class="prob-b" style="width:${r.series_prob_b}%;"></div>
          </div>
        </div>
        <div class="pred-kpis">
          <div class="pred-kpi"><div class="k">单小局胜率（Map-ELO）</div><div class="v mono">${r.map_prob_a.toFixed(1)}% / ${r.map_prob_b.toFixed(1)}%</div></div>
          <div class="pred-kpi"><div class="k">最可能比分（BO${r.best_of}）</div><div class="v" style="color:var(--gold);">${esc(r.best_winner)} ${esc(r.best_label)} <span class="mono">(${r.best_prob.toFixed(1)}%)</span></div></div>
          <div class="pred-kpi"><div class="k">ELO 分差（A - B）</div><div class="v mono">${(r.elo_a - r.elo_b) >= 0 ? "+" : ""}${(r.elo_a - r.elo_b).toFixed(1)}</div></div>
          <div class="pred-kpi"><div class="k">同场相关性 ρ</div><div class="v mono">${r.rho}</div></div>
        </div>
        <div class="outcomes-grid">
          ${renderSide(`${r.team_a} 获胜比分分布`, outsA, "bar-fill-a")}
          ${renderSide(`${r.team_b} 获胜比分分布`, outsB, "bar-fill-b")}
        </div>`;
    } catch (err) {
      box.innerHTML = `<p style="color:var(--red);">${esc(err.message)}</p>`;
    }
  }

  // ====== 模块 5：报告中心（一键流式运行 + 内置 Markdown 渲染） ======
  async function loadReports(autoOpenName = "") {
    const res = await apiGet("/api/reports");
    state.reports = res.reports || [];
    $("#report-count").textContent = `${state.reports.length} 份`;
    renderReportList();
    if (autoOpenName) {
      openReport(autoOpenName);
    } else if (!state.activeReportName && state.reports.length) {
      openReport(state.reports[0].name);
    }
  }

  function renderReportList() {
    const list = $("#report-list");
    if (!state.reports.length) {
      list.innerHTML = `<p class="muted-text">报告目录暂无 .md 文件。</p>`;
      return;
    }
    list.innerHTML = state.reports
      .map(
        (r) => `
      <div class="report-item ${r.name === state.activeReportName ? "active" : ""}" data-name="${esc(r.name)}">
        <div class="report-item-name">${esc(r.name)}</div>
        <div class="report-item-meta mono">${esc(r.mtime)} · ${(r.size / 1024).toFixed(1)} KB</div>
      </div>`
      )
      .join("");
    list.querySelectorAll(".report-item").forEach((el) => {
      el.addEventListener("click", () => openReport(el.dataset.name));
    });
  }

  async function openReport(name) {
    try {
      const r = await apiGet(`/api/report?name=${encodeURIComponent(name)}`);
      state.activeReportName = r.name;
      state.activeReportRaw = r.content;
      $("#viewer-title").textContent = r.name;
      $("#viewer-meta").textContent = `更新时间：${r.mtime}`;
      $("#btn-copy-md").disabled = false;
      $("#report-content").innerHTML = renderMarkdown(r.content);
      renderReportList();
    } catch (err) {
      $("#report-content").innerHTML = `<p style="color:var(--red);">${esc(err.message)}</p>`;
    }
  }

  async function runAnalyzeFromWeb() {
    if (state.analyzing) return;
    state.analyzing = true;
    const btn = $("#btn-run-analyze");
    const badge = $("#analyze-status-badge");
    const logBox = $("#analyze-log");
    btn.disabled = true;
    badge.textContent = "运行中...";
    badge.className = "pill pill-gold";
    logBox.textContent = "正在启动阶段分析引擎...\n";

    try {
      const start = await apiPost("/api/analyze", { stage_id: state.currentStageId });
      let offset = 0;
      const poll = async () => {
        const st = await apiGet(`/api/analyze/status?job_id=${encodeURIComponent(start.job_id)}&offset=${offset}`);
        offset = st.offset;
        if (st.logs) {
          logBox.textContent += st.logs;
          logBox.scrollTop = logBox.scrollHeight;
        }
        if (st.status === "running") {
          setTimeout(poll, 450);
          return;
        }
        state.analyzing = false;
        btn.disabled = false;
        if (st.status === "done") {
          badge.textContent = "完成";
          badge.className = "pill pill-green";
          const newest = st.reports && st.reports.length ? st.reports[st.reports.length - 1] : "";
          await loadReports(newest);
        } else {
          badge.textContent = `失败 (${st.exit_code})`;
          badge.className = "pill pill-red";
        }
      };
      setTimeout(poll, 350);
    } catch (err) {
      state.analyzing = false;
      btn.disabled = false;
      badge.textContent = "启动失败";
      badge.className = "pill pill-red";
      logBox.textContent += `[错误] ${err.message}\n`;
    }
  }

  function renderMarkdown(md) {
    const lines = String(md || "").replace(/\r\n/g, "\n").split("\n");
    const out = [];
    let i = 0;
    const inline = (s) =>
      esc(s)
        .replace(/`([^`]+)`/g, "<code>$1</code>")
        .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
        .replace(/\*([^*]+)\*/g, "<em>$1</em>");

    while (i < lines.length) {
      const line = lines[i];
      if (!line.trim()) { i++; continue; }
      if (/^---+$/.test(line.trim())) { out.push("<hr/>"); i++; continue; }
      if (/^###\s+/.test(line)) { out.push(`<h3>${inline(line.replace(/^###\s+/, ""))}</h3>`); i++; continue; }
      if (/^##\s+/.test(line)) { out.push(`<h2>${inline(line.replace(/^##\s+/, ""))}</h2>`); i++; continue; }
      if (/^#\s+/.test(line)) { out.push(`<h1>${inline(line.replace(/^#\s+/, ""))}</h1>`); i++; continue; }
      if (/^>\s?/.test(line)) {
        const bq = [];
        while (i < lines.length && /^>\s?/.test(lines[i])) { bq.push(inline(lines[i].replace(/^>\s?/, ""))); i++; }
        out.push(`<blockquote>${bq.join("<br/>")}</blockquote>`);
        continue;
      }
      // 表格
      if (line.includes("|") && i + 1 < lines.length && /^\s*\|?[\s:-]+\|[\s|:-]*$/.test(lines[i + 1])) {
        const parseRow = (r) => r.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
        const headers = parseRow(line);
        i += 2;
        const bodyRows = [];
        while (i < lines.length && lines[i].includes("|") && lines[i].trim()) {
          bodyRows.push(parseRow(lines[i]));
          i++;
        }
        out.push(
          `<table><thead><tr>${headers.map((h) => `<th>${inline(h)}</th>`).join("")}</tr></thead><tbody>${bodyRows
            .map((r) => `<tr>${r.map((c) => `<td>${inline(c)}</td>`).join("")}</tr>`)
            .join("")}</tbody></table>`
        );
        continue;
      }
      // 无序列表
      if (/^\s*[-*]\s+/.test(line)) {
        const lis = [];
        while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) {
          lis.push(`<li>${inline(lines[i].replace(/^\s*[-*]\s+/, ""))}</li>`);
          i++;
        }
        out.push(`<ul>${lis.join("")}</ul>`);
        continue;
      }
      out.push(`<p>${inline(line)}</p>`);
      i++;
    }
    return out.join("\n");
  }

  // ====== 事件绑定与启动 ======
  function bindEvents() {
    $$("#main-tabs .tab").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.tab)));
    $("#global-stage-select").addEventListener("change", (e) => loadStageDetail(e.target.value));
    $("#btn-refresh").addEventListener("click", async () => {
      await loadStages();
      const tasks = [loadStageDetail(state.currentStageId), loadEloHistory()];
      if (SHOW_REPORTS) tasks.push(loadReports());
      await Promise.all(tasks);
    });

    $$("#elo-mode-group .seg").forEach((b) =>
      b.addEventListener("click", () => {
        state.eloMode = b.dataset.mode;
        $$("#elo-mode-group .seg").forEach((x) => x.classList.toggle("active", x === b));
        renderEloChart();
      })
    );
    $$("#elo-year-group .seg").forEach((b) =>
      b.addEventListener("click", () => {
        state.eloYear = b.dataset.year;
        $$("#elo-year-group .seg").forEach((x) => x.classList.toggle("active", x === b));
        renderEloChart();
      })
    );
    $("#btn-clear-teams").addEventListener("click", () => {
      state.selectedTeams = [];
      renderTeamPills();
      renderEloChart();
    });
    $("#team-search").addEventListener("input", renderTeamPills);

    $$("#match-status-filter .seg").forEach((b) =>
      b.addEventListener("click", () => {
        state.matchStatus = b.dataset.status;
        $$("#match-status-filter .seg").forEach((x) => x.classList.toggle("active", x === b));
        renderMatchesList();
      })
    );
    $("#match-group-filter").addEventListener("change", (e) => {
      state.matchGroup = e.target.value;
      renderMatchesList();
    });
    $("#match-team-search").addEventListener("input", (e) => {
      state.matchQuery = e.target.value;
      renderMatchesList();
    });

    $("#pred-team-a").addEventListener("change", runPredict);
    $("#pred-team-b").addEventListener("change", runPredict);
    $("#btn-swap-teams").addEventListener("click", () => {
      const a = $("#pred-team-a").value;
      $("#pred-team-a").value = $("#pred-team-b").value;
      $("#pred-team-b").value = a;
      runPredict();
    });
    $$("#pred-bo-group .seg").forEach((b) =>
      b.addEventListener("click", () => {
        state.predBo = Number(b.dataset.bo);
        $$("#pred-bo-group .seg").forEach((x) => x.classList.toggle("active", x === b));
        runPredict();
      })
    );

    const runBtn = $("#btn-run-analyze");
    if (runBtn) runBtn.addEventListener("click", runAnalyzeFromWeb);
    const copyBtn = $("#btn-copy-md");
    if (copyBtn) {
      copyBtn.addEventListener("click", async () => {
        if (!state.activeReportRaw) return;
        try {
          await navigator.clipboard.writeText(state.activeReportRaw);
          copyBtn.textContent = "已复制 ✓";
          setTimeout(() => (copyBtn.textContent = "复制 Markdown"), 1500);
        } catch {
          // 忽略剪贴板权限受限
        }
      });
    }

    window.addEventListener("resize", () => {
      if (state.activeTab === "elo") renderEloChart();
    });
  }

  async function bootstrap() {
    if (!SHOW_REPORTS) {
      const tabBtn = $('#main-tabs .tab[data-tab="reports"]');
      const viewEl = $("#view-reports");
      if (tabBtn) tabBtn.remove();
      if (viewEl) viewEl.remove();
    }
    if (IS_STATIC && STATIC_CFG.buildTime) {
      const sub = $(".brand-sub");
      if (sub) sub.textContent = `Map-ELO v4 · 更新 ${STATIC_CFG.buildTime}`;
    }
    initTheme();
    bindEvents();
    await loadStages();
    const tasks = [loadStageDetail(state.currentStageId), loadEloHistory()];
    if (SHOW_REPORTS) tasks.push(loadReports());
    await Promise.all(tasks);
  }

  bootstrap().catch((err) => {
    $("#banner-title").textContent = `加载失败：${err.message}`;
  });
})();
