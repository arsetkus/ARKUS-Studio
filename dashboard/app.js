"use strict";
const $ = (id) => document.getElementById(id);
const editor = $("json-editor");
const input = $("file");
const state = {
  templates: [],
  panel: "",
  scene: 0,
  layer: -1,
  scrubberTime: 0,
  jobs: "",
  selectedJob: "",
  preferredJob: "",
  dirty: false,
  history: [],
  future: [],
  capabilities: null,
  frameUrl: "",
  frameTimer: null,
  activeScriptJob: "",
  sse: null,
};
const label = {queued:"Dalam antrean", rendering:"Sedang render", completed:"Selesai", failed:"Gagal", cancelled:"Dibatalkan"};
const layerTypeNames = {text:"Teks", subtitle:"Subtitle", shape:"Bentuk", image:"Gambar", video:"Video", audio:"Audio", waveform:"Waveform", counter:"Counter"};

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

async function api(path, body, method) {
  const options = body === undefined && !method ? {} : {
    method: method || "POST",
    headers: body !== undefined ? {"Content-Type":"application/json"} : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  };
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) {
    const error = data.error || {};
    throw new Error([error.location === "$" ? "" : error.location, error.message || response.statusText].filter(Boolean).join(" · "));
  }
  return data;
}

function report(error) {
  const node = state.panel === "editor" ? $("editor-status") : $("global-status");
  node.textContent = error.message || String(error);
  node.classList.add("status-error");
  node.hidden = false;
}

function status(message) {
  const node = $("editor-status");
  node.textContent = message;
  node.classList.remove("status-error");
}

function syncUndoButtons() {
  $("undo-btn").disabled = !state.history.length;
  $("redo-btn").disabled = !state.future.length;
}

function pushHistory(snapshot) {
  if (!snapshot) return;
  if (state.history.at(-1) === snapshot) return;
  state.history.push(snapshot);
  if (state.history.length > 40) state.history.shift();
  state.future = [];
  syncUndoButtons();
}

function commitProject(data, message, recordHistory = true) {
  const prev = editor.value;
  if ("duration" in data || true) {
    data.duration = data.scenes.reduce((total, scene) => total + Math.round(scene.duration * data.fps), 0) / data.fps;
  }
  const next = JSON.stringify(data, null, 2);
  if (recordHistory && prev && prev !== next) pushHistory(prev);
  editor.value = next;
  state.dirty = true;
  fillScene();
  if (message) status(message);
}

function undo() {
  if (!state.history.length) return;
  state.future.push(editor.value);
  editor.value = state.history.pop();
  syncUndoButtons();
  fillScene();
  status("Perubahan diurungkan.");
}

function redo() {
  if (!state.future.length) return;
  state.history.push(editor.value);
  editor.value = state.future.pop();
  syncUndoButtons();
  fillScene();
  status("Perubahan diulangi.");
}

function globalTimestampForScene(data, sceneIdx, localTime) {
  let acc = 0;
  for (let i = 0; i < sceneIdx; i++) acc += Number(data.scenes[i].duration || 0);
  return acc + Number(localTime || 0);
}

function scheduleFramePreview(delay = 320) {
  clearTimeout(state.frameTimer);
  if (state.panel !== "editor") return;
  state.frameTimer = setTimeout(() => renderStageFrame().catch(() => {}), delay);
}

async function renderStageFrame() {
  if (!editor.value) return;
  let data;
  try { data = dataset(true); } catch { return; }
  const ts = globalTimestampForScene(data, state.scene, state.scrubberTime);
  try {
    const response = await fetch("/api/preview/frame?t=" + ts.toFixed(3), {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(data),
    });
    if (!response.ok) return;
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    if (state.frameUrl) URL.revokeObjectURL(state.frameUrl);
    state.frameUrl = url;
    const img = $("stage-frame-img");
    img.src = url;
    img.hidden = false;
  } catch { /* silent background frame preview error */ }
}

function renderStageOverlay(data, scene) {
  const canvas = $("stage-canvas");
  const overlay = $("stage-overlay");
  const w = data.resolution?.width || 1920;
  const h = data.resolution?.height || 1080;
  canvas.style.aspectRatio = `${w} / ${h}`;
  canvas.style.background = scene.background || data.background || "#111111";

  const t = state.scrubberTime;
  const dur = Number(scene.duration || 5);
  const boxes = [];
  (scene.layers || []).forEach((layer, idx) => {
    if (layer.type === "audio") return;
    const start = layer.start ?? 0;
    const end = layer.end ?? dur;
    if (t < start || t > end) return;

    const isTextLike = ["text", "subtitle", "counter"].includes(layer.type);
    const defaultX = layer.type === "subtitle" ? 0.5 : 0;
    const defaultY = layer.type === "subtitle" ? 0.875 : 0;
    let lx = layer.x ?? defaultX;
    let ly = layer.y ?? defaultY;
    let lw = layer.width ?? (isTextLike ? (layer.maxWidth || 0.45) : 0.2);
    let lh = layer.height ?? (isTextLike ? Math.max(0.06, (layer.size || 0.05) * 1.6) : 0.2);

    const align = layer.align || (layer.type === "subtitle" ? "center" : "left");
    if (isTextLike) {
      if (align === "center") lx -= lw / 2;
      else if (align === "right") lx -= lw;
    }

    const box = element("div", undefined, "stage-box" + (state.layer === idx ? " selected" : ""));
    box.style.left = (lx * 100) + "%";
    box.style.top = (ly * 100) + "%";
    box.style.width = Math.max(4, lw * 100) + "%";
    box.style.height = Math.max(4, lh * 100) + "%";
    if (layer.type === "shape" && layer.kind === "circle") box.style.borderRadius = "50%";

    const tag = element("span", `${layerTypeNames[layer.type] || layer.type} #${idx + 1}`, "stage-box-label");
    box.append(tag);

    if (isTextLike && $("stage-frame-img").hidden) {
      const preview = element("div", layer.content || String(layer.from ?? ""), "stage-box-text");
      preview.style.color = layer.color || "#FFFFFF";
      preview.style.fontSize = Math.max(10, Math.round((layer.size || 0.05) * 260)) + "px";
      preview.style.textAlign = align;
      box.append(preview);
    }

    box.addEventListener("pointerdown", (ev) => {
      if (ev.target.classList.contains("stage-handle")) return;
      ev.stopPropagation();
      selectLayer(idx, false);
      const rect = canvas.getBoundingClientRect();
      const startX = ev.clientX;
      const startY = ev.clientY;
      const origX = layer.x ?? defaultX;
      const origY = layer.y ?? defaultY;
      const snap = editor.value;
      const onMove = (moveEv) => {
        const dx = (moveEv.clientX - startX) / rect.width;
        const dy = (moveEv.clientY - startY) / rect.height;
        layer.x = Number(Math.max(-1, Math.min(2, origX + dx)).toFixed(3));
        layer.y = Number(Math.max(-1, Math.min(2, origY + dy)).toFixed(3));
        box.style.left = (((layer.x - (isTextLike ? (align === "center" ? lw / 2 : align === "right" ? lw : 0) : 0)) * 100)) + "%";
        box.style.top = (layer.y * 100) + "%";
      };
      const onUp = () => {
        window.removeEventListener("pointermove", onMove);
        window.removeEventListener("pointerup", onUp);
        if (editor.value !== JSON.stringify(data, null, 2)) {
          pushHistory(snap);
          commitProject(data, `Posisi ${layerTypeNames[layer.type]} diperbarui.`, false);
          scheduleFramePreview(150);
        }
      };
      window.addEventListener("pointermove", onMove);
      window.addEventListener("pointerup", onUp);
    });

    if (!isTextLike) {
      const handle = element("div", undefined, "stage-handle");
      handle.addEventListener("pointerdown", (ev) => {
        ev.stopPropagation();
        selectLayer(idx, false);
        const rect = canvas.getBoundingClientRect();
        const startX = ev.clientX;
        const startY = ev.clientY;
        const origW = layer.width ?? 0.2;
        const origH = layer.height ?? 0.2;
        const snap = editor.value;
        const onMove = (moveEv) => {
          const dx = (moveEv.clientX - startX) / rect.width;
          const dy = (moveEv.clientY - startY) / rect.height;
          layer.width = Number(Math.max(0.02, Math.min(2, origW + dx)).toFixed(3));
          layer.height = Number(Math.max(0.02, Math.min(2, origH + dy)).toFixed(3));
          box.style.width = (layer.width * 100) + "%";
          box.style.height = (layer.height * 100) + "%";
        };
        const onUp = () => {
          window.removeEventListener("pointermove", onMove);
          window.removeEventListener("pointerup", onUp);
          if (editor.value !== JSON.stringify(data, null, 2)) {
            pushHistory(snap);
            commitProject(data, `Ukuran ${layerTypeNames[layer.type]} diperbarui.`, false);
            scheduleFramePreview(150);
          }
        };
        window.addEventListener("pointermove", onMove);
        window.addEventListener("pointerup", onUp);
      });
      box.append(handle);
    }
    boxes.push(box);
  });
  overlay.replaceChildren(...boxes);
}

function renderTimeline(scene) {
  const dur = Math.max(0.1, Number(scene.duration || 5));
  const tracks = (scene.layers || []).map((layer, idx) => {
    const start = layer.start ?? 0;
    const end = layer.end ?? dur;
    const row = element("div", undefined, "tl-row" + (state.layer === idx ? " selected" : ""));
    const labelText = layer.content ? layer.content.replace(/\n/g, " ") : (layer.src || layerTypeNames[layer.type]);
    row.append(element("span", `${layerTypeNames[layer.type] || layer.type}: ${labelText}`, "tl-name"));
    const wrap = element("div", undefined, "tl-bar-wrap");
    const bar = element("div", undefined, "tl-bar");
    bar.style.left = ((start / dur) * 100) + "%";
    bar.style.width = (Math.max(1, ((end - start) / dur) * 100)) + "%";
    wrap.append(bar);
    row.append(wrap);
    row.addEventListener("click", () => selectLayer(idx, true));
    return row;
  });
  $("timeline-tracks").replaceChildren(...(tracks.length ? tracks : [element("p", "Belum ada layer di scene ini.", "muted")]));
}

function renderLayerList(data, scene) {
  const layers = scene.layers || [];
  $("layer-count").textContent = layers.length;
  if (state.layer >= layers.length) state.layer = layers.length - 1;
  const rows = layers.map((layer, idx) => {
    const item = element("div", undefined, "layer-item" + (state.layer === idx ? " selected" : ""));
    const meta = element("div", undefined, "layer-item-meta");
    const title = layer.content ? layer.content.replace(/\n/g, " ") : (layer.src || layer.kind || layerTypeNames[layer.type]);
    meta.append(
      element("strong", `${idx + 1}. ${layerTypeNames[layer.type] || layer.type}`),
      element("small", `${title} · ${(layer.start ?? 0).toFixed(1)}s–${(layer.end ?? scene.duration).toFixed(1)}s`)
    );
    const btns = element("div", undefined, "layer-item-btns");
    const up = element("button", "↑"); up.type = "button"; up.title = "Naikkan"; up.disabled = idx === 0;
    const down = element("button", "↓"); down.type = "button"; down.title = "Turunkan"; down.disabled = idx === layers.length - 1;
    const del = element("button", "✕"); del.type = "button"; del.title = "Hapus layer";
    up.addEventListener("click", (e) => { e.stopPropagation(); moveLayer(idx, -1); });
    down.addEventListener("click", (e) => { e.stopPropagation(); moveLayer(idx, 1); });
    del.addEventListener("click", (e) => { e.stopPropagation(); deleteLayer(idx); });
    btns.append(up, down, del);
    item.append(meta, btns);
    item.addEventListener("click", () => selectLayer(idx, false));
    return item;
  });
  $("layer-list").replaceChildren(...(rows.length ? rows : [element("p", "Belum ada layer.", "muted")]));
  renderLayerInspector(data, scene);
}

function makeField(labelText, control) {
  const wrap = element("div");
  const lbl = element("label", labelText);
  wrap.append(lbl, control);
  return wrap;
}

function makeNumInput(val, min, max, step, onChange) {
  const inp = element("input");
  inp.type = "number";
  if (min !== undefined) inp.min = min;
  if (max !== undefined) inp.max = max;
  if (step !== undefined) inp.step = step;
  inp.value = val ?? "";
  inp.addEventListener("change", () => onChange(Number(inp.value)));
  return inp;
}

function makeSelect(options, current, onChange) {
  const sel = element("select");
  for (const [val, text] of options) {
    const opt = new Option(text, val);
    if (String(val) === String(current)) opt.selected = true;
    sel.append(opt);
  }
  sel.addEventListener("change", () => onChange(sel.value));
  return sel;
}

function renderLayerInspector(data, scene) {
  const container = $("layer-inspector");
  const layer = (scene.layers || [])[state.layer];
  if (!layer) {
    container.replaceChildren(element("p", "Pilih layer untuk mengedit properti.", "muted"));
    return;
  }
  const dur = Number(scene.duration || 5);
  const update = (mutator, msg = "Layer diperbarui.") => {
    mutator(layer);
    commitProject(data, msg);
    scheduleFramePreview();
  };

  const grid = element("div", undefined, "fields");
  grid.append(
    makeField("Mulai (s)", makeNumInput(layer.start ?? 0, 0, dur, 0.05, (v) => update((l) => {
      l.start = Math.max(0, Math.min(v, (l.end ?? dur) - 0.05));
    }))),
    makeField("Selesai (s)", makeNumInput(layer.end ?? dur, 0.05, dur, 0.05, (v) => update((l) => {
      l.end = Math.min(dur, Math.max(v, (l.start ?? 0) + 0.05));
    })))
  );

  if (layer.type !== "audio") {
    grid.append(
      makeField("X (0–1)", makeNumInput(layer.x ?? (layer.type === "subtitle" ? 0.5 : 0), -1, 2, 0.01, (v) => update((l) => { l.x = v; }))),
      makeField("Y (0–1)", makeNumInput(layer.y ?? (layer.type === "subtitle" ? 0.875 : 0), -1, 2, 0.01, (v) => update((l) => { l.y = v; }))),
      makeField("Opacity", makeNumInput(layer.opacity ?? 1, 0, 1, 0.05, (v) => update((l) => { l.opacity = v; }))),
      makeField("Animasi", makeSelect([["none","Tanpa animasi"],["fadeIn","Fade In"],["rise","Rise"],["slideLeft","Slide Left"]],
        layer.animation || "none", (v) => update((l) => { l.animation = v; })))
    );
  }

  const root = element("div");
  root.append(element("h2", `Properti ${layerTypeNames[layer.type] || layer.type}`));

  if (["text", "subtitle"].includes(layer.type)) {
    const ta = element("textarea");
    ta.value = layer.content || "";
    ta.addEventListener("change", () => update((l) => { l.content = ta.value || "Teks"; }));
    root.append(makeField("Konten teks", ta));
    const fontOpts = (state.capabilities?.fonts || ["regular", "bold", "light", "mono"]).map((f) => [f, f]);
    grid.append(
      makeField("Ukuran (proporsi)", makeNumInput(layer.size ?? (layer.type === "subtitle" ? 0.045 : 0.07), 0.01, 0.35, 0.005, (v) => update((l) => { l.size = v; }))),
      makeField("Font", makeSelect(fontOpts, layer.font || (layer.type === "subtitle" ? "bold" : "regular"), (v) => update((l) => { l.font = v; }))),
      makeField("Perataan", makeSelect([["left","Kiri"],["center","Tengah"],["right","Kanan"]], layer.align || (layer.type === "subtitle" ? "center" : "left"), (v) => update((l) => { l.align = v; }))),
      makeField("Max lebar (opsional)", makeNumInput(layer.maxWidth ?? "", 0.05, 1.5, 0.05, (v) => update((l) => {
        if (v > 0) l.maxWidth = v; else delete l.maxWidth;
      })))
    );
    const col = element("input"); col.type = "color"; col.value = layer.color || "#FFFFFF";
    col.addEventListener("change", () => update((l) => { l.color = col.value; }));
    grid.append(makeField("Warna teks", col));
  } else if (layer.type === "shape") {
    const col = element("input"); col.type = "color"; col.value = layer.color || "#F4C66C";
    col.addEventListener("change", () => update((l) => { l.color = col.value; }));
    grid.append(
      makeField("Lebar", makeNumInput(layer.width, 0.004, 2, 0.01, (v) => update((l) => { l.width = v; }))),
      makeField("Tinggi", makeNumInput(layer.height, 0.004, 2, 0.01, (v) => update((l) => { l.height = v; }))),
      makeField("Bentuk", makeSelect([["rect","Persegi"],["circle","Lingkaran"]], layer.kind || "rect", (v) => update((l) => { l.kind = v; }))),
      makeField("Gaya", makeSelect([["fill","Isi penuh"],["stroke","Garis luar"]], layer.style || "fill", (v) => update((l) => { l.style = v; }))),
      makeField("Sudut radius", makeNumInput(layer.radius ?? 0, 0, 0.5, 0.02, (v) => update((l) => { l.radius = v; }))),
      makeField("Warna", col)
    );
  } else if (["image", "video"].includes(layer.type)) {
    grid.append(
      makeField("Lebar", makeNumInput(layer.width, 0.004, 2, 0.01, (v) => update((l) => { l.width = v; }))),
      makeField("Tinggi", makeNumInput(layer.height, 0.004, 2, 0.01, (v) => update((l) => { l.height = v; }))),
      makeField("Fit", makeSelect([["cover","Cover"],["contain","Contain"],["stretch","Stretch"]], layer.fit || "cover", (v) => update((l) => { l.fit = v; })))
    );
    if (layer.type === "image") {
      grid.append(makeField("Zoom Ken Burns", makeNumInput(layer.zoom ?? 1, 0.7, 2.0, 0.02, (v) => update((l) => { l.zoom = v; }))));
    } else {
      grid.append(
        makeField("Offset video (s)", makeNumInput(layer.offset ?? 0, 0, 300, 0.1, (v) => update((l) => { l.offset = v; }))),
        makeField("Volume audio", makeNumInput(layer.volume ?? 0, 0, 2, 0.1, (v) => update((l) => { l.volume = v; }))),
        makeField("Kecepatan", makeNumInput(layer.speed ?? 1, 0.25, 4, 0.25, (v) => update((l) => { l.speed = v; })))
      );
    }
  } else if (layer.type === "counter") {
    const tpl = element("input"); tpl.value = layer.content || "{value}";
    tpl.addEventListener("change", () => update((l) => { l.content = tpl.value || "{value}"; }));
    const col = element("input"); col.type = "color"; col.value = layer.color || "#FFFFFF";
    col.addEventListener("change", () => update((l) => { l.color = col.value; }));
    grid.append(
      makeField("Nilai awal", makeNumInput(layer.from, -1000000, 1000000, 1, (v) => update((l) => { l.from = v; }))),
      makeField("Nilai akhir", makeNumInput(layer.to, -1000000, 1000000, 1, (v) => update((l) => { l.to = v; }))),
      makeField("Desimal", makeNumInput(layer.decimals ?? 0, 0, 3, 1, (v) => update((l) => { l.decimals = v; }))),
      makeField("Format ({value})", tpl),
      makeField("Ukuran", makeNumInput(layer.size ?? 0.07, 0.01, 0.35, 0.005, (v) => update((l) => { l.size = v; }))),
      makeField("Warna", col)
    );
  } else if (layer.type === "audio") {
    grid.append(
      makeField("Offset (s)", makeNumInput(layer.offset ?? 0, 0, 300, 0.1, (v) => update((l) => { l.offset = v; }))),
      makeField("Volume", makeNumInput(layer.volume ?? 1, 0, 2, 0.05, (v) => update((l) => { l.volume = v; }))),
      makeField("Fade In (s)", makeNumInput(layer.fadeIn ?? 0, 0, 10, 0.1, (v) => update((l) => { l.fadeIn = v; }))),
      makeField("Fade Out (s)", makeNumInput(layer.fadeOut ?? 0, 0, 10, 0.1, (v) => update((l) => { l.fadeOut = v; }))),
      makeField("Peran", makeSelect([["music","Musik latar"],["voice","Narasi / Voice"],["sfx","Efek suara"]], layer.role || "music", (v) => update((l) => { l.role = v; })))
    );
  }

  root.append(grid);
  if (layer.type !== "audio" && layer.type !== "waveform") {
    const kfBox = element("div", undefined, "kf-box");
    const kfHead = element("div", undefined, "timeline-head");
    kfHead.append(element("strong", "Keyframes"));
    const addKf = element("button", "+ Keyframe di waktu sekarang", "secondary compact-btn");
    addKf.type = "button";
    addKf.addEventListener("click", () => update((l) => {
      const start = l.start ?? 0;
      const rel = Number(Math.max(0, state.scrubberTime - start).toFixed(2));
      const list = l.keyframes || [];
      if (!list.some((k) => Math.abs(k.time - rel) < 0.01)) {
        list.push({time: rel, x: l.x ?? 0, y: l.y ?? 0, opacity: l.opacity ?? 1});
        list.sort((a, b) => a.time - b.time);
        l.keyframes = list;
      }
    }, "Keyframe ditambahkan."));
    kfHead.append(addKf);
    kfBox.append(kfHead);
    (layer.keyframes || []).forEach((kf, kIdx) => {
      const kRow = element("div", undefined, "kf-row");
      const ti = makeNumInput(kf.time, 0, dur, 0.05, (v) => update((l) => { l.keyframes[kIdx].time = v; l.keyframes.sort((a,b)=>a.time-b.time); }));
      const xi = makeNumInput(kf.x ?? layer.x ?? 0, -1, 2, 0.01, (v) => update((l) => { l.keyframes[kIdx].x = v; }));
      const yi = makeNumInput(kf.y ?? layer.y ?? 0, -1, 2, 0.01, (v) => update((l) => { l.keyframes[kIdx].y = v; }));
      const oi = makeNumInput(kf.opacity ?? 1, 0, 1, 0.05, (v) => update((l) => { l.keyframes[kIdx].opacity = v; }));
      const rmBtn = element("button", "✕", "secondary compact-btn"); rmBtn.type = "button";
      rmBtn.addEventListener("click", () => update((l) => {
        l.keyframes.splice(kIdx, 1);
        if (!l.keyframes.length) delete l.keyframes;
      }, "Keyframe dihapus."));
      ti.title = "Waktu (s)"; xi.title = "X"; yi.title = "Y"; oi.title = "Opacity";
      kRow.append(ti, xi, yi, oi, rmBtn);
      kfBox.append(kRow);
    });
    root.append(kfBox);
  }
  container.replaceChildren(root);
}

function selectLayer(idx, switchTab = false) {
  state.layer = idx;
  if (switchTab) setInspectorTab(true);
  try {
    const data = JSON.parse(editor.value);
    const scene = data.scenes[state.scene];
    renderStageOverlay(data, scene);
    renderTimeline(scene);
    renderLayerList(data, scene);
  } catch { /* ignore invalid json while typing */ }
}

function moveLayer(idx, delta) {
  const data = dataset();
  const layers = data.scenes[state.scene].layers;
  const target = idx + delta;
  if (target < 0 || target >= layers.length) return;
  const [item] = layers.splice(idx, 1);
  layers.splice(target, 0, item);
  state.layer = target;
  commitProject(data, "Urutan layer diperbarui.");
  scheduleFramePreview();
}

function deleteLayer(idx) {
  const data = dataset();
  data.scenes[state.scene].layers.splice(idx, 1);
  if (state.layer >= data.scenes[state.scene].layers.length) state.layer = data.scenes[state.scene].layers.length - 1;
  commitProject(data, "Layer dihapus.");
  scheduleFramePreview();
}

function addLayer(kind) {
  const data = dataset();
  const scene = data.scenes[state.scene];
  const dur = Number(scene.duration || 5);
  let layer;
  if (kind === "text") {
    layer = {type:"text", content:"Judul baru", x:0.1, y:0.4, size:0.07, color:"#FFFFFF", font:"bold", animation:"rise"};
  } else if (kind === "subtitle") {
    layer = {type:"subtitle", content:"Teks subtitle", x:0.5, y:0.86, size:0.042, start:0.2, end:Math.min(dur, 3.2)};
  } else if (kind === "shape") {
    layer = {type:"shape", kind:"rect", x:0.1, y:0.2, width:0.25, height:0.15, color:"#F4C66C", style:"fill", radius:0.08};
  } else {
    layer = {type:"counter", from:0, to:100, content:"{value}%", x:0.1, y:0.45, size:0.09, color:"#56EBB3", font:"mono", start:0, end:dur};
  }
  scene.layers.push(layer);
  state.layer = scene.layers.length - 1;
  commitProject(data, `Layer ${layerTypeNames[kind]} ditambahkan.`);
  setInspectorTab(true);
  scheduleFramePreview();
}

function fillScene() {
  const data = JSON.parse(editor.value);
  if (!Array.isArray(data.scenes) || !data.scenes.length) throw new Error("Proyek memerlukan minimal satu scene.");
  state.scene = Math.min(state.scene, data.scenes.length - 1);
  $("editor-project-title").textContent = data.project || "Editor scene";
  $("project-name-input").value = data.project || "";
  $("audio-ducking").checked = Boolean(data.audioDucking);
  $("scene-select").replaceChildren(...data.scenes.map((s, i) => new Option(s.name || "Scene " + (i + 1), i)));
  $("scene-select").selectedIndex = state.scene;
  const scene = data.scenes[state.scene];
  $("scene-name").value = scene.name || "";
  $("scene-time").value = scene.duration;
  $("scene-color").value = scene.background || data.background || "#111111";
  $("scene-transition").value = scene.transition || "cut";
  $("scene-tr-dur").value = scene.transitionDuration ?? 0.45;
  $("del-scene").disabled = data.scenes.length <= 1;
  $("move-scene-left").disabled = state.scene <= 0;
  $("move-scene-right").disabled = state.scene >= data.scenes.length - 1;

  const layers = (scene.layers || []).filter((layer) => ["image", "video", "audio"].includes(layer.type));
  $("scene-media-count").textContent = layers.length ? layers.length + " layer media" : "Belum ada media di adegan.";

  const scrubber = $("stage-scrubber");
  const dur = Math.max(0.1, Number(scene.duration || 5));
  scrubber.max = dur;
  if (state.scrubberTime > dur) state.scrubberTime = 0;
  scrubber.value = state.scrubberTime;
  $("stage-time-label").textContent = state.scrubberTime.toFixed(2) + "s";
  $("stage-scene-dur").textContent = dur.toFixed(1) + "s";

  renderStageOverlay(data, scene);
  renderTimeline(scene);
  renderLayerList(data, scene);
}

function openProject(data) {
  state.history = [];
  state.future = [];
  syncUndoButtons();
  state.dirty = false;
  editor.value = JSON.stringify(data, null, 2);
  state.scene = 0;
  state.layer = (data.scenes?.[0]?.layers?.length || 0) > 0 ? 0 : -1;
  state.scrubberTime = Math.min(1.0, (data.scenes?.[0]?.duration || 1) * 0.35);
  $("render-size").value = "current";
  $("render-fps").value = "current";
  $("render-backend").value = data.export?.backend || "ffmpeg-cpu";
  $("render-codec").value = data.export?.codec || "h264";
  $("render-encoder").value = data.export?.encoder || "software";
  $("render-quality").value = data.export?.quality || 21;
  fillScene();
  status("");
  location.hash = "editor";
  scheduleFramePreview(60);
}

function confirmDiscardIfDirty() {
  if (!state.dirty || state.panel !== "editor") return true;
  return window.confirm("Perubahan proyek saat ini belum disimpan. Lanjutkan dan ganti proyek?");
}

function blankProject() {
  if (!confirmDiscardIfDirty()) return;
  openProject({
    schemaVersion:1, project:"Proyek ARKUS baru", resolution:{width:1920,height:1080},
    fps:30, export:{format:"mp4",codec:"h264",encoder:"software",quality:21},
    scenes:[{name:"Opening",duration:5,background:"#141419",transition:"fade",layers:[
      {type:"text",content:"ARKUS",x:.10,y:.36,size:.19,color:"#F4C66C",font:"bold",animation:"rise"}
    ]}]
  });
}

function dataset(applySettings = false) {
  const data = JSON.parse(editor.value);
  if (!applySettings) return data;
  if ($("project-name-input").value.trim()) data.project = $("project-name-input").value.trim();
  data.audioDucking = $("audio-ducking").checked;
  const resolution = $("render-size").value;
  if (resolution !== "current") {
    const [width, height] = resolution.split("x").map(Number);
    data.resolution = {width, height};
  }
  const fps = $("render-fps").value;
  if (fps !== "current") data.fps = Number(fps);
  data.export = {
    ...data.export,
    format: "mp4",
    backend: $("render-backend").value,
    codec: $("render-codec").value,
    encoder: $("render-encoder").value,
    quality: Number($("render-quality").value || 21),
  };
  return data;
}

function updateScene(action) {
  const data = dataset();
  if (action === "add") {
    data.scenes.push({name:"Scene " + (data.scenes.length + 1), duration:5, background:"#141419", transition:"fade", layers:[]});
    state.scene = data.scenes.length - 1;
    state.layer = -1;
  } else if (action === "dup") {
    const copy = structuredClone(data.scenes[state.scene]);
    copy.name = (copy.name || "Scene") + " (salinan)";
    data.scenes.splice(state.scene + 1, 0, copy);
    state.scene += 1;
  } else if (action === "del") {
    if (data.scenes.length <= 1) return;
    data.scenes.splice(state.scene, 1);
    state.scene = Math.max(0, state.scene - 1);
    state.layer = -1;
  } else if (action === "left" || action === "right") {
    const target = state.scene + (action === "left" ? -1 : 1);
    if (target < 0 || target >= data.scenes.length) return;
    const [moved] = data.scenes.splice(state.scene, 1);
    data.scenes.splice(target, 0, moved);
    state.scene = target;
  } else {
    const entry = data.scenes[state.scene];
    entry.duration = Number($("scene-time").value);
    entry.background = $("scene-color").value;
    entry.transition = $("scene-transition").value;
    entry.transitionDuration = Number($("scene-tr-dur").value || 0.45);
    if ($("scene-name").value.trim()) entry.name = $("scene-name").value;
    else delete entry.name;
    if ($("project-name-input").value.trim()) data.project = $("project-name-input").value.trim();
    data.audioDucking = $("audio-ducking").checked;
  }
  commitProject(data, "Storyboard diperbarui.");
  scheduleFramePreview();
}

function setEditorMode(jsonMode) {
  $("visual-stage-wrap").hidden = jsonMode;
  $("json-stage-wrap").hidden = !jsonMode;
  $("mode-visual").setAttribute("aria-pressed", String(!jsonMode));
  $("mode-json").setAttribute("aria-pressed", String(jsonMode));
  if (!jsonMode) {
    try { fillScene(); scheduleFramePreview(80); } catch (e) { report(e); }
  }
}

function setInspectorTab(layersTab) {
  $("pane-scene").hidden = layersTab;
  $("pane-layers").hidden = !layersTab;
  $("tab-scene").setAttribute("aria-pressed", String(!layersTab));
  $("tab-layers").setAttribute("aria-pressed", String(layersTab));
}

async function showTemplates() {
  if (!state.templates.length) state.templates = await api("/api/templates");
  $("template-count").textContent = state.templates.length + " template";
  $("template-list").replaceChildren(...state.templates.map(({id, project}) => {
    const card = element("button", undefined, "template-card");
    const thumb = element("div", undefined, "thumb");
    const picture = element("img");
    picture.alt = "";
    picture.src = "/art/" + id;
    picture.onerror = () => { picture.onerror = null; picture.src = "/art/orbit"; };
    thumb.append(picture);
    const description = element("div", undefined, "template-desc");
    const orientation = project.resolution.width < project.resolution.height ? "VERTIKAL" : "LANDSCAPE";
    description.append(element("strong", project.project), element("span", orientation + " / " + project.duration + " dtk"), element("b", "↗"));
    card.append(thumb, description);
    card.addEventListener("click", () => { if (confirmDiscardIfDirty()) openProject(project); });
    return card;
  }));
  await showSavedProjects();
}

async function showSavedProjects() {
  try {
    const items = await api("/api/projects");
    $("saved-projects-count").textContent = items.length ? items.length + " proyek" : "Belum ada proyek tersimpan";
    if (!items.length) {
      $("saved-projects-list").replaceChildren(element("p", "Klik Simpan proyek di editor untuk menyimpan ke workspace.", "muted"));
      return;
    }
    $("saved-projects-list").replaceChildren(...items.map((item) => {
      const card = element("article", undefined, "saved-card");
      card.append(
        element("strong", item.project),
        element("span", `${item.resolution.width || 1920}×${item.resolution.height || 1080} · ${item.scenes} scene · ${Number(item.duration || 0).toFixed(1)} dtk`, "muted mono-tag")
      );
      const actions = element("div", undefined, "actions");
      const openBtn = element("button", "Buka", "secondary compact-btn");
      openBtn.type = "button";
      openBtn.addEventListener("click", async () => {
        if (!confirmDiscardIfDirty()) return;
        const proj = await api("/api/projects/" + item.id);
        openProject(proj);
      });
      const delBtn = element("button", "Hapus", "secondary compact-btn danger-btn");
      delBtn.type = "button";
      delBtn.addEventListener("click", async () => {
        await api("/api/projects/" + item.id, undefined, "DELETE");
        await showSavedProjects();
      });
      actions.append(openBtn, delBtn);
      card.append(actions);
      return card;
    }));
  } catch { /* ignore */ }
}

async function enqueue(preview) {
  const result = await api("/api/render" + (preview ? "?preview=1" : ""), dataset(true));
  state.jobs = "";
  state.preferredJob = result.id;
  location.hash = "queue";
  await showJobs();
  $("global-status").hidden = true;
  return result;
}

function play(row) {
  const path = "/api/jobs/" + row.id + "/output";
  state.selectedJob = row.id;
  state.preferredJob = "";
  $("video").src = path;
  $("video").hidden = false;
  $("no-preview").hidden = true;
  $("download-mp4").href = path + "?download=1";
  $("download-mp4").hidden = false;
}

async function showJobs() {
  const data = await api("/api/jobs");
  if (state.panel !== "queue") return;
  const identity = JSON.stringify(data);
  if (state.jobs === identity) return;
  state.jobs = identity;
  $("error-log").textContent = data.filter((row) => row.error && row.status === "failed").slice(0, 10)
    .map((row) => row.name + "\n" + row.error.message).join("\n\n") || "Belum ada error render.";
  if (!data.length) {
    $("jobs").replaceChildren(element("p", "Belum ada job render.", "muted"));
    return;
  }
  const list = element("ul", undefined, "jobs-list");
  for (const row of data) {
    const item = element("li", undefined, "job");
    const line = element("div", undefined, "job-line");
    const name = element("div");
    const metaParts = [label[row.status], row.preview ? "Preview" : "MP4"];
    if (row.backend) metaParts.push(row.backend);
    if (row.seconds) metaParts.push(row.seconds.toFixed(2) + "s");
    name.append(element("strong", row.name), element("small", metaParts.join(" · ")));
    line.append(name);
    const btns = element("div", undefined, "actions");
    if (row.status === "completed") {
      const playButton = element("button", "Putar", "secondary compact-btn");
      playButton.addEventListener("click", () => play(row));
      btns.append(playButton);
    } else if (["queued", "rendering"].includes(row.status)) {
      const cancel = element("button", "Batalkan", "secondary compact-btn");
      cancel.addEventListener("click", async () => {
        try { await api("/api/jobs/" + row.id + "/cancel", {}); cancel.disabled = true; }
        catch (error) { report(error); }
      });
      btns.append(cancel);
    }
    if (!["queued", "rendering"].includes(row.status)) {
      const del = element("button", "Hapus", "secondary compact-btn danger-btn");
      del.addEventListener("click", async () => {
        try {
          await api("/api/jobs/" + row.id, undefined, "DELETE");
          state.jobs = "";
          await showJobs();
        } catch (error) { report(error); }
      });
      btns.append(del);
    }
    line.append(btns);
    const progress = element("progress");
    progress.value = row.progress;
    progress.max = 100;
    progress.setAttribute("aria-label", "Progress " + row.name + " · " + row.progress + "%");
    item.append(line, progress);
    list.append(item);
  }
  $("jobs").replaceChildren(list);
  if (state.preferredJob) {
    const preferred = data.find((row) => row.id === state.preferredJob);
    if (preferred?.status === "completed") play(preferred);
    if (["cancelled", "failed"].includes(preferred?.status)) state.preferredJob = "";
  } else if (!state.selectedJob) {
    const next = data.find((row) => row.status === "completed");
    if (next) play(next);
  }
}

const assetDialog = $("asset-dialog");
const mediaUpload = $("asset-upload-file");
const mediaState = {items:[], fromScene:false, page:{library:1, picker:1}, added:[], session:0};
const mediaLabels = {image:"Gambar", video:"Video", audio:"Audio", font:"Font"};
const commonWords = new Set("adegan scene pembuka penutup ringkasan video audio gambar foto ini itu yang dan dari pada untuk dengan adalah akan agar dalam bisa atau ada kita versi saat jadi juga lebih telah hasil sebuah kami kamu the and for into with from".split(" "));

function words(value) {
  return new Set((value || "").toLowerCase().normalize("NFKD").replace(/\p{M}/gu, "")
    .split(/[^\p{L}\p{N}]+/u).filter((word) => word.length > 2 && !commonWords.has(word)));
}

function matchCount(left, right) {
  return [...left].filter((word) => right.has(word)).length;
}

function assetScore(item, heading, narration, project) {
  const key = words([item.name, item.src, item.tags].filter(Boolean).join(" "));
  return 5 * matchCount(heading, key) + 3 * matchCount(narration, key) + 2 * matchCount(project, key);
}

function assetMessage(id, message, failed = false) {
  const node = $(id);
  node.textContent = message;
  node.classList.toggle("status-error", failed);
}

function assetLink(text, href, className) {
  const link = element("a", text, className);
  link.href = href;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  return link;
}

function assetCard(item, remote = false, canUse = false) {
  const card = element("article", undefined, "asset-card");
  if (item.src) card.dataset.src = item.src;
  const thumb = element("div", undefined, "asset-thumb");
  thumb.append(element("span", mediaLabels[item.type] || item.type, "muted"));
  if (!["audio", "font"].includes(item.type) && (!remote || item.thumb)) {
    const img = element("img");
    img.alt = "";
    img.loading = "lazy";
    img.referrerPolicy = "no-referrer";
    img.addEventListener("error", () => img.hidden = true);
    img.src = remote ? item.thumb : "/api/assets/thumbnail?src=" + encodeURIComponent(item.src);
    thumb.append(img);
  }
  thumb.append(element("span", mediaLabels[item.type] || item.type, "asset-type"));
  const body = element("div", undefined, "asset-card-body");
  body.append(element("div", item.name, "asset-card-title"));
  const info = [item.width && item.height ? item.width + " × " + item.height : "",
    item.duration ? item.duration.toFixed(1) + " dtk" : "", (item.bytes / 1024 / 1024).toFixed(2) + " MB"];
  body.append(element("span", info.filter(Boolean).join(" · "), "muted"));
  if (item.credit) {
    const credit = [item.credit.artist, item.credit.license].filter(Boolean).join(" · ");
    body.append(assetLink(credit, item.credit.source, "asset-credit"));
  }
  const actions = element("div", undefined, "actions");
  if (!remote && item.type !== "font") actions.append(assetLink("Lihat", "/api/assets/preview?src=" + encodeURIComponent(item.src), "secondary"));
  if (remote || canUse && mediaState.fromScene && item.type !== "font") {
    const use = element("button", remote ? (mediaState.fromScene ? "Impor & gunakan" : "Impor") : "Gunakan", "secondary");
    use.type = "button";
    use.addEventListener("click", async () => {
      use.disabled = true;
      const session = mediaState.session;
      const fromScene = mediaState.fromScene;
      try {
        if (!remote) {
          await addToScene(item);
          return;
        }
        assetMessage("asset-dialog-status", "Mengimpor media dari Wikimedia Commons…");
        const local = await api("/api/assets/commons/import", {id: item.id, tags: $("commons-query").value.trim()});
        mediaState.added.unshift(local.src);
        await refreshMedia();
        if (session !== mediaState.session || !assetDialog.open) return;
        if (fromScene) await addToScene(local);
        else assetMessage("asset-dialog-status", local.name + " ditambahkan ke pustaka lokal.");
      } catch (error) {
        if (session === mediaState.session && assetDialog.open) assetMessage("asset-dialog-status", error.message, true);
      } finally {
        use.disabled = false;
      }
    });
    actions.append(use);
  }
  if (!remote && !canUse && item.src?.startsWith("library/")) {
    const delBtn = element("button", "Hapus", "secondary danger-btn");
    delBtn.type = "button";
    delBtn.addEventListener("click", async () => {
      try {
        await api("/api/assets?src=" + encodeURIComponent(item.src), undefined, "DELETE");
        await refreshMedia();
        assetMessage("library-status", item.name + " dihapus dari pustaka.");
      } catch (error) {
        assetMessage("library-status", error.message, true);
      }
    });
    actions.append(delBtn);
  }
  body.append(actions);
  card.append(thumb, body);
  return card;
}

function renderAssetList(area) {
  const picker = area === "picker";
  const kind = $(area + "-kind").value;
  const query = words($(area + "-query").value);
  const rawQuery = $(area + "-query").value.trim().toLowerCase();
  const data = picker && mediaState.fromScene && assetDialog.open ? dataset() : null;
  const scene = data?.scenes[state.scene];
  const heading = words(scene?.name);
  const narration = words(scene?.layers.map((layer) => layer.content || "").join(" "));
  const project = words(data?.project);
  const records = mediaState.items.filter((item) => {
    if (picker && item.type === "font") return false;
    if (kind && item.type !== kind) return false;
    const searchable = [item.name, item.tags, item.src].join(" ");
    return !rawQuery || searchable.toLowerCase().includes(rawQuery) || query.size && matchCount(query, words(searchable)) === query.size;
  }).map((item) => ({item, score: assetScore(item, heading, narration, project), recent: mediaState.added.includes(item.src)}));
  records.sort((a, b) => Number(b.recent) - Number(a.recent) || b.score - a.score ||
    Number(a.item.type === "audio") - Number(b.item.type === "audio") || a.item.name.localeCompare(b.item.name));
  const visible = records.slice(0, mediaState.page[area] * 20);
  const list = $(picker ? "picker-assets" : "asset-list");
  list.replaceChildren(...visible.map(({item}) => assetCard(item, false, picker)));
  if (!visible.length) list.append(element("p", "Belum ada aset yang cocok.", "muted"));
  $(area + "-more").hidden = records.length <= visible.length;
  if (picker) {
    const count = records.filter((row) => row.score > 0).length;
    $("picker-relevance").textContent = data && !rawQuery && count
      ? count + " aset relevan ditampilkan lebih dulu berdasarkan isi adegan." : "";
  }
}

async function refreshMedia() {
  mediaState.items = await api("/api/assets");
  renderAssetList("library");
  if (assetDialog.open && mediaState.fromScene) renderAssetList("picker");
}

async function showAssets() {
  await refreshMedia();
}

async function addToScene(item) {
  const current = editor.value;
  const session = mediaState.session;
  const project = dataset();
  const scene = project.scenes[state.scene];
  const duration = Math.round(scene.duration * project.fps) / project.fps;
  if (item.type === "audio") {
    const layer = {type:"audio", src:item.src};
    if (item.duration > 0 && item.duration < duration) layer.end = item.duration;
    scene.layers.push(layer);
  } else {
    const visualLayers = scene.layers.map((layer, index) => ["image", "video"].includes(layer.type) ? index : -1)
      .filter((index) => index >= 0);
    const previous = $("asset-visual-action").value === "replace" ? (visualLayers[0] ?? -1) : -1;
    const old = previous >= 0 ? scene.layers[previous] : {};
    const overlay = previous < 0 && visualLayers.length > 0;
    const layer = {type:item.type, src:item.src,
      x:old.x ?? (overlay ? .56 : .10), y:old.y ?? .19,
      width:old.width ?? (overlay ? .37 : .80), height:old.height ?? (overlay ? .38 : .58),
      fit:old.fit ?? "contain"};
    for (const key of ["start", "end", "animation", "keyframes"]) {
      if (old[key] !== undefined) layer[key] = old[key];
    }
    if (item.type === "video" && item.duration > 0) {
      const end = Math.min(layer.end ?? duration, (layer.start ?? 0) + item.duration);
      if (end < duration) layer.end = end;
      if (layer.keyframes) layer.keyframes = layer.keyframes.filter((key) => key.time <= end - (layer.start ?? 0));
      if (layer.keyframes?.length === 0) delete layer.keyframes;
    }
    if (previous >= 0) scene.layers.splice(previous, 1, layer);
    else if (overlay) scene.layers.splice(visualLayers.at(-1) + 1, 0, layer);
    else {
      const text = scene.layers.findIndex((entry) => ["text", "subtitle", "counter"].includes(entry.type));
      scene.layers.splice(text < 0 ? scene.layers.length : text, 0, layer);
    }
  }
  await api("/api/validate", project);
  if (session !== mediaState.session || !assetDialog.open || editor.value !== current) return;
  commitProject(project, item.name + " dipasang pada " + (scene.name || "adegan aktif") + ".");
  assetDialog.close();
  scheduleFramePreview();
}

function assetSource(web) {
  $("asset-local-panel").hidden = web;
  $("asset-web-panel").hidden = !web;
  $("asset-local-tab").setAttribute("aria-pressed", String(!web));
  $("asset-web-tab").setAttribute("aria-pressed", String(web));
  assetMessage("asset-dialog-status", "");
}

async function openAssetPicker(fromScene, web = false) {
  mediaState.session++;
  mediaState.fromScene = fromScene;
  const scene = fromScene ? dataset().scenes[state.scene] : null;
  $("asset-dialog-heading").textContent = fromScene ? "Pilih media adegan" : "Impor dari Wikimedia Commons";
  $("asset-scene-context").textContent = scene?.name || "";
  $("asset-local-tab").hidden = !fromScene;
  $("asset-web-tab").hidden = !fromScene;
  $("asset-placement").hidden = !fromScene || !scene.layers.some((layer) => ["image", "video"].includes(layer.type));
  $("asset-visual-action").value = "replace";
  $("picker-query").value = "";
  $("picker-kind").value = "";
  mediaState.page.picker = 1;
  $("commons-assets").replaceChildren();
  assetSource(web);
  assetDialog.showModal();
  if (!web) {
    try { await refreshMedia(); }
    catch (error) { assetMessage("asset-dialog-status", error.message, true); }
  }
}

const localUpload = async (file, tags) => {
  const params = new URLSearchParams({filename: file.name, tags});
  const response = await fetch("/api/assets/upload?" + params, {
    method: "POST", headers: {"Content-Type": "application/octet-stream"}, body: file,
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error?.message || response.statusText);
  return data;
};

mediaUpload.addEventListener("change", async () => {
  const files = [...mediaUpload.files];
  if (!files.length) return;
  const inPicker = assetDialog.open;
  const tags = inPicker ? $("asset-scene-context").textContent : "";
  const statusId = inPicker ? "asset-dialog-status" : "library-status";
  $("library-upload").disabled = $("picker-upload").disabled = true;
  const errors = [];
  let uploaded = 0;
  try {
    for (const [index, file] of files.entries()) {
      assetMessage(statusId, "Mengunggah " + (index + 1) + "/" + files.length + " · " + file.name);
      try {
        const row = await localUpload(file, tags);
        mediaState.added.unshift(row.src);
        uploaded++;
      } catch (error) {
        errors.push(file.name + " · " + error.message);
      }
    }
    if (uploaded) {
      const area = inPicker ? "picker" : "library";
      $(area + "-query").value = "";
      $(area + "-kind").value = "";
      mediaState.page[area] = 1;
      await refreshMedia();
    }
    assetMessage(statusId, [uploaded ? uploaded + " aset ditambahkan." : "", ...errors].filter(Boolean).join(" "), !!errors.length);
  } catch (error) {
    assetMessage(statusId, error.message, true);
  } finally {
    mediaUpload.value = "";
    $("library-upload").disabled = $("picker-upload").disabled = false;
  }
});

$("commons-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const query = $("commons-query").value.trim();
  const type = $("commons-kind").value;
  $("commons-submit").disabled = true;
  assetMessage("asset-dialog-status", "Mencari media di Wikimedia Commons…");
  $("commons-assets").replaceChildren();
  try {
    const items = await api("/api/assets/commons?" + new URLSearchParams({q: query, type}));
    $("commons-assets").replaceChildren(...items.map((item) => assetCard(item, true)));
    assetMessage("asset-dialog-status", items.length ? items.length + " aset ditemukan." :
      "Belum ada aset kompatibel. Coba kata kunci lain.");
  } catch (error) {
    assetMessage("asset-dialog-status", error.message, true);
  } finally {
    $("commons-submit").disabled = false;
  }
});

for (const area of ["library", "picker"]) {
  const filter = () => { mediaState.page[area] = 1; renderAssetList(area); };
  $(area + "-query").addEventListener("input", filter);
  $(area + "-kind").addEventListener("change", filter);
  $(area + "-more").addEventListener("click", () => {
    mediaState.page[area]++;
    renderAssetList(area);
  });
}
bind("pick-assets", () => openAssetPicker(true));
bind("library-commons", () => openAssetPicker(false, true));
bind("asset-dialog-close", () => assetDialog.close());
bind("asset-local-tab", () => assetSource(false));
bind("asset-web-tab", () => assetSource(true));
for (const id of ["library-upload", "picker-upload"]) bind(id, () => mediaUpload.click());

function tableRow(values) {
  const row = element("tr");
  row.append(...values.map((value) => element("td", value)));
  return row;
}

async function showHardware() {
  const data = await api("/api/hardware");
  const gb = (bytes) => (bytes / 1073741824).toFixed(1);
  const metrics = [
    ["CPU", data.cpu + (data.cpu_load_pct == null ? "" : " · " + data.cpu_load_pct + "%")],
    ["RAM tersedia", data.ram_total_bytes ? gb(data.ram_available_bytes) + " / " + gb(data.ram_total_bytes) + " GiB" : "Tidak terukur"],
    ["Intel Quick Sync", [data.h264_qsv.available && "H.264", data.hevc_qsv.available && "H.265"].filter(Boolean).join(" / ") || "Tidak aktif"],
    ["GPU · puncak per engine", (data.gpu.join(", ") || "GPU belum terdeteksi") +
      (data.gpu_utilization_pct == null ? "" : " · " + data.gpu_utilization_pct + "%")]
  ];
  $("hardware-metrics").replaceChildren(...metrics.map(([title, value]) => {
    const panel = element("div", undefined, "metric");
    panel.append(element("span", title, "muted"), element("strong", value));
    return panel;
  }));
}

function benchmarkRows(result, labelKey) {
  const cases = new Map();
  for (const row of result.runs.filter((run) => run.status === "PASS")) {
    const info = [row.width + " × " + row.height, row.fps, row.duration + " dtk", row[labelKey]];
    const key = info.join("/");
    if (!cases.has(key)) cases.set(key, {info, values:[]});
    cases.get(key).values.push(row.realtime_factor);
  }
  return [...cases.values()].map(({info, values}) => {
    values.sort((a, b) => a - b);
    const half = Math.floor(values.length / 2);
    const median = values.length % 2 ? values[half] : (values[half - 1] + values[half]) / 2;
    return tableRow([...info, values.length, median.toFixed(2) + "×"]);
  });
}

async function showBenchmark() {
  const result = await api("/api/benchmark");
  $("benchmark-rows").replaceChildren(...benchmarkRows(result, "encoder"));
  try {
    state.nativeBenchmark = await api("/api/benchmark/native");
    nativeBenchmarkRows();
  } catch {
    $("native-benchmark-status").textContent = "Hasil native belum tersedia.";
  }
}

function nativeBenchmarkRows() {
  if (!state.nativeBenchmark) return;
  const encoder = $("native-benchmark-encoder").value;
  const runs = state.nativeBenchmark.runs.filter((row) => row.encoder === encoder && row.duration >= 10);
  const rows = benchmarkRows({runs}, "backend");
  $("native-benchmark-rows").replaceChildren(...rows);
}

async function loadCapabilities() {
  try {
    const caps = await api("/api/capabilities");
    state.capabilities = caps;
    for (const opt of $("script-voice").options) {
      if (opt.value === "auto" || opt.value === "none") continue;
      const ready = caps.voices[opt.value];
      if (ready === false && !opt.textContent.includes("(belum terpasang)")) {
        opt.textContent += " (belum terpasang)";
      }
    }
    for (const opt of $("render-backend").options) {
      if (caps.backends[opt.value] === false && !opt.textContent.includes("(belum build)")) {
        opt.textContent += " (belum build)";
      }
    }
  } catch { /* ignore */ }
}

function startEvents() {
  if (state.sse) return;
  try {
    const es = new EventSource("/api/events");
    state.sse = es;
    es.addEventListener("open", () => $("sse-led")?.classList.remove("offline"));
    es.addEventListener("error", () => $("sse-led")?.classList.add("offline"));
    es.addEventListener("job", () => {
      if (state.panel === "queue") showJobs().catch(() => {});
    });
    es.addEventListener("job_deleted", () => {
      if (state.panel === "queue") { state.jobs = ""; showJobs().catch(() => {}); }
    });
    es.addEventListener("script_job", (ev) => {
      try {
        const job = JSON.parse(ev.data);
        if (job.id === state.activeScriptJob) handleScriptJobUpdate(job);
      } catch { /* ignore */ }
    });
  } catch { /* fallback polling still works */ }
}

async function route() {
  const hash = location.hash.slice(1);
  const selected = ["editor", "queue", "assets", "hardware"].includes(hash) ? hash : "dashboard";
  const changing = state.panel !== selected;
  state.panel = selected;
  $("global-status").hidden = true;
  for (const panel of document.querySelectorAll("[data-panel]")) panel.hidden = panel.id !== selected;
  for (const link of document.querySelectorAll(".rail nav a")) {
    if (link.hash === "#" + selected) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  if (changing) scrollTo(0, 0);
  if (selected === "dashboard") await showTemplates();
  if (selected === "editor" && !editor.value) blankProject();
  if (selected === "queue") await showJobs();
  if (selected === "assets") await showAssets();
  if (selected === "hardware") await Promise.all([showHardware(), showBenchmark()]);
  if (hash === "templates") $("templates").scrollIntoView();
}

function bind(id, run) {
  $(id).addEventListener("click", async () => {
    try { await run(); } catch (error) { report(error); }
  });
}

bind("undo-btn", undo);
bind("redo-btn", redo);
bind("new-project", blankProject);
for (const id of ["dashboard-import", "import-project"]) bind(id, () => input.click());
bind("mode-visual", () => setEditorMode(false));
bind("mode-json", () => setEditorMode(true));
bind("tab-scene", () => setInspectorTab(false));
bind("tab-layers", () => setInspectorTab(true));
bind("render-frame-btn", () => renderStageFrame());
bind("add-layer-btn", () => addLayer($("add-layer-type").value));

$("stage-scrubber").addEventListener("input", () => {
  state.scrubberTime = Number($("stage-scrubber").value || 0);
  $("stage-time-label").textContent = state.scrubberTime.toFixed(2) + "s";
  try {
    const data = JSON.parse(editor.value);
    renderStageOverlay(data, data.scenes[state.scene]);
  } catch { /* ignore */ }
  scheduleFramePreview(280);
});

editor.addEventListener("input", () => {
  state.dirty = true;
  try { fillScene(); } catch { /* wait until valid JSON */ }
});

const scriptDialog = $("script-dialog");
const scriptForm = $("script-form");
const scriptStatus = $("script-status");
const scriptProgress = $("script-progress");
const scriptCancelBtn = $("script-cancel-job");
const scriptFile = $("script-file");
const scriptText = $("script-text");
const scriptVoice = $("script-voice");
const scriptSubmit = $("script-submit");
const scriptClose = $("script-close");

for (const id of ["dashboard-script", "editor-script"]) bind(id, () => scriptDialog.showModal());
bind("script-close", () => scriptDialog.close());
scriptDialog.addEventListener("cancel", (event) => {
  if (scriptSubmit.disabled) event.preventDefault();
});
scriptFile.addEventListener("change", () => {
  if (scriptFile.files.length) scriptText.value = "";
});
scriptText.addEventListener("input", () => {
  if (scriptText.value.trim()) scriptFile.value = "";
});

function finishScriptImport(result) {
  state.activeScriptJob = "";
  scriptProgress.hidden = true;
  scriptCancelBtn.hidden = true;
  scriptSubmit.disabled = scriptClose.disabled = false;
  scriptDialog.close();
  scriptForm.reset();
  scriptStatus.textContent = "";
  openProject(result.project);
  const voiceLabel = Array.from(scriptVoice.options).find(option => option.value === result.voice)?.label || result.voice;
  const narration = result.voice === "none" ? "Caption siap" : "Narasi " + voiceLabel + " siap";
  const illustrations = result.visual_scenes ? " · " + result.visual_scenes + " adegan berilustrasi" : "";
  status(`${result.project.scenes.length} adegan · ${result.project.duration.toFixed(1)} detik · ${narration}${illustrations}. ${result.warnings.join(" ")}`.trim());
}

function handleScriptJobUpdate(job) {
  scriptProgress.hidden = false;
  scriptProgress.value = job.progress || 0;
  scriptStatus.classList.remove("status-error");
  scriptStatus.textContent = job.stage || "Memproses naskah…";
  if (job.status === "completed" && job.result) {
    finishScriptImport(job.result);
  } else if (job.status === "failed" || job.status === "cancelled") {
    state.activeScriptJob = "";
    scriptProgress.hidden = true;
    scriptCancelBtn.hidden = true;
    scriptSubmit.disabled = scriptClose.disabled = false;
    scriptStatus.classList.add("status-error");
    scriptStatus.textContent = job.error?.message || (job.status === "cancelled" ? "Impor dibatalkan." : "Impor naskah gagal.");
  }
}

bind("script-cancel-job", async () => {
  if (!state.activeScriptJob) return;
  await api(`/api/script/jobs/${state.activeScriptJob}/cancel`, {});
  scriptCancelBtn.disabled = true;
});

async function readScriptFile(file) {
  if (file.size > 350 * 1024) throw new Error("Ukuran file naskah maksimal 350 KiB.");
  if (/\.docx$/i.test(file.name)) {
    const dataUrl = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result);
      reader.onerror = () => reject(new Error("File naskah tidak dapat dibaca."));
      reader.readAsDataURL(file);
    });
    return {docx: dataUrl.split(",", 2)[1]};
  }
  if (!/\.(txt|md)$/i.test(file.name)) throw new Error("Gunakan TXT, Markdown, atau DOCX.");
  const buffer = await file.arrayBuffer();
  const bytes = new Uint8Array(buffer);
  const encoding = bytes[0] === 255 && bytes[1] === 254 ? "utf-16le" :
    bytes[0] === 254 && bytes[1] === 255 ? "utf-16be" : "utf-8";
  try { return {text: new TextDecoder(encoding, {fatal:true}).decode(buffer)}; }
  catch { throw new Error("Simpan naskah sebagai teks UTF-8 atau UTF-16."); }
}

scriptForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (scriptSubmit.disabled) return;
  const file = scriptFile.files[0];
  const inputText = scriptText.value.trim();
  if (!file && !inputText) {
    scriptStatus.classList.add("status-error");
    scriptStatus.textContent = "Pilih file atau tempel naskah.";
    return;
  }
  scriptSubmit.disabled = scriptClose.disabled = true;
  scriptStatus.classList.remove("status-error");
  const voice = scriptVoice.value;
  scriptStatus.textContent = voice === "arset"
    ? "Suara Arset sedang dibuat di CPU. Proses berjalan di latar belakang…"
    : "Menyusun storyboard dan menyiapkan narasi lokal…";
  try {
    const srcInput = file ? await readScriptFile(file) : {text: inputText};
    const title = $("script-title").value.trim();
    const payload = {
      ...srcInput,
      title,
      filename: file?.name || "",
      layout: $("script-layout").value,
      voice,
      theme: $("script-theme").value,
    };
    const job = await api("/api/script/jobs", payload);
    state.activeScriptJob = job.id;
    scriptCancelBtn.disabled = false;
    scriptCancelBtn.hidden = false;
    scriptProgress.hidden = false;
    scriptProgress.value = 10;
    // Fallback poll in case SSE missed completion
    const pollId = job.id;
    while (state.activeScriptJob === pollId) {
      await new Promise((r) => setTimeout(r, 350));
      if (state.activeScriptJob !== pollId) break;
      const latest = await api("/api/script/jobs/" + pollId);
      if (state.activeScriptJob !== pollId) break;
      handleScriptJobUpdate(latest);
      if (["completed", "failed", "cancelled"].includes(latest.status)) break;
    }
  } catch (error) {
    state.activeScriptJob = "";
    scriptProgress.hidden = true;
    scriptCancelBtn.hidden = true;
    scriptStatus.classList.add("status-error");
    scriptStatus.textContent = error.message;
    scriptSubmit.disabled = scriptClose.disabled = false;
  }
});

bind("apply-scene", () => updateScene("apply"));
bind("add-scene", () => updateScene("add"));
bind("dup-scene", () => updateScene("dup"));
bind("del-scene", () => updateScene("del"));
bind("move-scene-left", () => updateScene("left"));
bind("move-scene-right", () => updateScene("right"));
bind("validate", async () => {
  const data = await api("/api/validate", dataset(true));
  fillScene();
  status("Valid · " + data.result.frames + " frame / " + data.result.duration + " detik.");
});
bind("save", async () => {
  const payload = dataset(true);
  const data = await api("/api/projects", payload);
  state.dirty = false;
  status("Tersimpan · " + data.id);
});
bind("preview-render", () => enqueue(true));
bind("render", () => enqueue(false));
bind("export-json", () => {
  const blob = new Blob([JSON.stringify(dataset(true), null, 2) + "\n"], {type: "application/json"});
  const link = element("a");
  link.download = "arkus-project.json";
  link.href = URL.createObjectURL(blob);
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
});
$("scene-select").addEventListener("change", () => {
  state.scene = $("scene-select").selectedIndex;
  state.layer = -1;
  state.scrubberTime = 0;
  try { fillScene(); scheduleFramePreview(80); } catch (error) { report(error); }
});
$("native-benchmark-encoder").addEventListener("change", nativeBenchmarkRows);
input.addEventListener("change", async () => {
  try {
    const chosen = input.files[0];
    if (!chosen) return;
    if (chosen.size > 512 * 1024) throw new Error("Ukuran JSON melebihi 512 KiB.");
    const data = JSON.parse((await chosen.text()).replace(/^\uFEFF/, ""));
    await api("/api/validate", data);
    openProject(data);
  } catch (error) { report(error); }
  finally { input.value = ""; }
});
window.addEventListener("keydown", (event) => {
  if (state.panel !== "editor" || ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) return;
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "z") {
    event.preventDefault();
    if (event.shiftKey) redo(); else undo();
  } else if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "y") {
    event.preventDefault();
    redo();
  }
});
window.addEventListener("hashchange", () => route().catch(report));
setInterval(() => {
  if (state.panel === "queue") showJobs().catch(report);
  if (state.panel === "hardware") showHardware().catch(report);
}, 3000);
startEvents();
loadCapabilities();
route().catch(report);
