/* ARKUS Studio Frontend (Episode Workspace + Brief & Properti Serial) */
const state = {
  bootstrap: null,
  sessionId: null,
  history: [],
  plan: null,
  gaps: null,
  seriesList: [],
  editingSeries: null,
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

function switchPage(pageName) {
  document.querySelectorAll(".page-tab").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.page === pageName);
  });
  document.querySelectorAll(".page-view").forEach((view) => {
    view.classList.toggle("active", view.id === `page-${pageName}`);
  });
}

function switchTab(tabName) {
  document.querySelectorAll(".board-tab").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === tabName);
  });
  document.querySelectorAll(".board-panel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === `panel-${tabName}`);
  });
}

function renderActiveSeriesBanner() {
  const sel = $("#activeSeriesSelect");
  const banner = $("#activeSeriesBanner");
  const sid = state.plan?.series_id || "";
  if ([...sel.options].some((o) => o.value === sid)) {
    sel.value = sid;
  }
  const found = state.seriesList.find((s) => s.series_id === sid);
  if (found) {
    banner.hidden = false;
    const fmt = state.bootstrap.formats.find((f) => f.id === found.format)?.label || found.format;
    const mood = state.bootstrap.moods.find((m) => m.id === found.mood)?.label || found.mood;
    $("#activeSeriesSummary").textContent = `📌 Serial aktif: ${found.name} (${fmt} · ${mood})`;
    $("#welcomeHint").textContent = `Serial "${found.name}" sedang aktif! Ceritakan topik episode barumu ke Kus — gaya bahasa, suara, musik, dan properti tetap serial otomatis diterapkan.`;
  } else {
    banner.hidden = true;
    $("#welcomeHint").textContent = "Ceritakan ide episode atau videomu ke Kus! Kita bahas konsep, dialog, urutan shotlist, sampai suasananya. Pilih contoh di bawah atau ketik langsung:";
  }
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

function renderPillSelector(container, items, selectedId, onPick, withSwatch = false) {
  container.innerHTML = "";
  for (const item of items) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `choice-pill ${selectedId === item.id ? "selected" : ""}`;
    if (withSwatch && item.accent) {
      btn.innerHTML = `<span class="swatch" style="background:${item.accent}"></span>${escapeHtml(item.label)}`;
    } else {
      btn.textContent = item.label;
    }
    btn.title = item.description || item.hint || "";
    btn.onclick = () => onPick(item.id);
    container.appendChild(btn);
  }
}

function renderPlan() {
  const plan = state.plan;
  renderActiveSeriesBanner();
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
  if ([...$("#bgmSelect").options].some((o) => o.value === (plan.bgm || "auto"))) {
    $("#bgmSelect").value = plan.bgm || "auto";
  }
  $("#dialectSelect").value = plan.dialect || "id";

  const voiceSel = $("#voiceSelect");
  if ([...voiceSel.options].some((o) => o.value === plan.voice_id)) {
    voiceSel.value = plan.voice_id;
  }

  renderPillSelector($("#formatPills"), state.bootstrap.formats, plan.format, (id) => {
    state.plan.format = id;
    refreshGaps();
  });
  renderPillSelector(
    $("#moodPills"),
    state.bootstrap.moods,
    plan.mood,
    (id) => {
      state.plan.mood = id;
      refreshGaps();
    },
    true
  );

  $("#shotCount").textContent = String(plan.shots.length);
  const shotsWrap = $("#shotsList");
  shotsWrap.innerHTML = "";
  const roleLabels = { hook: "Pembuka", story: "Isi Cerita", highlight: "Highlight", cta: "Penutup" };

  plan.shots.forEach((shot, idx) => {
    const hasVisual = Boolean(shot.asset_src) || shot.visual_mode === "text_only";
    const chars = plan.characters || [];
    const charObj = chars.find((c) => c.id === shot.character_id);
    const charOpts = [`<option value="">Narator Utama</option>`]
      .concat(chars.map((c) => `<option value="${escapeHtml(c.id)}">🗣️ ${escapeHtml(c.name)}</option>`))
      .join("");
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
          ${chars.length ? `<select class="shot-char-select" data-field="character_id" aria-label="Tokoh pembicara">${charOpts}</select>` : ""}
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

    const charSel = card.querySelector('[data-field="character_id"]');
    if (charSel) {
      charSel.value = shot.character_id || "";
      charSel.onchange = (e) => {
        shot.character_id = e.target.value;
        const picked = chars.find((c) => c.id === shot.character_id);
        shot.character_name = picked ? picked.name : "";
      };
    }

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
      const activeChar = (state.plan.characters || []).find((c) => c.id === shot.character_id);
      const voiceId = (activeChar && activeChar.voice_id) || state.plan.voice_id;
      btn.disabled = true;
      btn.textContent = "Memproses…";
      try {
        const res = await api("/api/studio/voice/preview", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            text,
            voice_id: voiceId,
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
    summaryEl.textContent = "Mulai diskusi ide dengan Kus terlebih dahulu agar daftar kebutuhan bahan muncul di sini.";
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
    if (gap.kind === "shot_visual") container.appendChild(buildShotVisualGapCard(gap));
    else if (gap.kind === "voice_profile") container.appendChild(buildVoiceProfileGapCard(gap));
    else if (gap.kind === "voice_unavailable") container.appendChild(buildVoiceUnavailableGapCard(gap));
    else if (gap.kind === "brand_info") container.appendChild(buildBrandGapCard(gap));
  }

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

  card.querySelector('[data-act="text-only"]').onclick = () => {
    shot.visual_mode = "text_only";
    refreshGaps();
  };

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
    if (!commonsBox.hidden && !commonsGrid.children.length) runSearch();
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
      await reloadBootstrap();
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
  card.innerHTML = `<h4>${escapeHtml(gap.title)}</h4><p>${escapeHtml(gap.description)}</p><div class="btn-row"></div>`;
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

/* ---------------- SERIES BRIEF & REUSABLE PROPERTIES PAGE ---------------- */

function renderSeriesList() {
  const wrap = $("#seriesList");
  wrap.innerHTML = "";
  if (!state.seriesList.length) {
    wrap.innerHTML = `<p class="muted">Belum ada serial projek. Klik <strong>+ Serial Baru</strong> untuk mulai.</p>`;
    return;
  }
  state.seriesList.forEach((s) => {
    const item = document.createElement("button");
    item.type = "button";
    item.className = `series-item ${state.editingSeries?.series_id === s.series_id ? "selected" : ""}`;
    const fmt = state.bootstrap.formats.find((f) => f.id === s.format)?.label || s.format;
    const mood = state.bootstrap.moods.find((m) => m.id === s.mood)?.label || s.mood;
    item.innerHTML = `
      <strong>${escapeHtml(s.name)}</strong>
      <small>${escapeHtml(fmt)} · ${escapeHtml(mood)}</small>
    `;
    item.onclick = () => loadSeriesIntoEditor(s);
    wrap.appendChild(item);
  });
}

function loadSeriesIntoEditor(seriesObj) {
  state.editingSeries = structuredClone(seriesObj || state.bootstrap.default_series);
  const s = state.editingSeries;
  $("#seriesEditorHeading").textContent = s.series_id ? `Serial: ${s.name}` : "Buat Serial Baru";
  $("#deleteSeriesBtn").hidden = !s.series_id;
  $("#seriesSaveStatus").textContent = "";

  $("#seriesName").value = s.name || "";
  $("#seriesBrief").value = s.brief || "";
  $("#seriesAudience").value = s.audience || "";
  $("#seriesTone").value = s.tone || "";
  $("#seriesBrandName").value = s.brand_name || "";
  $("#seriesOpening").value = s.opening_phrase || "";
  $("#seriesClosing").value = s.closing_phrase || "";
  $("#seriesPace").value = s.pace || "normal";
  $("#seriesDialect").value = s.dialect || "id";
  if ([...$("#seriesVoice").options].some((o) => o.value === s.voice_id)) {
    $("#seriesVoice").value = s.voice_id;
  }
  if ([...$("#seriesBgm").options].some((o) => o.value === (s.bgm || "auto"))) {
    $("#seriesBgm").value = s.bgm || "auto";
  }

  renderSeriesPillsAndAssets();
  renderSeriesCharacters();
  renderSeriesList();
}

function renderSeriesCharacters() {
  const s = state.editingSeries;
  const wrap = $("#seriesCharactersList");
  if (!s || !wrap) return;
  const chars = s.characters || (s.characters = []);
  wrap.innerHTML = "";
  if (!chars.length) {
    wrap.innerHTML = `<p class="muted">Belum ada tokoh. Klik <strong>+ Tambah Tokoh</strong> untuk membuat karakter.</p>`;
    return;
  }
  const voiceOptsHtml = (state.bootstrap?.voices || [])
    .map((v) => `<option value="${escapeHtml(v.id)}">${escapeHtml(v.name)}</option>`)
    .join("");

  chars.forEach((ch, idx) => {
    const card = document.createElement("div");
    card.className = "char-card";
    const avatarHtml = ch.photo_src
      ? `<img class="char-avatar" src="/api/studio/assets/thumbnail?src=${encodeURIComponent(ch.photo_src)}" alt="${escapeHtml(ch.name)}">`
      : `<div class="char-avatar-placeholder">${escapeHtml((ch.name || "T")[0].toUpperCase())}</div>`;

    card.innerHTML = `
      <div class="char-head">
        <span class="badge">Tokoh ${idx + 1}</span>
        ${chars.length > 1 ? `<button class="btn ghost small danger" data-act="del-char" type="button">Hapus</button>` : ""}
      </div>
      <div class="char-profile-row">
        ${avatarHtml}
        <div class="btn-row">
          <label class="btn small">
            📷 Foto Tokoh
            <input type="file" data-act="upload-photo" accept="image/png,image/jpeg,image/webp" hidden>
          </label>
          ${ch.photo_src ? `<button class="btn ghost small" data-act="clear-photo" type="button">Hapus Foto</button>` : ""}
        </div>
      </div>
      <div class="grid-2">
        <label class="field">
          <span>Nama Tokoh</span>
          <input type="text" data-field="name" maxlength="60" value="${escapeHtml(ch.name)}" placeholder="Contoh: Arkus">
        </label>
        <label class="field">
          <span>Peran / Sifat</span>
          <input type="text" data-field="role" maxlength="80" value="${escapeHtml(ch.role)}" placeholder="Contoh: Host / Ayah">
        </label>
      </div>
      <label class="field">
        <span>Karakter &amp; Gaya Bicara</span>
        <input type="text" data-field="personality" maxlength="200" value="${escapeHtml(ch.personality)}" placeholder="Hangat, bijak, santai...">
      </label>
      <label class="field">
        <span>Suara Tokoh</span>
        <div class="inline-select-row">
          <select data-field="voice_id">${voiceOptsHtml}</select>
          <button class="btn ghost small" data-act="test-char-voice" type="button" title="Dengar suara tokoh">▶ Dengar</button>
        </div>
      </label>
      <div class="field">
        <span>Contoh Suara Tokoh (Opsional — untuk Voice Clone)</span>
        <div class="btn-row">
          <button class="btn small" data-act="rec-sample" type="button">🎙️ Rekam Contoh</button>
          <label class="btn small">
            📁 Unggah Suara
            <input type="file" data-act="upload-sample" accept="audio/*" hidden>
          </label>
          ${ch.voice_sample_src ? `<button class="btn ghost small" data-act="play-sample" type="button">▶ Putar Contoh</button>` : ""}
        </div>
        <small class="muted" data-role="sample-status">${ch.voice_sample_src ? `Contoh terpasang: ${escapeHtml(ch.voice_sample_src)}` : "Belum ada rekaman contoh suara"}</small>
      </div>
    `;

    const voiceSel = card.querySelector('[data-field="voice_id"]');
    if ([...voiceSel.options].some((o) => o.value === ch.voice_id)) {
      voiceSel.value = ch.voice_id;
    }

    card.querySelector('[data-field="name"]').oninput = (e) => { ch.name = e.target.value; };
    card.querySelector('[data-field="role"]').oninput = (e) => { ch.role = e.target.value; };
    card.querySelector('[data-field="personality"]').oninput = (e) => { ch.personality = e.target.value; };
    voiceSel.onchange = (e) => { ch.voice_id = e.target.value; };

    const delBtn = card.querySelector('[data-act="del-char"]');
    if (delBtn) {
      delBtn.onclick = () => {
        chars.splice(idx, 1);
        renderSeriesCharacters();
      };
    }

    card.querySelector('[data-act="upload-photo"]').onchange = async (e) => {
      const f = e.target.files?.[0];
      if (!f) return;
      const fd = new FormData();
      fd.append("file", f);
      fd.append("tags", `tokoh photo ${ch.name}`);
      try {
        const res = await api("/api/studio/assets/upload", { method: "POST", body: fd });
        ch.photo_src = res.asset.src;
        renderSeriesCharacters();
      } catch (err) {
        alert(err.message);
      }
    };

    const clearPhotoBtn = card.querySelector('[data-act="clear-photo"]');
    if (clearPhotoBtn) {
      clearPhotoBtn.onclick = () => {
        ch.photo_src = "";
        renderSeriesCharacters();
      };
    }

    card.querySelector('[data-act="test-char-voice"]').onclick = async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      btn.textContent = "…";
      try {
        const res = await api("/api/studio/voice/preview", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            text: `Halo, saya ${ch.name || "Arkus"}, senang bisa ngobrol bersama kamu hari ini.`,
            voice_id: ch.voice_id,
            dialect: $("#seriesDialect").value || "id",
            mood: s.mood || "cinematic",
          }),
        });
        const player = $("#auditionPlayer");
        player.src = res.audio_url;
        await player.play();
      } catch (err) {
        alert(err.message);
      } finally {
        btn.disabled = false;
        btn.textContent = "▶ Dengar";
      }
    };

    const playSampleBtn = card.querySelector('[data-act="play-sample"]');
    if (playSampleBtn) {
      playSampleBtn.onclick = async () => {
        const player = $("#auditionPlayer");
        player.src = `/api/studio/assets/preview?src=${encodeURIComponent(ch.voice_sample_src)}`;
        await player.play();
      };
    }

    const uploadVoiceSample = async (blob, filename) => {
      const st = card.querySelector('[data-role="sample-status"]');
      st.textContent = "Memproses contoh suara tokoh…";
      const fd = new FormData();
      fd.append("name", ch.name || `Tokoh ${idx + 1}`);
      fd.append("reference_text", `Halo, saya ${ch.name || "Arkus"}, selamat datang di ${$("#seriesName").value || "acara kami"}.`);
      fd.append("dialect_hint", $("#seriesDialect").value || "id");
      fd.append("audio", blob, filename);
      try {
        const res = await api("/api/studio/characters/voice-sample", { method: "POST", body: fd });
        ch.voice_sample_src = res.voice_sample_src;
        ch.voice_id = res.voice_id;
        await reloadBootstrap();
        renderSeriesCharacters();
      } catch (err) {
        st.textContent = `Gagal: ${err.message}`;
      }
    };

    card.querySelector('[data-act="upload-sample"]').onchange = (e) => {
      const f = e.target.files?.[0];
      if (f) uploadVoiceSample(f, f.name);
    };

    const recBtn = card.querySelector('[data-act="rec-sample"]');
    recBtn.onclick = async () => {
      const st = card.querySelector('[data-role="sample-status"]');
      if (state.recorder && state.recorder.state === "recording") {
        state.recorder.stop();
        recBtn.textContent = "🎙️ Rekam Contoh";
        return;
      }
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        state.recordedChunks = [];
        const rec = new MediaRecorder(stream);
        state.recorder = rec;
        rec.ondataavailable = (ev) => { if (ev.data.size > 0) state.recordedChunks.push(ev.data); };
        rec.onstop = () => {
          stream.getTracks().forEach((t) => t.stop());
          const blob = new Blob(state.recordedChunks, { type: "audio/webm" });
          uploadVoiceSample(blob, "contoh-suara.webm");
        };
        rec.start();
        recBtn.textContent = "⏹️ Stop Rekam";
        st.textContent = "Merekam 5–15 detik… klik Stop jika selesai.";
      } catch {
        st.textContent = "Mikrofon tidak tersedia; silakan unggah file audio.";
      }
    };

    wrap.appendChild(card);
  });
}

function renderSeriesPillsAndAssets() {
  const s = state.editingSeries;
  if (!s) return;
  renderPillSelector($("#seriesFormatPills"), state.bootstrap.formats, s.format, (id) => {
    s.format = id;
    renderSeriesPillsAndAssets();
  });
  renderPillSelector(
    $("#seriesMoodPills"),
    state.bootstrap.moods,
    s.mood,
    (id) => {
      s.mood = id;
      renderSeriesPillsAndAssets();
    },
    true
  );

  // Reusable asset previews
  const slots = [
    { srcKey: "logo_src", labelEl: "#seriesLogoLabel", thumbEl: "#seriesLogoThumb", clearBtn: "#clearSeriesLogoBtn" },
    { srcKey: "cover_src", labelEl: "#seriesCoverLabel", thumbEl: "#seriesCoverThumb", clearBtn: "#clearSeriesCoverBtn" },
    { srcKey: "closing_src", labelEl: "#seriesClosingLabel", thumbEl: "#seriesClosingThumb", clearBtn: "#clearSeriesClosingBtn" },
  ];
  slots.forEach((slot) => {
    const src = s[slot.srcKey] || "";
    const thumb = $(slot.thumbEl);
    const lbl = $(slot.labelEl);
    const clr = $(slot.clearBtn);
    if (src) {
      lbl.textContent = src;
      thumb.src = `/api/studio/assets/thumbnail?src=${encodeURIComponent(src)}`;
      thumb.hidden = false;
      clr.hidden = false;
    } else {
      lbl.textContent = "Belum dipasang";
      thumb.hidden = true;
      clr.hidden = true;
    }
  });
}

function collectSeriesForm() {
  const s = state.editingSeries || structuredClone(state.bootstrap.default_series);
  return {
    ...s,
    name: $("#seriesName").value.trim(),
    brief: $("#seriesBrief").value.trim(),
    audience: $("#seriesAudience").value.trim(),
    tone: $("#seriesTone").value.trim(),
    brand_name: $("#seriesBrandName").value.trim(),
    opening_phrase: $("#seriesOpening").value.trim(),
    closing_phrase: $("#seriesClosing").value.trim(),
    pace: $("#seriesPace").value,
    dialect: $("#seriesDialect").value,
    voice_id: $("#seriesVoice").value,
    bgm: $("#seriesBgm").value,
  };
}

async function applySeriesToNewEpisode(seriesId) {
  if (!seriesId) {
    state.sessionId = null;
    state.history = [];
    state.plan = structuredClone(state.bootstrap.default_plan);
    state.gaps = null;
  } else {
    const res = await api(`/api/studio/series/${encodeURIComponent(seriesId)}`);
    state.sessionId = null;
    state.history = [];
    state.plan = res.plan_defaults;
    state.gaps = null;
  }
  $("#resultCard").hidden = true;
  $("#progressCard").hidden = true;
  $("#outputEmpty").hidden = false;
  switchTab("plan");
  renderChat();
  renderPlan();
  renderMaterials();
}

/* ---------------- PRODUCTION & CHAT ---------------- */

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
      $("#resultMeta").textContent = job.duration_sec ? `${job.duration_sec.toFixed(1)} detik` : "";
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

function renderVoiceAndCatalogSelects(b) {
  const paceHtml = b.paces.map((p) => `<option value="${p.id}">${escapeHtml(p.label)}</option>`).join("");
  $("#paceSelect").innerHTML = paceHtml;
  $("#seriesPace").innerHTML = paceHtml;

  const bgmHtml = b.bgm_catalog.map((m) => `<option value="${escapeHtml(m.id)}">${escapeHtml(m.label)}</option>`).join("");
  $("#bgmSelect").innerHTML = bgmHtml;
  $("#seriesBgm").innerHTML = bgmHtml;

  const dialHtml = b.dialects.map((d) => `<option value="${d.id}">${escapeHtml(d.label)}</option>`).join("");
  $("#dialectSelect").innerHTML = dialHtml;
  $("#seriesDialect").innerHTML = dialHtml;

  const voiceOpts = b.voices.map((v) => `<option value="${escapeHtml(v.id)}">${escapeHtml(v.name)}</option>`);
  voiceOpts.push(`<option value="voice-clone-needed">🎙️ Suara Saya (Rekam / Unggah)</option>`);
  voiceOpts.push(`<option value="none">🔇 Tanpa Suara (Musik / Teks Saja)</option>`);
  const voiceHtml = voiceOpts.join("");
  $("#voiceSelect").innerHTML = voiceHtml;
  $("#seriesVoice").innerHTML = voiceHtml;

  // Populate active series picker
  const sPicker = $("#activeSeriesSelect");
  const sOpts = [`<option value="">Tanpa Serial (Episode Lepas)</option>`];
  (b.series || []).forEach((s) => {
    sOpts.push(`<option value="${escapeHtml(s.series_id)}">📁 ${escapeHtml(s.name)}</option>`);
  });
  sPicker.innerHTML = sOpts.join("");
}

async function reloadBootstrap() {
  const b = await api("/api/studio/bootstrap");
  state.bootstrap = b;
  state.seriesList = b.series || [];
  renderVoiceAndCatalogSelects(b);
  renderSeriesList();
  renderActiveSeriesBanner();
  return b;
}

function bindEvents() {
  // Page switcher
  document.querySelectorAll(".page-tab").forEach((btn) => {
    btn.onclick = () => switchPage(btn.dataset.page);
  });
  $("#gotoSeriesBtn").onclick = () => {
    const sid = $("#activeSeriesSelect").value;
    const found = state.seriesList.find((s) => s.series_id === sid) || state.seriesList[0] || state.bootstrap?.default_series;
    if (found) loadSeriesIntoEditor(found);
    switchPage("series");
  };

  $("#activeSeriesSelect").onchange = async (e) => {
    await applySeriesToNewEpisode(e.target.value);
  };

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

  // Board tabs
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

  const playBgmValue = async (val, moodId) => {
    if (!val || val === "none") return;
    const mood = state.bootstrap.moods.find((m) => m.id === moodId) || state.bootstrap.moods[0];
    const src = val === "auto" ? mood.bgm_src : val;
    if (!src) return;
    const player = $("#auditionPlayer");
    player.src = `/api/studio/assets/preview?src=${encodeURIComponent(src)}`;
    await player.play();
  };

  $("#previewBgmBtn").onclick = () => playBgmValue($("#bgmSelect").value, state.plan.mood);
  $("#previewSeriesBgmBtn").onclick = () => playBgmValue($("#seriesBgm").value, state.editingSeries?.mood || "cinematic");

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
    if (state.gaps && state.gaps.ready) startProduction(false);
    else switchTab("materials");
  };
  $("#producePreviewBtn").onclick = () => startProduction(true);
  $("#produceFinalBtn").onclick = () => startProduction(false);
  $("#cancelJobBtn").onclick = async () => {
    if (state.activeJobId) await api(`/api/studio/jobs/${state.activeJobId}/cancel`, { method: "POST" });
  };
  $("#reviseFromResultBtn").onclick = () => switchTab("materials");

  // New episode
  $("#newProjectBtn").onclick = () => applySeriesToNewEpisode(state.plan?.series_id || "");

  // Series editor events
  $("#newSeriesBtn").onclick = () => loadSeriesIntoEditor(structuredClone(state.bootstrap.default_series));
  $("#addCharacterBtn").onclick = () => {
    if (!state.editingSeries) return;
    if (!Array.isArray(state.editingSeries.characters)) state.editingSeries.characters = [];
    const num = state.editingSeries.characters.length + 1;
    state.editingSeries.characters.push({
      id: `tokoh-${Math.random().toString(16).slice(2, 8)}`,
      name: `Tokoh ${num}`,
      role: "Co-Host / Narasumber",
      personality: "Ramah dan antusias",
      photo_src: "",
      voice_id: state.editingSeries.voice_id || "tutur-f1",
      voice_sample_src: "",
    });
    renderSeriesCharacters();
  };

  const uploadSeriesAsset = async (file, tags, onDone) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("tags", tags);
    const res = await api("/api/studio/assets/upload", { method: "POST", body: fd });
    onDone(res.asset);
  };

  $("#uploadSeriesBgmInput").onchange = async (e) => {
    const f = e.target.files?.[0];
    if (!f) return;
    try {
      await uploadSeriesAsset(f, "series-bgm music", async (asset) => {
        await reloadBootstrap();
        if (state.editingSeries) state.editingSeries.bgm = asset.src;
        $("#seriesBgm").value = asset.src;
        $("#seriesSaveStatus").textContent = "Musik tema diunggah! Jangan lupa Simpan Serial.";
      });
    } catch (err) {
      alert(err.message);
    }
  };

  $("#uploadSeriesLogoInput").onchange = async (e) => {
    const f = e.target.files?.[0];
    if (!f) return;
    try {
      await uploadSeriesAsset(f, "series-logo", (asset) => {
        state.editingSeries.logo_src = asset.src;
        renderSeriesPillsAndAssets();
      });
    } catch (err) {
      alert(err.message);
    }
  };
  $("#clearSeriesLogoBtn").onclick = () => {
    state.editingSeries.logo_src = "";
    renderSeriesPillsAndAssets();
  };

  $("#uploadSeriesCoverInput").onchange = async (e) => {
    const f = e.target.files?.[0];
    if (!f) return;
    try {
      await uploadSeriesAsset(f, "series-cover", (asset) => {
        state.editingSeries.cover_src = asset.src;
        state.editingSeries.cover_kind = asset.type;
        renderSeriesPillsAndAssets();
      });
    } catch (err) {
      alert(err.message);
    }
  };
  $("#clearSeriesCoverBtn").onclick = () => {
    state.editingSeries.cover_src = "";
    state.editingSeries.cover_kind = "";
    renderSeriesPillsAndAssets();
  };

  $("#uploadSeriesClosingInput").onchange = async (e) => {
    const f = e.target.files?.[0];
    if (!f) return;
    try {
      await uploadSeriesAsset(f, "series-closing", (asset) => {
        state.editingSeries.closing_src = asset.src;
        state.editingSeries.closing_kind = asset.type;
        renderSeriesPillsAndAssets();
      });
    } catch (err) {
      alert(err.message);
    }
  };
  $("#clearSeriesClosingBtn").onclick = () => {
    state.editingSeries.closing_src = "";
    state.editingSeries.closing_kind = "";
    renderSeriesPillsAndAssets();
  };

  $("#seriesForm").onsubmit = async (e) => {
    e.preventDefault();
    $("#seriesSaveStatus").textContent = "Menyimpan…";
    try {
      const payload = collectSeriesForm();
      const res = await api("/api/studio/series", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ series: payload }),
      });
      await reloadBootstrap();
      loadSeriesIntoEditor(res.series);
      $("#seriesSaveStatus").textContent = "✓ Brief & Properti Serial tersimpan!";
    } catch (err) {
      $("#seriesSaveStatus").textContent = `Gagal menyimpan: ${err.message}`;
    }
  };

  $("#useSeriesNowBtn").onclick = async () => {
    try {
      const payload = collectSeriesForm();
      const res = await api("/api/studio/series", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ series: payload }),
      });
      await reloadBootstrap();
      loadSeriesIntoEditor(res.series);
      await applySeriesToNewEpisode(res.series.series_id);
      switchPage("studio");
    } catch (err) {
      alert(err.message);
    }
  };

  $("#deleteSeriesBtn").onclick = async () => {
    const sid = state.editingSeries?.series_id;
    if (!sid || !confirm(`Hapus serial "${state.editingSeries.name}"?`)) return;
    await api(`/api/studio/series/${encodeURIComponent(sid)}`, { method: "DELETE" });
    await reloadBootstrap();
    loadSeriesIntoEditor(state.seriesList[0] || structuredClone(state.bootstrap.default_series));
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
        list.innerHTML = `<p class="muted">Belum ada episode tersimpan.</p>`;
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
            switchPage("studio");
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
      if (!curModel || defaultModelSet.has(curModel)) $("#llmModel").value = d.model;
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
      const res = await api("/api/studio/settings");
      const s = res.settings;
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
      await reloadBootstrap();
      renderMaterials();
      aiModal.close();
    } catch (err) {
      $("#testLlmResult").textContent = `Gagal menyimpan: ${err.message}`;
    }
  };
}

async function init() {
  bindEvents();
  const boot = await reloadBootstrap();
  $("#llmStatusPill").textContent = boot.llm.label;
  state.plan = structuredClone(boot.default_plan);
  loadSeriesIntoEditor(state.seriesList[0] || boot.default_series);
  renderChat();
  renderPlan();
  renderMaterials();
}

init().catch((err) => {
  $("#llmStatusPill").textContent = "Gagal memuat";
  console.error(err);
});
