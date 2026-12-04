/* ARKUS Creative Studio Frontend */
const state = {
  bootstrap: null,
  sessionId: null,
  history: [],
  plan: null,
  gaps: null,
  activeJobId: null,
  pollTimer: null,
  recorder: null,
  recordedChunks: [],
};

const $ = (sel) => document.querySelector(sel);

async function api(url, opts = {}) {
  const res = await fetch(url, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || data.message || `Permintaan gagal (${res.status})`);
  }
  return data;
}

function escapeHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function formatSimpleMarkdown(text) {
  const safe = escapeHtml(text);
  return safe.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
}

function switchTab(tabName) {
  document.querySelectorAll(".board-tab").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === tabName);
  });
  document.querySelectorAll(".board-panel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === `panel-${tabName}`);
  });
}

function renderChat() {
  const stream = $("#chatStream");
  const welcome = $("#welcomeBox");
  stream.querySelectorAll(".msg").forEach((el) => el.remove());

  if (!state.history.length) {
    welcome.hidden = false;
    $("#quickChips").hidden = true;
    return;
  }
  welcome.hidden = true;
  $("#quickChips").hidden = false;

  for (const item of state.history) {
    const div = document.createElement("div");
    div.className = `msg ${item.role === "user" ? "user" : "assistant"}`;
    div.innerHTML = formatSimpleMarkdown(item.content);
    stream.appendChild(div);
  }
  stream.scrollTop = stream.scrollHeight;
}

async function refreshGaps() {
  if (!state.plan) return;
  const res = await api("/api/studio/gaps", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ plan: state.plan }),
  });
  state.plan = res.plan;
  state.gaps = res.gaps;
  renderPlan();
  renderMaterials();
}

function renderPlan() {
  const plan = state.plan;
  const hasShots = plan && Array.isArray(plan.shots) && plan.shots.length > 0;
  $("#emptyPlanHint").hidden = hasShots;
  $("#planContent").hidden = !hasShots;
  if (!hasShots) {
    $("#gapBadge").hidden = true;
    return;
  }

  $("#planTitle").value = plan.title || "";
  $("#planConcept").value = plan.concept || "";
  $("#paceSelect").value = plan.pace || "normal";
  $("#bgmSelect").value = plan.bgm || "auto";
  $("#dialectSelect").value = plan.dialect || "id";

  // Ensure voiceSelect has current value even if it's voice-clone-needed
  const voiceSel = $("#voiceSelect");
  if ([...voiceSel.options].some((o) => o.value === plan.voice_id)) {
    voiceSel.value = plan.voice_id;
  }

  // Format pills
  const fmtWrap = $("#formatPills");
  fmtWrap.innerHTML = "";
  for (const fmt of state.bootstrap.formats) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `choice-pill ${plan.format === fmt.id ? "selected" : ""}`;
    btn.textContent = fmt.label;
    btn.title = fmt.hint;
    btn.onclick = () => {
      state.plan.format = fmt.id;
      refreshGaps();
    };
    fmtWrap.appendChild(btn);
  }

  // Mood pills
  const moodWrap = $("#moodPills");
  moodWrap.innerHTML = "";
  for (const mood of state.bootstrap.moods) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `choice-pill ${plan.mood === mood.id ? "selected" : ""}`;
    btn.innerHTML = `<span class="swatch" style="background:${mood.accent}"></span>${escapeHtml(mood.label)}`;
    btn.title = mood.description;
    btn.onclick = () => {
      state.plan.mood = mood.id;
      refreshGaps();
    };
    moodWrap.appendChild(btn);
  }

  // Shots list
  $("#shotCount").textContent = String(plan.shots.length);
  const shotsWrap = $("#shotsList");
  shotsWrap.innerHTML = "";

  const roleLabels = { hook: "Pembuka", story: "Isi Cerita", highlight: "Highlight", cta: "Penutup" };

  plan.shots.forEach((shot, idx) => {
    const hasVisual = Boolean(shot.asset_src) || shot.visual_mode === "text_only";
    const card = document.createElement("div");
    card.className = "shot-card";

    const thumbHtml = shot.asset_src
      ? `<img class="shot-thumb" src="/api/studio/assets/thumbnail?src=${encodeURIComponent(shot.asset_src)}" alt="Preview shot ${idx + 1}" onerror="this.style.display='none'">`
      : "";

    card.innerHTML = `
      <div class="shot-head">
        <div class="shot-badges">
          <span class="badge">Shot ${idx + 1} · ${escapeHtml(roleLabels[shot.role] || "Adegan")}</span>
          <span class="badge ${hasVisual ? "ok" : "warn"}">${hasVisual ? "✓ Bahan Siap" : "⚠ Butuh Visual"}</span>
        </div>
        <div class="btn-row">
          ${plan.shots.length > 1 ? `<button class="btn ghost small" data-action="del-shot" type="button">Hapus</button>` : ""}
        </div>
      </div>
      <label class="field">
        <span>Judul di Layar</span>
        <input type="text" data-field="title" maxlength="90" value="${escapeHtml(shot.title)}">
      </label>
      <div class="field">
        <div class="dialogue-head">
          <span>Dialog / Narasi</span>
          <button class="btn ghost small" data-action="hear-shot" type="button">▶ Dengar Suara</button>
        </div>
        <textarea rows="2" data-field="dialogue" maxlength="600">${escapeHtml(shot.dialogue)}</textarea>
      </div>
      <div class="shot-visual-row">
        ${thumbHtml}
        <div class="shot-visual-info">
          <small><strong>Rencana Visual:</strong> ${escapeHtml(shot.visual_description || "Belum diisi")}</small>
        </div>
        <button class="btn ghost small" data-action="fix-visual" type="button">${hasVisual ? "Ganti" : "Isi Bahan"}</button>
      </div>
    `;

    card.querySelector('[data-field="title"]').addEventListener("input", (e) => {
      shot.title = e.target.value;
    });
    card.querySelector('[data-field="dialogue"]').addEventListener("input", (e) => {
      shot.dialogue = e.target.value;
    });
    const delBtn = card.querySelector('[data-action="del-shot"]');
    if (delBtn) {
      delBtn.onclick = () => {
        state.plan.shots.splice(idx, 1);
        refreshGaps();
      };
    }
    card.querySelector('[data-action="fix-visual"]').onclick = () => {
      if (hasVisual) {
        shot.asset_src = "";
        shot.asset_kind = "";
        shot.visual_mode = "auto_match";
        refreshGaps().then(() => switchTab("materials"));
      } else {
        switchTab("materials");
      }
    };
    card.querySelector('[data-action="hear-shot"]').onclick = async (e) => {
      const btn = e.currentTarget;
      const text = (shot.dialogue || "").trim();
      if (!text) return;
      btn.disabled = true;
      btn.textContent = "Memproses…";
      try {
        const res = await api("/api/studio/voice/preview", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            text,
            voice_id: state.plan.voice_id,
            dialect: state.plan.dialect,
            mood: state.plan.mood,
          }),
        });
        const player = $("#auditionPlayer");
        player.src = res.audio_url;
        await player.play();
      } catch (err) {
        alert(err.message);
      } finally {
        btn.disabled = false;
        btn.textContent = "▶ Dengar Suara";
      }
    };

    shotsWrap.appendChild(card);
  });

  // Update CTA & badge
  const blocking = state.gaps ? state.gaps.blocking_count : 0;
  const badge = $("#gapBadge");
  badge.hidden = false;
  if (blocking > 0) {
    badge.textContent = `${blocking} kurang`;
    badge.className = "gap-badge";
    $("#planProceedBtn").textContent = `Lengkapi ${blocking} Bahan yang Kurang →`;
  } else {
    badge.textContent = "Siap";
    badge.className = "gap-badge ok";
    $("#planProceedBtn").textContent = "Lanjut: Produksi Video →";
  }
}

function renderMaterials() {
  const gapsData = state.gaps;
  const summaryEl = $("#materialsSummary");
  const container = $("#gapsContainer");
  const readySection = $("#readyAssetsSection");
  const readyList = $("#readyAssetsList");
  const cta = $("#materialsCta");

  container.innerHTML = "";
  readyList.innerHTML = "";

  if (!gapsData || !state.plan || !state.plan.shots.length) {
    summaryEl.className = "status-banner";
    summaryEl.textContent = "Mulai diskusi ide dengan AI terlebih dahulu agar daftar kebutuhan bahan muncul di sini.";
    readySection.hidden = true;
    cta.hidden = true;
    return;
  }

  cta.hidden = false;
  $("#produceFinalBtn").disabled = !gapsData.ready;
  $("#producePreviewBtn").disabled = !gapsData.ready;

  if (gapsData.ready && gapsData.gaps.length === 0) {
    summaryEl.className = "status-banner ok";
    summaryEl.textContent = "Semua bahan lengkap! Tekan 'Buat Video Sekarang' di bawah untuk menghasilkan video.";
  } else if (gapsData.ready) {
    summaryEl.className = "status-banner ok";
    summaryEl.textContent = "Bahan utama sudah lengkap! Kamu juga bisa melengkapi detail opsional di bawah jika mau.";
  } else {
    summaryEl.className = "status-banner warn";
    summaryEl.textContent = gapsData.summary;
  }

  for (const gap of gapsData.gaps) {
    if (gap.kind === "shot_visual") {
      container.appendChild(buildShotVisualGapCard(gap));
    } else if (gap.kind === "voice_profile") {
      container.appendChild(buildVoiceProfileGapCard(gap));
    } else if (gap.kind === "voice_unavailable") {
      container.appendChild(buildVoiceUnavailableGapCard(gap));
    } else if (gap.kind === "brand_info") {
      container.appendChild(buildBrandGapCard(gap));
    }
  }

  // Show already-attached shots so user can always swap them easily
  const readyShots = state.plan.shots.filter((s) => s.asset_src || s.visual_mode === "text_only");
  readySection.hidden = readyShots.length === 0;
  readyShots.forEach((shot) => {
    const idx = state.plan.shots.indexOf(shot);
    const row = document.createElement("div");
    row.className = "ready-asset-row";
    row.innerHTML = `
      ${shot.asset_src ? `<img class="shot-thumb" src="/api/studio/assets/thumbnail?src=${encodeURIComponent(shot.asset_src)}" alt="">` : ""}
      <div class="shot-visual-info">
        <strong>Shot ${idx + 1}: ${escapeHtml(shot.title)}</strong>
        <small>${shot.visual_mode === "text_only" ? "Mode Teks & Tipografi" : escapeHtml(shot.asset_src)}</small>
      </div>
      <button class="btn ghost small" type="button">Ganti</button>
    `;
    row.querySelector("button").onclick = () => {
      shot.asset_src = "";
      shot.asset_kind = "";
      shot.visual_mode = "auto_match";
      refreshGaps();
    };
    readyList.appendChild(row);
  });
}

function buildShotVisualGapCard(gap) {
  const shot = state.plan.shots[gap.shot_index];
  const extVideoOn = Boolean(state.bootstrap?.external?.video_enabled);
  const card = document.createElement("div");
  card.className = "gap-card";
  card.innerHTML = `
    <h4>Shot ${gap.shot_index + 1}: ${escapeHtml(gap.shot_title)} — Butuh Foto atau Video</h4>
    <p>${escapeHtml(gap.visual_description)}</p>
    <div class="btn-row">
      <label class="btn small">
        📁 Unggah Foto / Video
        <input type="file" accept="image/png,image/jpeg,image/webp,video/mp4,video/quicktime,video/webm" hidden>
      </label>
      <button class="btn small" data-act="commons" type="button">🔍 Cari Foto Gratis</button>
      ${extVideoOn ? `<button class="btn small primary" data-act="ext-visual" type="button">🎬 Generate AI Eksternal</button>` : ""}
      <button class="btn small" data-act="auto-card" type="button">✨ Buat Visual Otomatis</button>
      <button class="btn ghost small" data-act="text-only" type="button">Teks Saja</button>
    </div>
    <div class="commons-box" hidden>
      <div class="commons-search-row">
        <input type="text" value="${escapeHtml(gap.search_keywords)}" placeholder="Kata kunci foto...">
        <button class="btn small" data-act="run-search" type="button">Cari</button>
      </div>
      <div class="commons-grid"></div>
    </div>
  `;

  // Local suggestions if available
  if (gap.local_suggestions && gap.local_suggestions.length) {
    const sugRow = document.createElement("div");
    sugRow.className = "btn-row";
    sugRow.innerHTML = `<span class="muted">Cocok di pustaka lokal:</span>`;
    gap.local_suggestions.forEach((item) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "chip";
      btn.textContent = item.name;
      btn.onclick = () => {
        shot.asset_src = item.src;
        shot.asset_kind = item.type;
        shot.visual_mode = "asset";
        refreshGaps();
      };
      sugRow.appendChild(btn);
    });
    card.appendChild(sugRow);
  }

  // Upload handler
  card.querySelector('input[type="file"]').addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    fd.append("tags", `${shot.title} ${gap.search_keywords}`);
    try {
      const res = await api("/api/studio/assets/upload", { method: "POST", body: fd });
      shot.asset_src = res.asset.src;
      shot.asset_kind = res.asset.type;
      shot.visual_mode = "asset";
      await refreshGaps();
    } catch (err) {
      alert(err.message);
    }
  });

  // External AI visual/video generator handler
  const extBtn = card.querySelector('[data-act="ext-visual"]');
  if (extBtn) {
    extBtn.onclick = async () => {
      extBtn.disabled = true;
      extBtn.textContent = "Generating AI…";
      try {
        const res = await api("/api/studio/auto-visual", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            title: shot.title,
            visual_description: shot.visual_description,
            mood: state.plan.mood,
            format: state.plan.format,
            shot_index: gap.shot_index,
            source: "external",
          }),
        });
        shot.asset_src = res.asset.src;
        shot.asset_kind = res.asset.type;
        shot.visual_mode = "asset";
        await refreshGaps();
      } catch (err) {
        alert(err.message);
        extBtn.disabled = false;
        extBtn.textContent = "🎬 Generate AI Eksternal";
      }
    };
  }

  // Auto visual card handler
  card.querySelector('[data-act="auto-card"]').onclick = async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    btn.textContent = "Membuat visual…";
    try {
      const res = await api("/api/studio/auto-visual", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: shot.title,
          visual_description: shot.visual_description,
          mood: state.plan.mood,
          format: state.plan.format,
          shot_index: gap.shot_index,
        }),
      });
      shot.asset_src = res.asset.src;
      shot.asset_kind = res.asset.type;
      shot.visual_mode = "card";
      await refreshGaps();
    } catch (err) {
      alert(err.message);
      btn.disabled = false;
      btn.textContent = "✨ Buat Visual Otomatis";
    }
  };

  // Text-only handler
  card.querySelector('[data-act="text-only"]').onclick = () => {
    shot.visual_mode = "text_only";
    refreshGaps();
  };

  // Wikimedia Commons search box
  const commonsBox = card.querySelector(".commons-box");
  const commonsGrid = card.querySelector(".commons-grid");
  const searchInput = commonsBox.querySelector("input");

  const runSearch = async () => {
    const q = searchInput.value.trim();
    if (q.length < 2) return;
    commonsGrid.innerHTML = `<span class="muted">Mencari foto…</span>`;
    try {
      const res = await api(`/api/studio/assets/commons?q=${encodeURIComponent(q)}&type=image`);
      commonsGrid.innerHTML = "";
      if (!res.items.length) {
        commonsGrid.innerHTML = `<span class="muted">Tidak ada hasil. Coba kata kunci bahasa Inggris singkat.</span>`;
        return;
      }
      res.items.slice(0, 6).forEach((item) => {
        const tile = document.createElement("button");
        tile.type = "button";
        tile.className = "commons-item";
        tile.innerHTML = `<img src="${escapeHtml(item.thumb || "")}" alt=""><span>${escapeHtml(item.name)}</span>`;
        tile.onclick = async () => {
          tile.disabled = true;
          try {
            const imp = await api("/api/studio/assets/commons/import", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ id: item.id, tags: q }),
            });
            shot.asset_src = imp.asset.src;
            shot.asset_kind = imp.asset.type;
            shot.visual_mode = "asset";
            await refreshGaps();
          } catch (err) {
            alert(err.message);
            tile.disabled = false;
          }
        };
        commonsGrid.appendChild(tile);
      });
    } catch (err) {
      commonsGrid.innerHTML = `<span class="muted">${escapeHtml(err.message)}</span>`;
    }
  };

  card.querySelector('[data-act="commons"]').onclick = () => {
    commonsBox.hidden = !commonsBox.hidden;
    if (!commonsBox.hidden && !commonsGrid.children.length) {
      runSearch();
    }
  };
  card.querySelector('[data-act="run-search"]').onclick = runSearch;

  return card;
}

function buildVoiceProfileGapCard(gap) {
  const card = document.createElement("div");
  card.className = "gap-card";
  const sampleText = "Halo semuanya, hari ini kita akan melihat cerita menarik yang sayang untuk dilewatkan.";
  card.innerHTML = `
    <h4>${escapeHtml(gap.title)}</h4>
    <p>${escapeHtml(gap.description)}</p>
    <label class="field">
      <span>Nama Suara Anda</span>
      <input type="text" data-role="vname" value="Suara Saya" maxlength="40">
    </label>
    <label class="field">
      <span>Teks yang Dibacakan saat Rekam (5–15 detik)</span>
      <input type="text" data-role="vtext" value="${escapeHtml(sampleText)}">
    </label>
    <div class="btn-row">
      <button class="btn small" data-act="rec" type="button">🎙️ Rekam dari Mikrofon</button>
      <label class="btn small">
        📁 Unggah File Suara
        <input type="file" accept="audio/*" hidden>
      </label>
    </div>
    <p class="muted" data-role="rec-status"></p>
  `;

  if (gap.existing_profiles && gap.existing_profiles.length) {
    const row = document.createElement("div");
    row.className = "btn-row";
    row.innerHTML = `<span class="muted">Atau pakai profil tersimpan:</span>`;
    gap.existing_profiles.forEach((p) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "chip";
      btn.textContent = p.name;
      btn.onclick = () => {
        state.plan.voice_id = p.id;
        refreshGaps();
      };
      row.appendChild(btn);
    });
    card.appendChild(row);
  }

  const uploadAudioBlob = async (blob, filename) => {
    const status = card.querySelector('[data-role="rec-status"]');
    status.textContent = "Menyimpan profil suara Anda…";
    const fd = new FormData();
    fd.append("name", card.querySelector('[data-role="vname"]').value || "Suara Saya");
    fd.append("reference_text", card.querySelector('[data-role="vtext"]').value || sampleText);
    fd.append("dialect_hint", state.plan.dialect || "id");
    fd.append("audio", blob, filename);
    try {
      const res = await api("/api/studio/voice/profile", { method: "POST", body: fd });
      await reloadBootstrapVoices();
      state.plan.voice_id = res.voice_id;
      await refreshGaps();
    } catch (err) {
      status.textContent = err.message;
    }
  };

  card.querySelector('input[type="file"]').addEventListener("change", (e) => {
    const f = e.target.files?.[0];
    if (f) uploadAudioBlob(f, f.name);
  });

  const recBtn = card.querySelector('[data-act="rec"]');
  recBtn.onclick = async () => {
    const status = card.querySelector('[data-role="rec-status"]');
    if (state.recorder && state.recorder.state === "recording") {
      state.recorder.stop();
      recBtn.textContent = "🎙️ Rekam dari Mikrofon";
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      state.recordedChunks = [];
      const rec = new MediaRecorder(stream);
      state.recorder = rec;
      rec.ondataavailable = (ev) => {
        if (ev.data.size > 0) state.recordedChunks.push(ev.data);
      };
      rec.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        const blob = new Blob(state.recordedChunks, { type: "audio/webm" });
        uploadAudioBlob(blob, "rekaman-suara.webm");
      };
      rec.start();
      recBtn.textContent = "⏹️ Stop Rekam & Simpan";
      status.textContent = "Sedang merekam… bacakan kalimat di atas dengan jelas lalu klik Stop.";
    } catch {
      status.textContent = "Mikrofon tidak diizinkan atau tidak tersedia. Kamu bisa unggah file audio sebagai gantinya.";
    }
  };

  return card;
}

function buildVoiceUnavailableGapCard(gap) {
  const card = document.createElement("div");
  card.className = "gap-card";
  card.innerHTML = `
    <h4>${escapeHtml(gap.title)}</h4>
    <p>${escapeHtml(gap.description)}</p>
    <div class="btn-row"></div>
  `;
  const row = card.querySelector(".btn-row");
  (gap.available_voices || []).slice(0, 5).forEach((v) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "chip";
    btn.textContent = v.name;
    btn.onclick = () => {
      state.plan.voice_id = v.id;
      refreshGaps();
    };
    row.appendChild(btn);
  });
  return card;
}

function buildBrandGapCard(gap) {
  const card = document.createElement("div");
  card.className = "gap-card";
  card.innerHTML = `
    <h4>${escapeHtml(gap.title)}</h4>
    <p>${escapeHtml(gap.description)}</p>
    <div class="commons-search-row">
      <input type="text" placeholder="Contoh: Kopi Senja Padang" value="${escapeHtml(state.plan.brand_name || "")}">
      <button class="btn small" type="button">Pasang</button>
    </div>
  `;
  const inp = card.querySelector("input");
  card.querySelector("button").onclick = () => {
    state.plan.brand_name = inp.value.trim();
    refreshGaps();
  };
  return card;
}

async function startProduction(preview) {
  if (!state.plan) return;
  switchTab("output");
  $("#outputEmpty").hidden = true;
  $("#resultCard").hidden = true;
  $("#progressCard").hidden = false;
  $("#progressFill").style.width = "4%";
  $("#progressPercent").textContent = "4%";
  $("#progressStage").textContent = "Mengirim ke antrean produksi…";

  try {
    const res = await api("/api/studio/produce", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ plan: state.plan, preview }),
    });
    state.activeJobId = res.job.job_id;
    pollJob();
  } catch (err) {
    $("#progressCard").hidden = true;
    $("#outputEmpty").hidden = false;
    alert(err.message);
  }
}

async function pollJob() {
  if (!state.activeJobId) return;
  clearTimeout(state.pollTimer);
  try {
    const res = await api(`/api/studio/jobs/${state.activeJobId}`);
    const job = res.job;
    $("#progressStage").textContent = job.stage || "Memproses…";
    $("#progressPercent").textContent = `${job.progress || 0}%`;
    $("#progressFill").style.width = `${job.progress || 0}%`;

    if (job.status === "completed") {
      $("#progressCard").hidden = true;
      $("#resultCard").hidden = false;
      const dur = job.duration_sec ? `${job.duration_sec.toFixed(1)} detik` : "";
      $("#resultMeta").textContent = dur;
      $("#resultVideo").src = `${job.output_url}?t=${Date.now()}`;
      $("#downloadVideoBtn").href = `${job.output_url}?download=1`;
      state.activeJobId = null;
      return;
    }
    if (job.status === "failed" || job.status === "cancelled") {
      $("#progressCard").hidden = true;
      $("#outputEmpty").hidden = false;
      alert(job.error || "Produksi dibatalkan.");
      state.activeJobId = null;
      return;
    }
    state.pollTimer = setTimeout(pollJob, 700);
  } catch {
    state.pollTimer = setTimeout(pollJob, 1200);
  }
}

async function sendChatMessage(message) {
  const clean = message.trim();
  if (!clean) return;
  $("#sendChatBtn").disabled = true;
  $("#chatInput").value = "";

  const optimistic = [...state.history, { role: "user", content: clean }];
  state.history = optimistic;
  renderChat();

  try {
    const res = await api("/api/studio/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        session_id: state.sessionId,
        message: clean,
        history: optimistic.slice(0, -1),
        plan: state.plan || {},
      }),
    });
    state.sessionId = res.session_id;
    state.history = [...optimistic, { role: "assistant", content: res.reply }];
    state.plan = res.plan;
    state.gaps = res.gaps;
    $("#llmStatusPill").textContent = res.llm.label;
    renderChat();
    renderPlan();
    renderMaterials();
  } catch (err) {
    state.history = [...optimistic, { role: "assistant", content: `Maaf, terjadi kendala: ${err.message}` }];
    renderChat();
  } finally {
    $("#sendChatBtn").disabled = false;
    $("#chatInput").focus();
  }
}

function renderVoiceOptions(bootData) {
  const voiceSel = $("#voiceSelect");
  const options = (bootData.voices || []).map((v) => `<option value="${escapeHtml(v.id)}">${escapeHtml(v.name)}</option>`);
  options.push(`<option value="voice-clone-needed">🎙️ Suara Saya (Rekam / Unggah)</option>`);
  options.push(`<option value="none">🔇 Tanpa Suara (Musik / Teks Saja)</option>`);
  voiceSel.innerHTML = options.join("");
  if (state.plan && [...voiceSel.options].some((o) => o.value === state.plan.voice_id)) {
    voiceSel.value = state.plan.voice_id;
  }
}

function populateSelects() {
  const b = state.bootstrap;
  const paceSel = $("#paceSelect");
  paceSel.innerHTML = b.paces.map((p) => `<option value="${p.id}">${escapeHtml(p.label)}</option>`).join("");

  const bgmSel = $("#bgmSelect");
  bgmSel.innerHTML = b.bgm_catalog.map((m) => `<option value="${m.id}">${escapeHtml(m.label)}</option>`).join("");

  const dialSel = $("#dialectSelect");
  dialSel.innerHTML = b.dialects.map((d) => `<option value="${d.id}">${escapeHtml(d.label)}</option>`).join("");

  renderVoiceOptions(b);
}

async function reloadBootstrapVoices() {
  const b = await api("/api/studio/bootstrap");
  state.bootstrap = b;
  renderVoiceOptions(b);
}

function bindEvents() {

  // Starter cards & quick chips
  document.querySelectorAll(".starter-card").forEach((btn) => {
    btn.onclick = () => sendChatMessage(btn.dataset.prompt);
  });
  document.querySelectorAll(".chip[data-nudge]").forEach((btn) => {
    btn.onclick = () => sendChatMessage(btn.dataset.nudge);
  });

  // Chat submit
  $("#chatForm").onsubmit = (e) => {
    e.preventDefault();
    sendChatMessage($("#chatInput").value);
  };
  $("#chatInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendChatMessage($("#chatInput").value);
    }
  });

  // Tabs
  document.querySelectorAll(".board-tab").forEach((btn) => {
    btn.onclick = () => switchTab(btn.dataset.tab);
  });

  // Plan direct edits
  $("#planTitle").oninput = (e) => { state.plan.title = e.target.value; };
  $("#planConcept").oninput = (e) => { state.plan.concept = e.target.value; };
  $("#paceSelect").onchange = (e) => { state.plan.pace = e.target.value; };
  $("#bgmSelect").onchange = (e) => { state.plan.bgm = e.target.value; };
  $("#voiceSelect").onchange = (e) => { state.plan.voice_id = e.target.value; refreshGaps(); };
  $("#dialectSelect").onchange = (e) => { state.plan.dialect = e.target.value; };

  $("#previewBgmBtn").onclick = async () => {
    const val = $("#bgmSelect").value;
    if (val === "none") return;
    const mood = state.bootstrap.moods.find((m) => m.id === state.plan.mood) || state.bootstrap.moods[0];
    const src = val === "auto" ? mood.bgm_src : val;
    if (!src) return;
    const player = $("#auditionPlayer");
    player.src = `/api/studio/assets/preview?src=${encodeURIComponent(src)}`;
    await player.play();
  };

  $("#addShotBtn").onclick = () => {
    state.plan.shots.push({
      id: Math.random().toString(16).slice(2, 10),
      title: `Adegan ${state.plan.shots.length + 1}`,
      role: "story",
      dialogue: "",
      visual_description: "Tambahkan foto atau video untuk adegan ini.",
      search_keywords: state.plan.title,
      asset_src: "",
      asset_kind: "",
      visual_mode: "auto_match",
    });
    refreshGaps();
  };

  $("#planProceedBtn").onclick = () => {
    if (state.gaps && state.gaps.ready) {
      startProduction(false);
    } else {
      switchTab("materials");
    }
  };

  $("#producePreviewBtn").onclick = () => startProduction(true);
  $("#produceFinalBtn").onclick = () => startProduction(false);
  $("#cancelJobBtn").onclick = async () => {
    if (state.activeJobId) {
      await api(`/api/studio/jobs/${state.activeJobId}/cancel`, { method: "POST" });
    }
  };
  $("#reviseFromResultBtn").onclick = () => switchTab("materials");

  // New project
  $("#newProjectBtn").onclick = () => {
    state.sessionId = null;
    state.history = [];
    state.plan = structuredClone(state.bootstrap.default_plan);
    state.gaps = null;
    $("#resultCard").hidden = true;
    $("#progressCard").hidden = true;
    $("#outputEmpty").hidden = false;
    switchTab("plan");
    renderChat();
    renderPlan();
    renderMaterials();
  };

  // History modal
  const histModal = $("#historyModal");
  $("#historyBtn").onclick = async () => {
    const list = $("#historyList");
    list.innerHTML = `<p class="muted">Memuat riwayat…</p>`;
    histModal.showModal();
    try {
      const data = await api("/api/studio/sessions");
      list.innerHTML = "";
      if (!data.sessions.length) {
        list.innerHTML = `<p class="muted">Belum ada proyek tersimpan.</p>`;
      } else {
        data.sessions.forEach((s) => {
          const row = document.createElement("div");
          row.className = "session-row";
          row.innerHTML = `
            <div>
              <strong>${escapeHtml(s.title)}</strong>
              <small>${s.shots_count} adegan</small>
            </div>
            <div class="btn-row">
              <button class="btn small primary" type="button">Buka</button>
              <button class="btn ghost small danger" type="button">Hapus</button>
            </div>
          `;
          row.querySelector(".primary").onclick = async () => {
            const loaded = await api(`/api/studio/sessions/${s.session_id}`);
            state.sessionId = loaded.session.session_id;
            state.history = loaded.session.history || [];
            state.plan = loaded.session.plan;
            state.gaps = loaded.gaps;
            renderChat();
            renderPlan();
            renderMaterials();
            switchTab("plan");
            histModal.close();
          };
          row.querySelector(".danger").onclick = async () => {
            await api(`/api/studio/sessions/${s.session_id}`, { method: "DELETE" });
            row.remove();
          };
          list.appendChild(row);
        });
      }
    } catch (err) {
      list.innerHTML = `<p class="muted">Gagal memuat riwayat: ${escapeHtml(err.message)}</p>`;
    }
  };
  $("#closeHistoryBtn").onclick = () => histModal.close();

  // AI Settings modal (LLM, External Audio, External Video)
  const aiModal = $("#aiSettingsModal");
  const llmPresetDefaults = {
    ollama: { url: "http://127.0.0.1:11434/v1", model: "llama3.1" },
    lmstudio: { url: "http://127.0.0.1:1234/v1", model: "local-model" },
    gemini: { url: "https://generativelanguage.googleapis.com", model: "gemini-2.5-flash" },
    openai: { url: "https://api.openai.com/v1", model: "gpt-4o-mini" },
    groq: { url: "https://api.groq.com/openai/v1", model: "llama-3.3-70b-versatile" },
    openrouter: { url: "https://openrouter.ai/api/v1", model: "google/gemini-2.5-flash" },
    deepseek: { url: "https://api.deepseek.com/v1", model: "deepseek-chat" },
  };
  const audioPresetDefaults = {
    openai_tts: { url: "https://api.openai.com/v1", model: "gpt-4o-mini-tts", voice: "alloy" },
    elevenlabs: { url: "https://api.elevenlabs.io/v1", model: "eleven_multilingual_v2", voice: "21m00Tcm4TlvDq8ikWAM" },
    custom_http: { url: "http://127.0.0.1:8880/v1/audio/speech", model: "kokoro", voice: "af_heart" },
  };
  const videoPresetDefaults = {
    openai_image: { url: "https://api.openai.com/v1", model: "dall-e-3" },
    gemini_imagen: { url: "https://generativelanguage.googleapis.com", model: "imagen-3.0-generate-002" },
    comfyui: { url: "http://127.0.0.1:8188", model: "" },
    custom_http: { url: "http://127.0.0.1:9000/generate", model: "" },
  };

  function syncSettingsVisibility() {
    const llmP = $("#llmProviderSelect").value;
    $("#llmBaseUrlField").hidden = llmP === "builtin" || llmP === "gemini";
    $("#llmModelField").hidden = llmP === "builtin";
    $("#llmApiKeyField").hidden = llmP === "builtin" || llmP === "ollama" || llmP === "lmstudio";

    const audP = $("#audioProviderSelect").value;
    $("#audioExternalFields").hidden = audP === "local";
    $("#audioBaseUrlField").hidden = audP === "elevenlabs";

    const vidP = $("#videoProviderSelect").value;
    $("#videoExternalFields").hidden = vidP === "local";
    $("#videoBaseUrlField").hidden = vidP === "gemini_imagen";
  }

  document.querySelectorAll(".settings-tab").forEach((btn) => {
    btn.onclick = () => {
      document.querySelectorAll(".settings-tab").forEach((b) => b.classList.toggle("active", b === btn));
      document.querySelectorAll(".settings-pane").forEach((p) => p.classList.toggle("active", p.id === `stab-${btn.dataset.stab}`));
    };
  });

  const defaultModelSet = new Set(Object.values(llmPresetDefaults).map((x) => x.model));
  $("#llmProviderSelect").onchange = () => {
    const d = llmPresetDefaults[$("#llmProviderSelect").value];
    if (d) {
      $("#llmBaseUrl").value = d.url;
      const curModel = $("#llmModel").value.trim();
      if (!curModel || defaultModelSet.has(curModel)) {
        $("#llmModel").value = d.model;
      }
    }
    syncSettingsVisibility();
  };
  $("#audioProviderSelect").onchange = () => {
    const d = audioPresetDefaults[$("#audioProviderSelect").value];
    if (d) {
      $("#audioBaseUrl").value = d.url;
      $("#audioModel").value = d.model;
      $("#audioVoiceId").value = d.voice;
    }
    syncSettingsVisibility();
  };
  $("#videoProviderSelect").onchange = () => {
    const d = videoPresetDefaults[$("#videoProviderSelect").value];
    if (d) {
      $("#videoBaseUrl").value = d.url;
      $("#videoModel").value = d.model;
    }
    syncSettingsVisibility();
  };

  function collectSettingsPayload() {
    return {
      llm: {
        provider: $("#llmProviderSelect").value,
        base_url: $("#llmBaseUrl").value,
        model: $("#llmModel").value,
        api_key: $("#llmApiKey").value,
      },
      audio: {
        provider: $("#audioProviderSelect").value,
        label: $("#audioLabel").value,
        base_url: $("#audioBaseUrl").value,
        model: $("#audioModel").value,
        voice_id: $("#audioVoiceId").value,
        api_key: $("#audioApiKey").value,
      },
      video: {
        provider: $("#videoProviderSelect").value,
        base_url: $("#videoBaseUrl").value,
        model: $("#videoModel").value,
        api_key: $("#videoApiKey").value,
      },
    };
  }

  async function runConnTest(section, targetEl) {
    targetEl.style.color = "";
    targetEl.textContent = "Menguji koneksi…";
    try {
      const payload = collectSettingsPayload();
      const res = await api("/api/studio/settings/test", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ section, config: payload[section] }),
      });
      targetEl.style.color = res.ok ? "var(--teal)" : "var(--danger)";
      targetEl.textContent = res.message;
      if (section === "llm" && res.ok && Array.isArray(res.models) && res.models.length && !$("#llmModel").value.trim()) {
        $("#llmModel").value = res.models[0];
      }
    } catch (err) {
      targetEl.style.color = "var(--danger)";
      targetEl.textContent = err.message;
    }
  }

  $("#testLlmBtn").onclick = () => runConnTest("llm", $("#testLlmResult"));
  $("#testAudioBtn").onclick = () => runConnTest("audio", $("#testAudioResult"));
  $("#testVideoBtn").onclick = () => runConnTest("video", $("#testVideoResult"));

  $("#aiSettingsBtn").onclick = async () => {
    $("#testLlmResult").textContent = "";
    $("#testAudioResult").textContent = "";
    $("#testVideoResult").textContent = "";
    syncSettingsVisibility();
    aiModal.showModal();
    try {
      let s;
      try {
        const res = await api("/api/studio/settings");
        s = res.settings;
      } catch {
        const legacy = await api("/api/studio/llm-config");
        s = {
          llm: legacy.config || {},
          audio: { provider: "local", label: "Suara AI Eksternal", base_url: "", model: "", voice_id: "", has_api_key: false },
          video: { provider: "local", base_url: "", model: "", has_api_key: false },
        };
        $("#testAudioResult").textContent = "Restart server (stop-studio lalu start-studio) agar pengaturan Audio/Video eksternal aktif.";
      }
      $("#llmProviderSelect").value = s.llm.provider || "auto";
      $("#llmBaseUrl").value = s.llm.base_url || "http://127.0.0.1:11434/v1";
      $("#llmModel").value = s.llm.model || "";
      $("#llmApiKey").value = "";
      $("#llmKeyStatus").textContent = s.llm.has_api_key ? "(tersimpan)" : "";

      $("#audioProviderSelect").value = s.audio.provider || "local";
      $("#audioLabel").value = s.audio.label || "Suara AI Eksternal";
      $("#audioBaseUrl").value = s.audio.base_url || "";
      $("#audioModel").value = s.audio.model || "";
      $("#audioVoiceId").value = s.audio.voice_id || "";
      $("#audioApiKey").value = "";
      $("#audioKeyStatus").textContent = s.audio.has_api_key ? "(tersimpan)" : "";

      $("#videoProviderSelect").value = s.video.provider || "local";
      $("#videoBaseUrl").value = s.video.base_url || "";
      $("#videoModel").value = s.video.model || "";
      $("#videoApiKey").value = "";
      $("#videoKeyStatus").textContent = s.video.has_api_key ? "(tersimpan)" : "";

      syncSettingsVisibility();
    } catch (err) {
      $("#testLlmResult").textContent = `Gagal memuat pengaturan: ${err.message}`;
    }
  };
  $("#closeAiSettingsBtn").onclick = () => aiModal.close();
  $("#aiSettingsForm").onsubmit = async (e) => {
    e.preventDefault();
    try {
      const res = await api("/api/studio/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(collectSettingsPayload()),
      });
      $("#llmStatusPill").textContent = res.llm_status.label;
      await reloadBootstrapVoices();
      renderMaterials();
      aiModal.close();
    } catch (err) {
      $("#testLlmResult").textContent = `Gagal menyimpan: ${err.message} (pastikan server sudah di-restart)`;
    }
  };
}

async function init() {
  bindEvents();
  const boot = await api("/api/studio/bootstrap");
  state.bootstrap = boot;
  state.plan = structuredClone(boot.default_plan);
  $("#llmStatusPill").textContent = boot.llm.label;
  populateSelects();
  renderChat();
  renderPlan();
  renderMaterials();
}

init().catch((err) => {
  $("#llmStatusPill").textContent = "Gagal memuat";
  console.error(err);
});
