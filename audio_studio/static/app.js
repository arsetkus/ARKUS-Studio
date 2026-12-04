const $ = (id) => document.getElementById(id);

let voicesCache = [];
let recordedBlob = null;
let mediaRecorder = null;
let recChunks = [];
let recStream = null;
let recTimerHandle = null;
let recStartTs = 0;

// Tabs
document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    $(`tab-${btn.dataset.tab}`).classList.add("active");
  });
});

async function api(url, opts = {}) {
  const res = await fetch(url, opts);
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
  return data;
}

function drawWaveform(peaks = []) {
  const canvas = $("waveCanvas");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  if (!peaks.length) return;
  const barW = canvas.width / peaks.length;
  const mid = canvas.height / 2;
  ctx.fillStyle = "#2dd4bf";
  peaks.forEach((p, idx) => {
    const h = Math.max(3, p * (canvas.height - 10));
    ctx.fillRect(idx * barW + 1, mid - h / 2, Math.max(2, barW - 2), h);
  });
}

async function refreshCapabilitiesAndVoices() {
  const [caps, vData] = await Promise.all([api("/api/v1/capabilities"), api("/api/v1/voices")]);
  voicesCache = vData.voices || [];

  const pills = [];
  const eng = caps.engines || {};
  pills.push(`<span class="pill ${eng.tutur?.available ? "ok" : ""}">Tutur ONNX: ${eng.tutur?.available ? "Siap (<1s)" : "Off"}</span>`);
  pills.push(`<span class="pill ${eng.audio8_clone?.available ? "ok" : ""}">Audio8 Clone: ${eng.audio8_clone?.available ? "Siap" : "Off"}</span>`);
  pills.push(`<span class="pill ok">Dialek Minang: Aktif</span>`);
  $("statusPills").innerHTML = pills.join("");

  const populate = (sel, items) => {
    const prev = sel.value;
    sel.innerHTML = items
      .map((v) => `<option value="${v.id}" ${v.available ? "" : "disabled"}>${v.name}${v.available ? "" : " [Belum siap]"}</option>`)
      .join("");
    if (prev && items.some((v) => v.id === prev)) sel.value = prev;
  };
  populate($("voiceSelect"), voicesCache);
  populate($("batchVoiceSelect"), voicesCache);

  const cloneVoices = voicesCache.filter((v) => v.engine === "audio8" && v.available);
  populate($("workshopSourceSelect"), cloneVoices);
}

let previewDebounce = null;
async function updateMinangPreview() {
  const text = $("ttsText").value.trim();
  if (!text) return;
  const dialect = $("dialectSelect").value;
  const mode = dialect === "id" ? "id" : $("dialectModeSelect").value;
  try {
    const res = await api("/api/v1/dialect/minang", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, dialect: dialect === "id" ? "padang" : dialect, mode }),
    });
    $("minangSpokenPreview").textContent = res.minang_text;
    $("minangIpaPreview").textContent = res.piper_markup;
  } catch (_) {}
}

["ttsText", "dialectSelect", "dialectModeSelect"].forEach((id) => {
  $(id).addEventListener("input", () => {
    clearTimeout(previewDebounce);
    previewDebounce = setTimeout(updateMinangPreview, 180);
  });
});

$("speedRange").oninput = () => ($("speedVal").textContent = `${Number($("speedRange").value).toFixed(2)}×`);
$("pitchRange").oninput = () => ($("pitchVal").textContent = `${Number($("pitchRange").value).toFixed(1)} st`);
$("noiseRange").oninput = () => ($("noiseVal").textContent = `${Number($("noiseRange").value).toFixed(2)}`);

$("sampleIdBtn").onclick = () => {
  $("ttsText").value = "Selamat datang di ARKUS Audio Studio. Kualitas suara lokal yang jernih dan siap untuk produksi video.";
  $("dialectSelect").value = "id";
  updateMinangPreview();
};
$("sampleMinangBtn").onclick = () => {
  $("ttsText").value = "Halo teman-teman, apa kabar? Saya tidak mau pulang sekarang karena pemandangan di kampung sangat bagus sekali.";
  $("dialectSelect").value = "padang";
  $("dialectModeSelect").value = "auto";
  updateMinangPreview();
};

$("generateBtn").onclick = async () => {
  const text = $("ttsText").value.trim();
  if (!text) return;
  $("generateBtn").disabled = true;
  $("ttsStatus").textContent = "Mensintesis audio…";
  try {
    const res = await api("/api/v1/tts", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text,
        voice_id: $("voiceSelect").value,
        dialect: $("dialectSelect").value,
        dialect_mode: $("dialectModeSelect").value,
        speed: Number($("speedRange").value),
        pitch_semitones: Number($("pitchRange").value),
        noise_scale: Number($("noiseRange").value),
        preset: $("presetSelect").value,
        format: $("formatSelect").value,
      }),
    });
    $("playerCard").classList.remove("hidden");
    const audioUrl = `${res.audio_url}?t=${Date.now()}`;
    $("audioPlayer").src = audioUrl;
    $("audioPlayer").play().catch(() => {});
    $("downloadClipLink").href = `${res.audio_url}?download=1`;
    $("clipMetaInfo").textContent = `${res.engine.toUpperCase()} · ${res.duration_sec}s · ${res.format.toUpperCase()}`;
    drawWaveform(res.peaks || []);
    $("ttsStatus").textContent = "Selesai.";
  } catch (err) {
    $("ttsStatus").textContent = `Error: ${err.message}`;
  } finally {
    $("generateBtn").disabled = false;
  }
};

// Voice Profiles & Mic Recorder
async function refreshProfiles() {
  const data = await api("/api/v1/profiles");
  const list = $("profilesList");
  list.innerHTML = data.profiles
    .map(
      (p) => `
      <div class="list-item">
        <div>
          <strong>${p.name}</strong> <span class="pill">${p.id}</span>
          <small>${p.duration_sec}s · "${p.reference_text}"</small>
        </div>
        <div class="btn-row">
          <audio src="/api/v1/profiles/${p.id}/audio" controls style="height:30px;width:180px"></audio>
          ${p.builtin ? "" : `<button class="btn danger small" onclick="removeProfile('${p.id}')">Hapus</button>`}
        </div>
      </div>`
    )
    .join("");
}

window.removeProfile = async (id) => {
  await api(`/api/v1/profiles/${id}`, { method: "DELETE" });
  await Promise.all([refreshProfiles(), refreshCapabilitiesAndVoices()]);
};

$("refreshProfilesBtn").onclick = refreshProfiles;

$("recStartBtn").onclick = async () => {
  try {
    recStream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const ctx = new AudioContext();
    const src = ctx.createMediaStreamSource(recStream);
    const analyser = ctx.createAnalyser();
    analyser.fftSize = 256;
    src.connect(analyser);
    const dataArr = new Uint8Array(analyser.frequencyBinCount);
    const drawMeter = () => {
      if (!mediaRecorder || mediaRecorder.state !== "recording") return;
      analyser.getByteFrequencyData(dataArr);
      const avg = dataArr.reduce((a, b) => a + b, 0) / dataArr.length;
      $("recMeter").style.width = `${Math.min(100, Math.round((avg / 128) * 100))}%`;
      requestAnimationFrame(drawMeter);
    };

    recChunks = [];
    mediaRecorder = new MediaRecorder(recStream);
    mediaRecorder.ondataavailable = (e) => e.data.size && recChunks.push(e.data);
    mediaRecorder.onstop = () => {
      recordedBlob = new Blob(recChunks, { type: "audio/webm" });
      $("recPreviewAudio").src = URL.createObjectURL(recordedBlob);
      $("recPreviewAudio").classList.remove("hidden");
      recStream.getTracks().forEach((t) => t.stop());
      ctx.close();
      $("recMeter").style.width = "0%";
    };
    mediaRecorder.start();
    recStartTs = Date.now();
    $("recStartBtn").classList.add("hidden");
    $("recStopBtn").classList.remove("hidden");
    recTimerHandle = setInterval(() => {
      const s = Math.floor((Date.now() - recStartTs) / 1000);
      $("recTimer").textContent = `00:${String(s).padStart(2, "0")}`;
    }, 250);
    drawMeter();
  } catch (err) {
    $("profileStatus").textContent = `Mic error: ${err.message}`;
  }
};

$("recStopBtn").onclick = () => {
  clearInterval(recTimerHandle);
  if (mediaRecorder && mediaRecorder.state === "recording") mediaRecorder.stop();
  $("recStartBtn").classList.remove("hidden");
  $("recStopBtn").classList.add("hidden");
};

$("saveProfileBtn").onclick = async () => {
  const file = $("profileFileInput").files[0] || recordedBlob;
  if (!file) return ($("profileStatus").textContent = "Rekam suara atau pilih file audio dulu.");
  const fd = new FormData();
  fd.append("profile_id", $("profileIdInput").value.trim() || "suara-saya");
  fd.append("name", $("profileNameInput").value.trim() || "Suara Saya");
  fd.append("reference_text", $("profileRefText").value.trim());
  fd.append("dialect_hint", $("profileDialectHint").value);
  fd.append("audio", file, file.name || "recording.webm");

  $("saveProfileBtn").disabled = true;
  $("profileStatus").textContent = "Memproses & menormalisasi suara…";
  try {
    await api("/api/v1/profiles", { method: "POST", body: fd });
    $("profileStatus").textContent = "Profil suara tersimpan dan siap dipakai!";
    await Promise.all([refreshProfiles(), refreshCapabilitiesAndVoices()]);
  } catch (err) {
    $("profileStatus").textContent = `Gagal: ${err.message}`;
  } finally {
    $("saveProfileBtn").disabled = false;
  }
};

// Tutur Dissection & Custom Models
async function loadTuturDissect() {
  const [dissect, modelsData] = await Promise.all([api("/api/v1/models/tutur-dissect"), api("/api/v1/models")]);
  const m = dissect.model || {};
  const ipaFlags = Object.entries(m.minang_ipa_support || {})
    .map(([k, ok]) => `<span class="pill ${ok ? "ok" : ""}">${k}: ${ok ? "✓" : "✗"}</span>`)
    .join("");
  const stages = (dissect.pipeline_stages || [])
    .map((s) => `<div class="kv"><span>${s.stage}</span><div>${s.detail}</div></div>`)
    .join("");
  $("tuturDissectBox").innerHTML = `
    <p class="hint">${dissect.why_cannot_swap_wav_directly}</p>
    <div class="kv-grid">
      <div class="kv"><span>Arsitektur</span><strong>${m.architecture || "-"}</strong></div>
      <div class="kv"><span>Ukuran Model</span><strong>${m.file_size_mb || "-"} MB (${m.sample_rate || 22050} Hz)</strong></div>
      <div class="kv"><span>Jumlah Speaker</span><strong>${m.num_speakers || 4} speaker (sid 0..3)</strong></div>
      <div class="kv"><span>Phoneme IDs</span><strong>${m.phoneme_count || 0} simbol IPA (${m.espeak_voice || "id"})</strong></div>
    </div>
    <h3 class="subhead">4 Tahap Pipeline Tutur (faisalburhanudin/tutur)</h3>
    ${stages}
    <h3 class="subhead">Dukungan Fonem IPA Minang di Model Tutur</h3>
    <div class="btn-row">${ipaFlags}</div>
  `;

  $("customModelsList").innerHTML = (modelsData.models || []).length
    ? modelsData.models
        .map(
          (cm) => `
          <div class="list-item">
            <div>
              <strong>${cm.name}</strong> <span class="pill">${cm.file_size_mb} MB</span>
              <small>${cm.id} · ${cm.num_speakers} speaker · ${cm.sample_rate} Hz</small>
            </div>
            <button class="btn danger small" onclick="removeCustomModel('${cm.id}')">Hapus</button>
          </div>`
        )
        .join("")
    : `<p class="hint">Belum ada model .onnx kustom terpasang.</p>`;
}

window.removeCustomModel = async (id) => {
  await api(`/api/v1/models/${id}`, { method: "DELETE" });
  await Promise.all([loadTuturDissect(), refreshCapabilitiesAndVoices()]);
};

$("importModelBtn").onclick = async () => {
  const onnx = $("customOnnxFile").files[0];
  const cfg = $("customJsonFile").files[0];
  if (!onnx || !cfg) return ($("modelImportStatus").textContent = "Pilih file .onnx dan .onnx.json.");
  const fd = new FormData();
  fd.append("model_id", $("customModelId").value.trim() || "custom-tutur");
  fd.append("name", $("customModelName").value.trim() || "Custom Tutur");
  fd.append("onnx_file", onnx);
  fd.append("config_file", cfg);
  $("importModelBtn").disabled = true;
  $("modelImportStatus").textContent = "Memvalidasi ONNX…";
  try {
    await api("/api/v1/models/import", { method: "POST", body: fd });
    $("modelImportStatus").textContent = "Model ONNX berhasil dipasang!";
    await Promise.all([loadTuturDissect(), refreshCapabilitiesAndVoices()]);
  } catch (err) {
    $("modelImportStatus").textContent = `Gagal: ${err.message}`;
  } finally {
    $("importModelBtn").disabled = false;
  }
};

$("buildBundleBtn").onclick = async () => {
  const src = $("workshopSourceSelect").value;
  if (!src) return ($("workshopStatus").textContent = "Buat atau pilih Profil Suara terlebih dahulu.");
  $("buildBundleBtn").disabled = true;
  $("workshopStatus").textContent = "Menghasilkan dataset WAV + skrip training (butuh ~1-2 menit dengan Audio8)…";
  try {
    const res = await api("/api/v1/workshop/bundle", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        voice_name: $("workshopVoiceName").value.trim() || "tutur-saya",
        source_voice_id: src,
        use_minang_prompts: true,
        max_prompts: 6,
      }),
    });
    $("workshopStatus").textContent = `Bundle siap (${res.clip_count} klip).`;
    $("workshopDownloadBox").innerHTML = `<a class="btn primary small" href="${res.download_url}">Unduh ${res.bundle_id}.zip</a>`;
  } catch (err) {
    $("workshopStatus").textContent = `Gagal: ${err.message}`;
  } finally {
    $("buildBundleBtn").disabled = false;
  }
};

// Batch Queue
$("runBatchBtn").onclick = async () => {
  $("runBatchBtn").disabled = true;
  $("batchStatus").textContent = "Mengirim antrean batch…";
  $("batchResultBox").innerHTML = "";
  try {
    const job = await api("/api/v1/tts/batch", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        script: $("batchScriptInput").value,
        voice_id: $("batchVoiceSelect").value,
        dialect: $("batchDialectSelect").value,
        gap_seconds: Number($("batchGapInput").value),
      }),
    });

    let current = job;
    while (current.status === "queued" || current.status === "running") {
      $("batchStatus").textContent = current.message || `${current.completed_cues}/${current.total_cues}`;
      await new Promise((r) => setTimeout(r, 450));
      current = await api(`/api/v1/jobs/${job.job_id}`);
    }
    if (current.status !== "completed") throw new Error(current.error || current.status);

    const m = current.manifest;
    $("batchStatus").textContent = `Selesai · Total durasi ${m.total_duration_sec}s`;
    $("batchResultBox").innerHTML = `
      <div class="player-card">
        <div class="btn-row">
          <a class="btn primary small" href="${m.stitched_audio_url}?download=1">Unduh Gabungan (stitched.wav)</a>
          <a class="btn ghost small" href="${m.srt_url}" download="subtitles.srt">Unduh SRT</a>
          <a class="btn ghost small" href="${m.vtt_url}" download="subtitles.vtt">Unduh VTT</a>
        </div>
        <audio src="${m.stitched_audio_url}" controls></audio>
        <div class="stack-list">
          ${m.cues
            .map(
              (c) => `
              <div class="list-item">
                <div><strong>${c.id}</strong> (${c.start_sec}s – ${c.end_sec}s)<small>${c.spoken_text}</small></div>
                <audio src="${c.audio_url}" controls style="height:28px;width:160px"></audio>
              </div>`
            )
            .join("")}
        </div>
      </div>`;
  } catch (err) {
    $("batchStatus").textContent = `Error: ${err.message}`;
  } finally {
    $("runBatchBtn").disabled = false;
  }
};

// Boot
Promise.all([refreshCapabilitiesAndVoices(), refreshProfiles(), loadTuturDissect(), updateMinangPreview()]);
