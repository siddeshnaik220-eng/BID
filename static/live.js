(() => {
  const inrFormatter = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });
  const STARTING_PURSE = 10000000;
  let sseConnected = false;

  function formatINR(value) {
    const num = Number(value || 0);
    return `₹${inrFormatter.format(Math.round(num))}`;
  }

  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function initials(name) {
    const parts = String(name || "?").trim().split(/\s+/);
    return parts.slice(0, 2).map((p) => p[0]?.toUpperCase() || "").join("") || "?";
  }

  function showToast(message, category = "info") {
    const container = document.getElementById("toast-container");
    if (!container || !message) return;

    const badgeMap = {
      success: "bg-success text-white",
      danger: "bg-danger text-white",
      warning: "bg-warning text-dark",
      info: "bg-primary text-white",
    };
    const cls = badgeMap[category] || badgeMap.info;

    const toastEl = document.createElement("div");
    toastEl.className = `toast align-items-center border-0 shadow-lg ${cls}`;
    toastEl.setAttribute("role", "alert");
    toastEl.innerHTML = `
      <div class="d-flex">
        <div class="toast-body fw-semibold">${escapeHtml(message)}</div>
        <button type="button" class="btn-close ${category === "warning" ? "" : "btn-close-white"} me-2 m-auto" data-bs-dismiss="toast"></button>
      </div>
    `;
    container.appendChild(toastEl);
    const toast = new bootstrap.Toast(toastEl, { delay: 3800 });
    toastEl.addEventListener("hidden.bs.toast", () => toastEl.remove());
    toast.show();
  }

  function notifyIfSseOffline(message, category = "success") {
    if (!sseConnected && message) {
      showToast(message, category);
    }
  }

  function setLiveStatus(online) {
    const pill = document.getElementById("live-status-pill");
    if (!pill) return;
    const label = pill.querySelector(".live-label");
    pill.classList.toggle("is-offline", !online);
    if (label) label.textContent = online ? "LIVE" : "RECONNECTING";
  }

  function updateNavbarCounts(snapshot) {
    const badge = document.getElementById("nav-available-count");
    if (badge && snapshot?.stats) {
      badge.textContent = snapshot.stats.available ?? 0;
    }
  }

  function updateDashboard(snapshot, action) {
    if (!snapshot) return;
    const s = snapshot.stats || {};
    const setText = (id, val) => {
      const el = document.getElementById(id);
      if (el) el.textContent = val;
    };
    setText("stat-teams", s.teams ?? 0);
    setText("stat-players", s.players ?? 0);
    setText("stat-bids", s.bids ?? 0);
    setText("stat-sold", s.sold ?? 0);
    setText("stat-spent", formatINR(s.total_spent ?? 0));
    setText("dash-last-sync", `Updated ${snapshot.timestamp || "just now"}`);

    const spotlightEl = document.getElementById("dash-spotlight");
    if (spotlightEl) {
      const players = snapshot.players_available || [];
      const stagedId = snapshot.stage?.player_id;
      const top = players.find((p) => Number(p.player_id) === Number(stagedId)) || players[0];
      if (top) {
        const hasBid = top.highest_bid !== null && top.highest_bid !== undefined;
        const iq = top.iq || {};
        const stageOn = snapshot.stage?.status === "bidding" && Number(stagedId) === Number(top.player_id);
        spotlightEl.innerHTML = `
          <div class="d-flex justify-content-between align-items-center mb-2">
            <span class="badge text-bg-info text-dark">${escapeHtml(top.role || "Player")}</span>
            ${
              stageOn
                ? `<span class="badge text-bg-danger tabular-nums">ON BLOCK · ${snapshot.stage.remaining_seconds}s</span>`
                : `<span class="small text-info fw-semibold">${escapeHtml(top.set_name || "Open Set")}</span>`
            }
          </div>
          <h3 class="h4 fw-bold mb-1">${escapeHtml(top.player_name)}</h3>
          <p class="small text-light opacity-75 mb-2">${escapeHtml(top.country || "International")} · Base ${formatINR(top.base_price)}</p>
          <div class="small mb-3 d-flex align-items-center gap-2">
            <span class="badge text-bg-${escapeHtml(iq.badge || "info")}">${escapeHtml(iq.signal || "Fair Value")}</span>
            <span class="opacity-75 tabular-nums">IQ Fair Value: <strong>${formatINR(iq.fair_value || top.base_price)}</strong></span>
          </div>
          <div class="d-flex justify-content-between align-items-end">
            <div>
              <div class="small text-uppercase opacity-75">${hasBid ? "Current Highest Bid" : "Opening Base Price"}</div>
              <div class="h3 fw-bold mb-0 tabular-nums">${formatINR(hasBid ? top.highest_bid : top.base_price)}</div>
              <div class="small text-info mt-1">${hasBid ? `Leading: ${escapeHtml(top.leading_team_name)}` : "Awaiting opening bid"}</div>
            </div>
            <a href="/auction" class="btn btn-light btn-sm fw-bold">Open Stage →</a>
          </div>
        `;
      } else {
        spotlightEl.innerHTML = `
          <div class="text-center py-3">
            <div class="h5 fw-bold mb-1">All Players Settled</div>
            <p class="small opacity-75 mb-2">Check final standings or add more players.</p>
            <a href="/results" class="btn btn-light btn-sm fw-bold">View Results →</a>
          </div>
        `;
      }
    }

    const recentBody = document.getElementById("dash-recent-bids");
    if (recentBody) {
      const recent = snapshot.recent || [];
      if (!recent.length) {
        recentBody.innerHTML = `<tr><td colspan="4" class="text-secondary text-center py-4">No bids yet. Open the Auction Room to place the first bid.</td></tr>`;
      } else {
        recentBody.innerHTML = recent
          .map(
            (b, idx) => `
          <tr class="${idx === 0 && action === "bid" ? "row-flash" : ""}">
            <td class="fw-semibold">${escapeHtml(b.player_name)} <span class="badge text-bg-light ms-1">${escapeHtml(b.role || "")}</span></td>
            <td>${escapeHtml(b.team_name)}</td>
            <td class="fw-bold text-primary tabular-nums">${formatINR(b.bid_amount)}</td>
            <td class="text-secondary small tabular-nums">${escapeHtml(b.bid_time)}</td>
          </tr>
        `
          )
          .join("");
      }
    }

    const teamListEl = document.getElementById("dash-team-purses");
    if (teamListEl) {
      const teams = snapshot.teams || [];
      teamListEl.innerHTML = teams
        .map((t) => {
          const purse = Number(t.purse || 0);
          const spent = Number(t.amount_spent || 0);
          const total = Math.max(purse + spent, STARTING_PURSE, 1);
          const pct = Math.max(0, Math.min(100, Math.round((purse / total) * 100)));
          return `
            <div class="mb-3">
              <div class="d-flex justify-content-between align-items-baseline mb-1">
                <span class="fw-semibold small">${escapeHtml(t.team_name)}</span>
                <span class="small fw-bold tabular-nums">${formatINR(purse)}</span>
              </div>
              <div class="progress" style="height: 7px;">
                <div class="progress-bar bg-primary" style="width: ${pct}%"></div>
              </div>
              <div class="d-flex justify-content-between text-secondary" style="font-size: 0.72rem;">
                <span>${t.players_bought || 0} bought</span>
                <span>Spent ${formatINR(spent)}</span>
              </div>
            </div>
          `;
        })
        .join("");
    }
  }

  const auctionState = {
    activeSet: "all",
    search: "",
    selectedTeamId: localStorage.getItem("aiq_selected_team") || "",
    snapshot: null,
  };

  function phaseLabel(stage) {
    const phase = stage?.phase || "idle";
    if (phase === "going_twice") return "GOING TWICE!";
    if (phase === "going_once") return "GOING ONCE...";
    if (phase === "live") return "LIVE BIDDING";
    if (phase === "paused") return "STAGE PAUSED";
    return "STAGE READY";
  }

  function updateStageClockOnly(stage, demo) {
    if (!auctionState.snapshot) return;
    auctionState.snapshot.stage = stage;
    auctionState.snapshot.demo = demo;

    const pill = document.getElementById("stage-phase-pill");
    if (pill) {
      pill.className = `stage-phase-pill phase-${stage?.phase || "idle"}`;
      pill.textContent = phaseLabel(stage);
    }
    const clockEl = document.getElementById("stage-clock-value");
    if (clockEl) {
      clockEl.textContent = `${stage?.remaining_seconds ?? 0}s`;
    }
    const barEl = document.getElementById("stage-timer-bar");
    if (barEl) {
      const dur = Math.max(1, Number(stage?.duration_seconds || 20));
      const pct = Math.max(0, Math.min(100, Math.round(((stage?.remaining_seconds || 0) / dur) * 100)));
      barEl.style.width = `${pct}%`;
      barEl.className = `progress-bar ${
        stage?.phase === "going_twice"
          ? "bg-danger"
          : stage?.phase === "going_once"
            ? "bg-warning"
            : "bg-info"
      }`;
    }
  }

  function renderStage(snapshot) {
    const stage = snapshot.stage || {};
    const demo = snapshot.demo || {};
    const userRole = document.body.dataset.userRole || "guest";
    const userTeamId = document.body.dataset.userTeamId || "";
    const canBid = userRole === "admin" || (userRole === "team" && Boolean(userTeamId));
    const isAdmin = userRole === "admin";
    const players = snapshot.players_available || [];
    const teams = snapshot.teams || [];

    const phasePill = document.getElementById("stage-phase-pill");
    if (phasePill) {
      phasePill.className = `stage-phase-pill phase-${stage.phase || "idle"}`;
      phasePill.textContent = phaseLabel(stage);
    }

    const noteEl = document.getElementById("stage-status-note");
    if (noteEl) {
      noteEl.textContent = stage.last_event_text || "Stage ready.";
    }

    const pauseBtn = document.getElementById("btn-stage-pause");
    if (pauseBtn) {
      pauseBtn.innerHTML =
        stage.status === "paused"
          ? `<i class="bi bi-play-fill me-1"></i>Resume`
          : `<i class="bi bi-pause-fill me-1"></i>Pause`;
      pauseBtn.disabled = stage.status === "idle";
    }

    const demoBtn = document.getElementById("btn-demo-toggle");
    if (demoBtn) {
      demoBtn.className = demo.running
        ? "btn btn-danger btn-sm fw-bold"
        : "btn btn-warning btn-sm text-dark fw-bold";
      demoBtn.innerHTML = demo.running
        ? `<i class="bi bi-stop-circle-fill me-1"></i>Stop Demo`
        : `<i class="bi bi-cpu-fill me-1"></i>Run Live Demo`;
    }

    const stageBody = document.getElementById("stage-body");
    if (!stageBody) return;

    const staged = players.find((p) => Number(p.player_id) === Number(stage.player_id));
    if (!staged) {
      stageBody.innerHTML = `
        <div class="stage-subbox text-center py-4">
          <div class="h5 fw-bold mb-1">${players.length ? "Live Stage Waiting" : "All Players Settled"}</div>
          <div class="small text-light opacity-75">
            ${
              players.length
                ? "Click <strong>Start Stage</strong>, <strong>Run Live Demo</strong>, or <strong>Put on Stage</strong> on any player card below."
                : "No available players remain in the pool. Review final outcomes in Results."
            }
          </div>
        </div>
      `;
      return;
    }

    const hasBid = staged.highest_bid !== null && staged.highest_bid !== undefined;
    const currentTop = Number(hasBid ? staged.highest_bid : staged.base_price);
    const nextMin = Number(staged.next_min_bid || staged.base_price);
    const iq = staged.iq || {};
    const dur = Math.max(1, Number(stage.duration_seconds || 20));
    const timerPct = Math.max(0, Math.min(100, Math.round(((stage.remaining_seconds || 0) / dur) * 100)));
    const barColor =
      stage.phase === "going_twice"
        ? "bg-danger"
        : stage.phase === "going_once"
          ? "bg-warning"
          : "bg-info";

    const quickIncrements = [
      { label: hasBid ? "+₹50K" : "Base", amount: hasBid ? currentTop + 50000 : nextMin },
      { label: "+₹1L", amount: (hasBid ? currentTop : Number(staged.base_price)) + 100000 },
      { label: "+₹2L", amount: (hasBid ? currentTop : Number(staged.base_price)) + 200000 },
      { label: "+₹5L", amount: (hasBid ? currentTop : Number(staged.base_price)) + 500000 },
    ];

    const stageBidControls = canBid
      ? `
        <div class="d-flex flex-wrap gap-2 mt-3">
          ${quickIncrements
            .map(
              (q) =>
                `<button type="button" class="btn btn-info btn-sm text-dark fw-bold tabular-nums" data-quick-bid="${q.amount}" data-player-id="${staged.player_id}" ${!teams.length ? "disabled" : ""} title="Bid ${formatINR(q.amount)}">${q.label} (${formatINR(q.amount)})</button>`
            )
            .join("")}
        </div>
      `
      : userRole === "player"
        ? `
          <div class="mt-3 small text-light opacity-75">
            <i class="bi bi-person-badge-fill me-1"></i>Player account: live spectator view (only Team &amp; Admin accounts can bid).
          </div>
        `
        : userRole === "team"
          ? `
            <div class="mt-3 small text-warning">
              <i class="bi bi-exclamation-triangle-fill me-1"></i>Link your franchise on the <a href="/team-portal" class="text-white fw-bold">Team Desk</a> to bid.
            </div>
          `
          : `
            <div class="mt-3 d-flex flex-wrap align-items-center gap-2">
              <span class="small text-light opacity-75"><i class="bi bi-lock-fill me-1"></i>Sign in as a Team Bidder to bid live:</span>
              <a href="/login" class="btn btn-light btn-sm fw-bold">Login</a>
              <a href="/register" class="btn btn-outline-light btn-sm">Register</a>
            </div>
          `;

    stageBody.innerHTML = `
      <div class="row g-3 align-items-stretch">
        <div class="col-lg-5">
          <div class="stage-subbox h-100 d-flex flex-column justify-content-between">
            <div>
              <div class="d-flex align-items-center gap-3 mb-3">
                <div class="player-avatar" style="width:54px;height:54px;font-size:1.1rem;">${escapeHtml(initials(staged.player_name))}</div>
                <div>
                  <div class="d-flex align-items-center gap-2 flex-wrap">
                    <h2 class="h4 fw-bold mb-0">${escapeHtml(staged.player_name)}</h2>
                    <span class="badge text-bg-light text-dark">${escapeHtml(staged.role || "Player")}</span>
                  </div>
                  <div class="small text-light opacity-75">${escapeHtml(staged.country || "International")} · ${escapeHtml(staged.set_name || "Open Set")} · Base ${formatINR(staged.base_price)}</div>
                </div>
              </div>
              <div class="row g-2">
                <div class="col-3"><div class="stat-mini"><div class="stat-mini-label">Matches</div><div class="stat-mini-val tabular-nums">${staged.matches_played || 0}</div></div></div>
                <div class="col-3"><div class="stat-mini"><div class="stat-mini-label">Runs</div><div class="stat-mini-val tabular-nums">${staged.runs_scored || 0}</div></div></div>
                <div class="col-3"><div class="stat-mini"><div class="stat-mini-label">Wickets</div><div class="stat-mini-val tabular-nums">${staged.wickets_taken || 0}</div></div></div>
                <div class="col-3"><div class="stat-mini"><div class="stat-mini-label">Bat Avg</div><div class="stat-mini-val tabular-nums">${Number(staged.batting_average || 0).toFixed(1)}</div></div></div>
              </div>
            </div>
            ${stageBidControls}
          </div>
        </div>

        <div class="col-lg-4">
          <div class="stage-subbox h-100 d-flex flex-column justify-content-between">
            <div class="d-flex justify-content-between align-items-start">
              <div>
                <div class="small text-uppercase text-info fw-bold" style="font-size:0.72rem;">AuctionIQ Valuation Model</div>
                <div class="h3 fw-bold mb-0 tabular-nums mt-1">${formatINR(iq.fair_value || staged.base_price)}</div>
                <div class="small text-light opacity-75">Fair Value Estimate</div>
              </div>
              <div class="text-end">
                <span class="badge text-bg-${escapeHtml(iq.badge || "info")}">${escapeHtml(iq.signal || "Fair Value")}</span>
                <div class="small text-light opacity-75 mt-1 tabular-nums">IQ ${iq.iq_score || 60}/99</div>
              </div>
            </div>
            <div class="my-2">
              <div class="d-flex justify-content-between small opacity-75 mb-1">
                <span>Bidding Heat</span>
                <span class="tabular-nums">${iq.heat || 0}%</span>
              </div>
              <div class="progress" style="height:6px;background:rgba(255,255,255,0.14);">
                <div class="progress-bar bg-${escapeHtml(iq.badge || "info")}" style="width:${iq.heat || 0}%"></div>
              </div>
            </div>
            <div class="small text-light opacity-75">${escapeHtml(iq.reason || "")}</div>
          </div>
        </div>

        <div class="col-lg-3">
          <div class="stage-subbox h-100 d-flex flex-column justify-content-between">
            <div>
              <div class="d-flex justify-content-between align-items-center mb-2">
                <span class="small text-uppercase opacity-75 fw-bold" style="font-size:0.7rem;">Hammer Clock</span>
                <span id="stage-clock-value" class="stage-clock tabular-nums text-info">${stage.remaining_seconds ?? 0}s</span>
              </div>
              <div class="progress mb-3" style="height:8px;background:rgba(255,255,255,0.15);">
                <div id="stage-timer-bar" class="progress-bar ${barColor}" style="width:${timerPct}%"></div>
              </div>
            </div>
            <div>
              <div class="small text-uppercase opacity-75" style="font-size:0.7rem;">${hasBid ? "Highest Bid" : "Opening Ask"}</div>
              <div class="h3 fw-bold mb-1 tabular-nums">${formatINR(currentTop)}</div>
              <div class="small">
                ${
                  hasBid
                    ? `<span class="badge text-bg-success">${escapeHtml(staged.leading_team_name)}</span>`
                    : `<span class="badge text-bg-secondary">No bids yet</span>`
                }
                <span class="opacity-75 ms-1 tabular-nums">(${staged.bid_count || 0} bids)</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    `;
  }

  function renderAuctionRoom(snapshot, highlightPlayerId = null) {
    auctionState.snapshot = snapshot;
    const userRole = document.body.dataset.userRole || "guest";
    const userTeamId = document.body.dataset.userTeamId || "";
    const userTeamName = document.body.dataset.userTeamName || "";
    const isAdmin = userRole === "admin";
    const isTeam = userRole === "team";
    const canBid = isAdmin || (isTeam && Boolean(userTeamId));
    const teams = snapshot.teams || [];
    if (isTeam && userTeamId) {
      auctionState.selectedTeamId = String(userTeamId);
    } else if (!auctionState.selectedTeamId && teams.length) {
      auctionState.selectedTeamId = String(teams[0].team_id);
    }

    renderStage(snapshot);

    if (isTeam && userTeamId) {
      const myTeam = teams.find((t) => Number(t.team_id) === Number(userTeamId));
      if (myTeam) {
        const purseEl = document.getElementById("my-team-purse");
        const boughtEl = document.getElementById("my-team-bought");
        const spentEl = document.getElementById("my-team-spent");
        if (purseEl) purseEl.textContent = formatINR(myTeam.purse);
        if (boughtEl) boughtEl.textContent = myTeam.players_bought || 0;
        if (spentEl) spentEl.textContent = formatINR(myTeam.amount_spent || 0);
      }
    }

    const globalSelect = document.getElementById("global-team-select");
    if (globalSelect) {
      globalSelect.innerHTML = teams.length
        ? teams
            .map(
              (t) =>
                `<option value="${t.team_id}" ${String(t.team_id) === String(auctionState.selectedTeamId) ? "selected" : ""}>${escapeHtml(t.team_name)} (${formatINR(t.purse)})</option>`
            )
            .join("")
        : `<option value="">No teams available</option>`;
    }

    const purseStrip = document.getElementById("auction-purse-strip");
    if (purseStrip) {
      purseStrip.innerHTML = teams
        .map((t) => {
          const isSelected = String(t.team_id) === String(auctionState.selectedTeamId);
          return `
            <button type="button" class="team-chip text-start ${isSelected ? "is-selected" : ""}" data-select-team="${t.team_id}">
              <div class="d-flex justify-content-between align-items-center">
                <span class="fw-bold small text-truncate">${escapeHtml(t.team_name)}</span>
                <span class="badge text-bg-light">${t.players_bought || 0}</span>
              </div>
              <div class="fw-bold text-primary tabular-nums mt-1">${formatINR(t.purse)}</div>
              <div class="text-secondary" style="font-size: 0.72rem;">Spent ${formatINR(t.amount_spent || 0)}</div>
            </button>
          `;
        })
        .join("");
    }

    const players = (snapshot.players_available || []).filter((p) => {
      const matchesSet =
        auctionState.activeSet === "all" ||
        (p.set_name || "Open set") === auctionState.activeSet;
      const q = auctionState.search.trim().toLowerCase();
      const matchesSearch =
        !q ||
        (p.player_name || "").toLowerCase().includes(q) ||
        (p.role || "").toLowerCase().includes(q) ||
        (p.country || "").toLowerCase().includes(q);
      return matchesSet && matchesSearch;
    });

    const grid = document.getElementById("auction-players-grid");
    if (grid) {
      if (!players.length) {
        grid.innerHTML = `
          <div class="col-12">
            <div class="card p-5 text-center text-secondary">
              <i class="bi bi-trophy fs-2 mb-2 text-primary"></i>
              <div class="fw-semibold">No matching players currently on the block.</div>
              <div class="small mt-1">Clear filters, add players, or view final results.</div>
            </div>
          </div>
        `;
      } else {
        const increments = [
          { label: "+₹50K", value: 50000 },
          { label: "+₹1L", value: 100000 },
          { label: "+₹2L", value: 200000 },
          { label: "+₹5L", value: 500000 },
        ];
        grid.innerHTML = players
          .map((p) => {
            const hasBid = p.highest_bid !== null && p.highest_bid !== undefined;
            const currentTop = Number(hasBid ? p.highest_bid : p.base_price);
            const nextMin = Number(p.next_min_bid || p.base_price);
            const iq = p.iq || {};
            const isStaged = Number(snapshot.stage?.player_id) === Number(p.player_id);
            const flashClass =
              highlightPlayerId && Number(highlightPlayerId) === Number(p.player_id)
                ? "bid-flash"
                : "";
            const teamOptions = teams
              .map(
                (t) =>
                  `<option value="${t.team_id}" ${String(t.team_id) === String(auctionState.selectedTeamId) ? "selected" : ""}>${escapeHtml(t.team_name)} (${formatINR(t.purse)})</option>`
              )
              .join("");

            const quickBtns = increments
              .map((inc, idx) => {
                const amount = hasBid
                  ? currentTop + inc.value
                  : idx === 0
                    ? nextMin
                    : Number(p.base_price) + inc.value;
                const label = !hasBid && idx === 0 ? "Base" : inc.label;
                return `<button type="button" class="btn-quick-bid tabular-nums" data-quick-bid="${amount}" data-player-id="${p.player_id}" ${!teams.length ? "disabled" : ""} title="Bid ${formatINR(amount)}">${label}</button>`;
              })
              .join("");

            const stageBtn = isAdmin
              ? `<button type="button" class="btn btn-outline-dark btn-sm ms-auto js-stage-player-btn" data-player-id="${p.player_id}" ${isStaged ? "disabled" : ""}>${isStaged ? "On Stage" : "Put on Stage"}</button>`
              : "";

            const adminBtns = isAdmin
              ? `
                <div class="d-flex gap-2 mt-2 pt-2 border-top">
                  <button type="button" class="btn btn-success btn-sm flex-fill js-sell-btn" data-player-id="${p.player_id}" ${!hasBid ? "disabled" : ""}>
                    <i class="bi bi-hammer me-1"></i>Sell to Highest
                  </button>
                  <button type="button" class="btn btn-outline-secondary btn-sm js-unsold-btn" data-player-id="${p.player_id}">
                    Unsold
                  </button>
                </div>
              `
              : "";

            const teamSelectorHtml = isAdmin
              ? `
                <div class="mb-2">
                  <label class="form-label small fw-semibold mb-1">Bidding team</label>
                  <select class="form-select form-select-sm js-card-team" name="team_id" required>${teamOptions}</select>
                </div>
              `
              : `
                <input type="hidden" class="js-card-team" name="team_id" value="${escapeHtml(userTeamId)}">
                <div class="small text-secondary mb-2">
                  Bidding as <strong class="text-primary">${escapeHtml(userTeamName || "Your Team")}</strong>
                </div>
              `;

            const bidControls = canBid
              ? `
                  <form class="js-bid-form mt-auto" method="post" action="/bid" data-player-id="${p.player_id}">
                    <input type="hidden" name="player_id" value="${p.player_id}">
                    ${teamSelectorHtml}
                    <div class="mb-2">
                      <div class="d-flex justify-content-between align-items-center mb-1">
                        <span class="small fw-semibold">Quick bid</span>
                        <span class="small text-secondary tabular-nums">Min ${formatINR(nextMin)}</span>
                      </div>
                      <div class="quick-bid-group">${quickBtns}</div>
                    </div>
                    <div class="input-group input-group-sm mt-2">
                      <span class="input-group-text">₹</span>
                      <input class="form-control tabular-nums" type="number" name="bid_amount" min="${nextMin}" step="50000" value="${nextMin}" required>
                      <button class="btn btn-primary px-3" type="submit" ${!teams.length ? "disabled" : ""}>Place Bid</button>
                    </div>
                  </form>
                `
              : userRole === "player"
                ? `
                  <div class="mt-auto pt-2 border-top small text-secondary">
                    <i class="bi bi-person-badge me-1 text-success"></i>Player account: view-only on bidding board.
                  </div>
                `
                : userRole === "team"
                  ? `
                    <div class="mt-auto pt-2 border-top">
                      <a href="/team-portal" class="btn btn-outline-primary btn-sm w-100">Link Your Franchise to Bid</a>
                    </div>
                  `
                  : `
                    <div class="mt-auto pt-2 border-top">
                      <div class="small text-secondary mb-2">
                        <i class="bi bi-lock-fill me-1 text-primary"></i>Only registered Team accounts can bid.
                      </div>
                      <div class="d-flex gap-2">
                        <a href="/login" class="btn btn-outline-primary btn-sm flex-fill">Login to Bid</a>
                        <a href="/register" class="btn btn-primary btn-sm flex-fill">Register</a>
                      </div>
                    </div>
                  `;

            return `
              <div class="col-md-6">
                <div class="card p-3 h-100 player-auction-card ${flashClass} ${isStaged ? "border-primary" : ""}" data-player-card="${p.player_id}">
                  <div class="d-flex justify-content-between align-items-start gap-2 mb-2">
                    <div class="d-flex align-items-center gap-2">
                      <div class="player-avatar">${escapeHtml(initials(p.player_name))}</div>
                      <div>
                        <h2 class="h5 fw-bold mb-0">${escapeHtml(p.player_name)}</h2>
                        <div class="small text-secondary">${escapeHtml(p.country || "International")} · Base ${formatINR(p.base_price)}</div>
                      </div>
                    </div>
                    <div class="text-end">
                      <span class="badge text-bg-light border">${escapeHtml(p.role || "Player")}</span>
                      <div class="small text-secondary mt-1">${escapeHtml(p.set_name || "Open set")}</div>
                    </div>
                  </div>

                  <div class="iq-strip mb-2 d-flex justify-content-between align-items-center gap-2">
                    <div>
                      <div class="text-secondary" style="font-size: 0.68rem;">AUCTIONIQ FAIR VALUE · ${p.matches_played || 0}M ${p.runs_scored || 0}R ${p.wickets_taken || 0}W</div>
                      <div class="fw-bold small tabular-nums">${formatINR(iq.fair_value || p.base_price)} <span class="badge text-bg-${escapeHtml(iq.badge || "info")} ms-1">${escapeHtml(iq.signal || "Fair Value")}</span></div>
                    </div>
                    ${stageBtn}
                  </div>

                  <div class="bid-box ${hasBid ? "has-bid" : ""} mb-3">
                    <div class="d-flex justify-content-between align-items-center">
                      <div>
                        <div class="small text-uppercase fw-bold text-secondary" style="font-size: 0.7rem;">
                          ${hasBid ? "Current Highest Bid" : "Minimum Opening Bid"}
                        </div>
                        <div class="h4 fw-bold mb-0 tabular-nums ${hasBid ? "text-success" : "text-dark"}">
                          ${formatINR(currentTop)}
                        </div>
                      </div>
                      <div class="text-end">
                        ${
                          hasBid
                            ? `<span class="badge text-bg-primary">${escapeHtml(p.leading_team_name)}</span>`
                            : `<span class="badge text-bg-secondary">No bids yet</span>`
                        }
                        <div class="small text-secondary mt-1 tabular-nums">${p.bid_count || 0} bid${Number(p.bid_count) === 1 ? "" : "s"}</div>
                      </div>
                    </div>
                  </div>

                  ${bidControls}
                  ${adminBtns}
                </div>
              </div>
            `;
          })
          .join("");
      }
    }

    const feed = document.getElementById("auction-live-feed");
    if (feed) {
      const recent = snapshot.recent || [];
      feed.innerHTML = recent.length
        ? recent
            .map(
              (b) => `
            <div class="activity-item">
              <div class="d-flex justify-content-between align-items-center">
                <span class="fw-bold text-dark">${escapeHtml(b.team_name)}</span>
                <span class="fw-bold text-primary tabular-nums">${formatINR(b.bid_amount)}</span>
              </div>
              <div class="d-flex justify-content-between text-secondary small mt-1">
                <span>${escapeHtml(b.player_name)}</span>
                <span class="tabular-nums">${escapeHtml(b.bid_time)}</span>
              </div>
            </div>
          `
            )
            .join("")
        : `<div class="p-4 text-center text-secondary small">Waiting for the first live bid...</div>`;
    }
  }

  function updateTeamsPage(snapshot) {
    const body = document.getElementById("teams-table-body");
    if (!body) return;
    const teams = snapshot.teams || [];
    body.innerHTML = teams.length
      ? teams
          .map((t) => {
            const purse = Number(t.purse || 0);
            const spent = Number(t.amount_spent || 0);
            const total = Math.max(purse + spent, STARTING_PURSE, 1);
            const pct = Math.max(0, Math.min(100, Math.round((purse / total) * 100)));
            return `
              <tr>
                <td class="fw-semibold">${escapeHtml(t.team_name)}</td>
                <td>${escapeHtml(t.owner_name || "—")}</td>
                <td class="tabular-nums">${t.players_bought || 0}</td>
                <td class="tabular-nums fw-semibold text-primary">${formatINR(purse)}</td>
                <td style="min-width: 140px;">
                  <div class="progress" style="height: 7px;">
                    <div class="progress-bar bg-success" style="width: ${pct}%"></div>
                  </div>
                </td>
              </tr>
            `;
          })
          .join("")
      : `<tr><td colspan="5" class="text-center text-secondary py-4">No teams added.</td></tr>`;
  }

  function updateResultsPage(snapshot) {
    const statusBody = document.getElementById("results-players-body");
    if (statusBody) {
      const rows = snapshot.results || [];
      statusBody.innerHTML = rows
        .map(
          (r) => `
          <tr>
            <td class="fw-semibold">${escapeHtml(r.player_name)}</td>
            <td>${escapeHtml(r.role || "—")}</td>
            <td><span class="status-pill status-${escapeHtml(r.status)}">${escapeHtml(r.status)}</span></td>
            <td>${escapeHtml(r.team_name || "—")}</td>
            <td class="tabular-nums fw-semibold">${r.sold_price ? formatINR(r.sold_price) : "—"}</td>
          </tr>
        `
        )
        .join("");
    }
    const totalsBody = document.getElementById("results-teams-body");
    if (totalsBody) {
      const teams = snapshot.teams || [];
      totalsBody.innerHTML = teams
        .map(
          (t) => `
          <tr>
            <td class="fw-semibold">${escapeHtml(t.team_name)}</td>
            <td class="tabular-nums">${t.players_bought || 0}</td>
            <td class="tabular-nums">${formatINR(t.amount_spent || 0)}</td>
            <td class="tabular-nums fw-bold text-primary">${formatINR(t.purse || 0)}</td>
          </tr>
        `
        )
        .join("");
    }
  }

  function updatePlayerPortal(snapshot) {
    const body = document.getElementById("player-portal-body");
    if (!body) return;
    const players = snapshot.players_all || [];
    body.innerHTML = players.length
      ? players
          .map((p) => {
            const iq = p.iq || {};
            let extra = "";
            if (p.status === "sold" && p.sold_to_team) {
              extra = `<div class="small fw-bold text-success mt-1">${escapeHtml(p.sold_to_team)} · ${formatINR(p.sold_price)}</div>`;
            } else if (p.highest_bid) {
              extra = `<div class="small fw-bold text-primary mt-1">${escapeHtml(p.leading_team_name)} · ${formatINR(p.highest_bid)}</div>`;
            }
            return `
              <tr>
                <td>
                  <div class="fw-bold">${escapeHtml(p.player_name)}</div>
                  <div class="small text-secondary">${escapeHtml(p.role || "Player")} · Base ${formatINR(p.base_price)}</div>
                </td>
                <td class="small tabular-nums">${p.matches_played || 0}M · ${p.runs_scored || 0}R · ${p.wickets_taken || 0}W</td>
                <td class="tabular-nums">
                  <div class="fw-bold">${formatINR(iq.fair_value || p.base_price)}</div>
                  <span class="badge text-bg-${escapeHtml(iq.badge || "info")}">${escapeHtml(iq.signal || "Base Value")}</span>
                </td>
                <td>
                  <span class="status-pill status-${escapeHtml(p.status)}">${escapeHtml(p.status)}</span>
                  ${extra}
                </td>
              </tr>
            `;
          })
          .join("")
      : `<tr><td colspan="4" class="text-center text-secondary py-4">No players registered yet.</td></tr>`;
  }

  function applySnapshot(snapshot, action = null, meta = {}) {
    if (!snapshot) return;
    updateNavbarCounts(snapshot);
    const page = document.body.dataset.page;
    if (page === "dashboard") updateDashboard(snapshot, action);
    if (page === "auction" || page === "team-portal") renderAuctionRoom(snapshot, meta.player_id);
    if (page === "player-portal") updatePlayerPortal(snapshot);
    if (page === "teams") updateTeamsPage(snapshot);
    if (page === "results") updateResultsPage(snapshot);
  }

  async function postJson(url, payload) {
    const res = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Requested-With": "XMLHttpRequest",
        Accept: "application/json",
      },
      body: JSON.stringify(payload || {}),
    });
    const data = await res.json();
    if (!res.ok || !data.ok) {
      throw new Error(data.error || "Request failed.");
    }
    return data;
  }

  function bindAuctionInteractions() {
    const page = document.body.dataset.page;
    if (page !== "auction" && page !== "team-portal") return;

    const globalSelect = document.getElementById("global-team-select");
    if (globalSelect) {
      globalSelect.addEventListener("change", (e) => {
        auctionState.selectedTeamId = e.target.value;
        localStorage.setItem("aiq_selected_team", auctionState.selectedTeamId);
        if (auctionState.snapshot) renderAuctionRoom(auctionState.snapshot);
      });
    }

    const startBtn = document.getElementById("btn-stage-start");
    if (startBtn) {
      startBtn.addEventListener("click", async () => {
        try {
          const data = await postJson("/api/stage/start");
          applySnapshot(data.snapshot, "stage");
          notifyIfSseOffline(data.message, "info");
        } catch (err) {
          showToast(err.message, "danger");
        }
      });
    }

    const pauseBtn = document.getElementById("btn-stage-pause");
    if (pauseBtn) {
      pauseBtn.addEventListener("click", async () => {
        try {
          const data = await postJson("/api/stage/pause");
          applySnapshot(data.snapshot, "stage");
        } catch (err) {
          showToast(err.message, "danger");
        }
      });
    }

    const nextBtn = document.getElementById("btn-stage-next");
    if (nextBtn) {
      nextBtn.addEventListener("click", async () => {
        try {
          const data = await postJson("/api/stage/next");
          applySnapshot(data.snapshot, "stage");
          notifyIfSseOffline(data.message, "info");
        } catch (err) {
          showToast(err.message, "danger");
        }
      });
    }

    const demoBtn = document.getElementById("btn-demo-toggle");
    if (demoBtn) {
      demoBtn.addEventListener("click", async () => {
        const running = Boolean(auctionState.snapshot?.demo?.running);
        try {
          const data = await postJson(running ? "/api/demo/stop" : "/api/demo/start");
          applySnapshot(data.snapshot, "demo");
          notifyIfSseOffline(data.message, "info");
        } catch (err) {
          showToast(err.message, "danger");
        }
      });
    }

    document.addEventListener("click", async (e) => {
      const teamChip = e.target.closest("[data-select-team]");
      if (teamChip) {
        if (document.body.dataset.isAdmin === "1") {
          auctionState.selectedTeamId = teamChip.dataset.selectTeam;
          localStorage.setItem("aiq_selected_team", auctionState.selectedTeamId);
          if (auctionState.snapshot) renderAuctionRoom(auctionState.snapshot);
        }
        return;
      }

      const stagePlayerBtn = e.target.closest(".js-stage-player-btn");
      if (stagePlayerBtn) {
        const playerId = Number(stagePlayerBtn.dataset.playerId);
        try {
          const data = await postJson("/api/stage/start", { player_id: playerId });
          applySnapshot(data.snapshot, "stage", { player_id: playerId });
          notifyIfSseOffline(data.message, "info");
        } catch (err) {
          showToast(err.message, "danger");
        }
        return;
      }

      const filterBtn = e.target.closest("[data-filter-set]");
      if (filterBtn) {
        document.querySelectorAll("[data-filter-set]").forEach((b) => b.classList.remove("active"));
        filterBtn.classList.add("active");
        auctionState.activeSet = filterBtn.dataset.filterSet;
        if (auctionState.snapshot) renderAuctionRoom(auctionState.snapshot);
        return;
      }

      const quickBtn = e.target.closest("[data-quick-bid]");
      if (quickBtn) {
        const playerId = quickBtn.dataset.playerId;
        const card = quickBtn.closest("[data-player-card]");
        const cardTeam = card?.querySelector(".js-card-team")?.value || auctionState.selectedTeamId;
        const amount = quickBtn.dataset.quickBid;
        quickBtn.disabled = true;
        try {
          const data = await postJson("/api/bid", {
            player_id: Number(playerId),
            team_id: Number(cardTeam),
            bid_amount: amount,
          });
          applySnapshot(data.snapshot, "bid", { player_id: Number(playerId) });
          notifyIfSseOffline(data.message, "success");
        } catch (err) {
          showToast(err.message, "danger");
        } finally {
          quickBtn.disabled = false;
        }
        return;
      }

      const sellBtn = e.target.closest(".js-sell-btn");
      if (sellBtn) {
        const playerId = sellBtn.dataset.playerId;
        sellBtn.disabled = true;
        try {
          const data = await postJson(`/api/sell/${playerId}`);
          applySnapshot(data.snapshot, "sold", { player_id: Number(playerId) });
          notifyIfSseOffline(data.message, "success");
        } catch (err) {
          showToast(err.message, "danger");
          sellBtn.disabled = false;
        }
        return;
      }

      const unsoldBtn = e.target.closest(".js-unsold-btn");
      if (unsoldBtn) {
        const playerId = unsoldBtn.dataset.playerId;
        unsoldBtn.disabled = true;
        try {
          const data = await postJson(`/api/mark-unsold/${playerId}`);
          applySnapshot(data.snapshot, "unsold", { player_id: Number(playerId) });
          notifyIfSseOffline(data.message, "warning");
        } catch (err) {
          showToast(err.message, "danger");
          unsoldBtn.disabled = false;
        }
      }
    });

    document.addEventListener("submit", async (e) => {
      const form = e.target.closest(".js-bid-form");
      if (!form) return;
      e.preventDefault();
      const playerId = Number(form.dataset.playerId);
      const teamId = Number(form.querySelector('[name="team_id"]').value);
      const amount = form.querySelector('[name="bid_amount"]').value;
      const submitBtn = form.querySelector('button[type="submit"]');
      if (submitBtn) submitBtn.disabled = true;
      try {
        const data = await postJson("/api/bid", {
          player_id: playerId,
          team_id: teamId,
          bid_amount: amount,
        });
        applySnapshot(data.snapshot, "bid", { player_id: playerId });
        notifyIfSseOffline(data.message, "success");
      } catch (err) {
        showToast(err.message, "danger");
      } finally {
        if (submitBtn) submitBtn.disabled = false;
      }
    });

    const searchInput = document.getElementById("auction-search");
    if (searchInput) {
      searchInput.addEventListener("input", (e) => {
        auctionState.search = e.target.value;
        if (auctionState.snapshot) renderAuctionRoom(auctionState.snapshot);
      });
    }
  }

  function connectLiveStream() {
    if (typeof EventSource === "undefined") return;
    const source = new EventSource("/api/stream");
    let hasConnectedOnce = false;

    source.addEventListener("init", (event) => {
      sseConnected = true;
      setLiveStatus(true);
      hasConnectedOnce = true;
      const payload = JSON.parse(event.data);
      applySnapshot(payload.snapshot);
    });

    source.addEventListener("tick", (event) => {
      sseConnected = true;
      setLiveStatus(true);
      const payload = JSON.parse(event.data);
      if (document.body.dataset.page === "auction" || document.body.dataset.page === "team-portal") {
        updateStageClockOnly(payload.stage, payload.demo);
      }
    });

    source.addEventListener("update", (event) => {
      sseConnected = true;
      setLiveStatus(true);
      const payload = JSON.parse(event.data);
      applySnapshot(payload.snapshot, payload.action, payload.meta || {});
      if (payload.message) {
        showToast(payload.message, payload.category || "info");
      }
    });

    source.onopen = () => {
      sseConnected = true;
      setLiveStatus(true);
      if (hasConnectedOnce) {
        fetch("/api/live")
          .then((r) => r.json())
          .then((snap) => applySnapshot(snap))
          .catch(() => {});
      }
    };

    source.onerror = () => {
      sseConnected = false;
      setLiveStatus(false);
    };
  }

  document.addEventListener("DOMContentLoaded", () => {
    bindAuctionInteractions();
    connectLiveStream();
  });
})();
