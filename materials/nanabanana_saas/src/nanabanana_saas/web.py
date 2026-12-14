from __future__ import annotations

import html
import json

from nanabanana_saas.models import PresetDefinition


def render_index_html(
    provider_mode: str,
    model: str,
    presets: list[PresetDefinition],
) -> str:
    """Render the self-contained single-page HTML5 MVP UI without external CDNs."""
    safe_mode = html.escape(provider_mode)
    safe_model = html.escape(model)

    options_html_parts: list[str] = []
    preset_meta: dict[str, dict[str, str]] = {}
    for preset in presets:
        safe_id = html.escape(preset.id, quote=True)
        safe_name = html.escape(preset.name)
        options_html_parts.append(f'<option value="{safe_id}">{safe_name}</option>')
        preset_meta[preset.id] = {
            "name": preset.name,
            "description": preset.description,
            "default_prompt": preset.default_prompt,
        }

    options_html = "\n          ".join(options_html_parts)
    preset_meta_json = json.dumps(preset_meta, ensure_ascii=False).replace("</", "<\\/")

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Nano Banana 3 — Photo Processing SaaS MVP</title>
  <style>
    :root {{
      --bg: #0f172a;
      --card: #1e293b;
      --surface: #0b1220;
      --border: #334155;
      --text: #f8fafc;
      --muted: #94a3b8;
      --accent: #facc15;
      --accent-hover: #eab308;
      --accent-ink: #0f172a;
      --ok: #22c55e;
      --err: #ef4444;
      --warn: #38bdf8;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }}
    .container {{
      max-width: 1020px;
      margin: 0 auto;
      padding: 24px 16px 48px;
    }}
    header {{
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      margin-bottom: 24px;
      padding-bottom: 16px;
      border-bottom: 1px solid var(--border);
    }}
    h1 {{
      margin: 0;
      font-size: 1.45rem;
      letter-spacing: -0.01em;
    }}
    .badges {{
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
    }}
    .badge {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 4px 10px;
      border-radius: 999px;
      font-size: 0.8rem;
      font-weight: 600;
      background: var(--card);
      border: 1px solid var(--border);
      color: var(--text);
    }}
    .badge strong {{ color: var(--accent); }}
    .grid {{
      display: grid;
      grid-template-columns: 1fr;
      gap: 20px;
    }}
    @media (min-width: 820px) {{
      .grid {{
        grid-template-columns: 360px 1fr;
        align-items: start;
      }}
    }}
    .card {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 18px;
    }}
    .card h2 {{
      margin: 0 0 14px;
      font-size: 1.05rem;
    }}
    label {{
      display: block;
      font-size: 0.85rem;
      font-weight: 600;
      margin-bottom: 6px;
      color: var(--text);
    }}
    .field {{
      margin-bottom: 14px;
    }}
    input[type="file"],
    select,
    textarea {{
      width: 100%;
      background: var(--surface);
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 9px 11px;
      font: inherit;
      font-size: 0.92rem;
    }}
    textarea {{
      min-height: 88px;
      resize: vertical;
    }}
    .hint {{
      margin-top: 5px;
      font-size: 0.8rem;
      color: var(--muted);
    }}
    button[type="submit"] {{
      width: 100%;
      padding: 10px 14px;
      border: 0;
      border-radius: 8px;
      background: var(--accent);
      color: var(--accent-ink);
      font-weight: 700;
      font-size: 0.95rem;
      cursor: pointer;
    }}
    button[type="submit"]:hover:not(:disabled) {{
      background: var(--accent-hover);
    }}
    button[type="submit"]:disabled {{
      opacity: 0.6;
      cursor: not-allowed;
    }}
    .status-bar {{
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 10px;
      padding: 10px 12px;
      border-radius: 8px;
      background: var(--surface);
      border: 1px solid var(--border);
      margin-bottom: 14px;
      font-size: 0.9rem;
    }}
    .status-pill {{
      font-weight: 700;
      text-transform: uppercase;
      font-size: 0.78rem;
      padding: 2px 8px;
      border-radius: 6px;
      border: 1px solid var(--border);
    }}
    .status-queued, .status-processing {{ color: var(--warn); }}
    .status-succeeded {{ color: var(--ok); }}
    .status-failed {{ color: var(--err); }}
    .error-box {{
      display: none;
      margin-bottom: 14px;
      padding: 10px 12px;
      border-radius: 8px;
      border: 1px solid var(--err);
      background: rgba(239, 68, 68, 0.12);
      color: #fecaca;
      font-size: 0.88rem;
    }}
    .preview-grid {{
      display: grid;
      grid-template-columns: 1fr;
      gap: 12px;
    }}
    @media (min-width: 560px) {{
      .preview-grid {{
        grid-template-columns: 1fr 1fr;
      }}
    }}
    .preview-box {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 10px;
      min-height: 210px;
      display: flex;
      flex-direction: column;
      gap: 8px;
    }}
    .preview-box h3 {{
      margin: 0;
      font-size: 0.82rem;
      color: var(--muted);
      text-transform: uppercase;
      letter-spacing: 0.04em;
    }}
    .img-frame {{
      flex: 1;
      display: flex;
      align-items: center;
      justify-content: center;
      border-radius: 6px;
      overflow: hidden;
      min-height: 170px;
      background-color: #090e1a;
    }}
    .checkerboard {{
      background-image:
        linear-gradient(45deg, #1f2937 25%, transparent 25%),
        linear-gradient(-45deg, #1f2937 25%, transparent 25%),
        linear-gradient(45deg, transparent 75%, #1f2937 75%),
        linear-gradient(-45deg, transparent 75%, #1f2937 75%);
      background-size: 16px 16px;
      background-position: 0 0, 0 8px, 8px -8px, -8px 0;
    }}
    .img-frame img {{
      max-width: 100%;
      max-height: 280px;
      object-fit: contain;
      display: none;
    }}
    .placeholder {{
      color: var(--muted);
      font-size: 0.85rem;
      text-align: center;
      padding: 12px;
    }}
    .actions {{
      margin-top: 12px;
      display: flex;
      gap: 10px;
      align-items: center;
    }}
    .download-btn {{
      display: none;
      padding: 8px 14px;
      border-radius: 8px;
      background: var(--ok);
      color: #052e16;
      font-weight: 700;
      text-decoration: none;
      font-size: 0.88rem;
    }}
    .jobs-card {{
      margin-top: 20px;
    }}
    .jobs-list {{
      list-style: none;
      margin: 0;
      padding: 0;
      display: flex;
      flex-direction: column;
      gap: 8px;
    }}
    .job-item {{
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 8px;
      padding: 10px 12px;
      border-radius: 8px;
      background: var(--surface);
      border: 1px solid var(--border);
      cursor: pointer;
      font-size: 0.88rem;
    }}
    .job-item:hover {{
      border-color: var(--accent);
    }}
    .job-meta {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      align-items: center;
    }}
    .job-sub {{
      color: var(--muted);
      font-size: 0.8rem;
    }}
    .layers-card {{
      display: none;
      margin-top: 20px;
    }}
    .layers-workspace {{
      display: grid;
      grid-template-columns: 1fr;
      gap: 16px;
    }}
    @media (min-width: 820px) {{
      .layers-workspace {{
        grid-template-columns: 1fr 290px;
        align-items: start;
      }}
    }}
    .layer-stage {{
      position: relative;
      width: 100%;
      min-height: 360px;
      height: 460px;
      border-radius: 10px;
      border: 1px solid var(--border);
      overflow: hidden;
      user-select: none;
      touch-action: none;
      cursor: default;
    }}
    .layer-node {{
      position: absolute;
      left: 0;
      top: 0;
      transform-origin: center center;
      pointer-events: none;
      user-select: none;
      -webkit-user-drag: none;
    }}
    .layer-node.selected {{
      outline: 2px dashed var(--accent);
      outline-offset: 1px;
    }}
    .layer-sidebar {{
      display: flex;
      flex-direction: column;
      gap: 10px;
    }}
    .layer-list {{
      list-style: none;
      margin: 0;
      padding: 0;
      display: flex;
      flex-direction: column;
      gap: 6px;
    }}
    .layer-row {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      padding: 7px 9px;
      border-radius: 8px;
      background: var(--surface);
      border: 1px solid var(--border);
      font-size: 0.84rem;
      cursor: pointer;
    }}
    .layer-row.active {{
      border-color: var(--accent);
      background: rgba(250, 204, 21, 0.08);
    }}
    .layer-row-left {{
      display: flex;
      align-items: center;
      gap: 6px;
      min-width: 0;
    }}
    .layer-row-name {{
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
      font-weight: 600;
    }}
    .layer-row-btns {{
      display: flex;
      gap: 4px;
      flex-shrink: 0;
    }}
    .mini-btn {{
      padding: 3px 7px;
      border-radius: 6px;
      border: 1px solid var(--border);
      background: var(--card);
      color: var(--text);
      font-size: 0.76rem;
      cursor: pointer;
      text-decoration: none;
    }}
    .mini-btn:hover {{
      border-color: var(--accent);
    }}
    .layer-controls {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 10px;
      display: flex;
      flex-direction: column;
      gap: 8px;
      font-size: 0.82rem;
    }}
    .layer-controls input[type="range"] {{
      width: 100%;
    }}
    .layer-toolbar {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin-top: 4px;
    }}
    .action-btn {{
      padding: 7px 12px;
      border-radius: 8px;
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--text);
      font-size: 0.82rem;
      font-weight: 600;
      cursor: pointer;
    }}
    .action-btn.primary {{
      background: var(--accent);
      color: var(--accent-ink);
      border-color: var(--accent);
    }}
    .action-btn:hover {{
      border-color: var(--accent);
    }}
  </style>
</head>
<body>
  <div class="container">
    <header>
      <div>
        <h1>Nano Banana 3 Photo Studio</h1>
      </div>
      <div class="badges">
        <span class="badge">Provider: <strong id="provider-mode">{safe_mode}</strong></span>
        <span class="badge">Model: <strong id="model-name">{safe_model}</strong></span>
      </div>
    </header>

    <div class="grid">
      <section class="card">
        <h2>Process Photo</h2>
        <form id="upload-form">
          <div class="field">
            <label for="file-input">Photo (PNG, JPEG, WEBP)</label>
            <input
              id="file-input"
              name="file"
              type="file"
              accept="image/png,image/jpeg,image/webp"
              required
            />
          </div>

          <div class="field">
            <label for="preset-select">Preset</label>
            <select id="preset-select" name="preset">
              {options_html}
            </select>
            <div class="hint" id="preset-desc"></div>
          </div>

          <div class="field">
            <label for="prompt-input">Prompt (optional for presets, required for custom)</label>
            <textarea
              id="prompt-input"
              name="prompt"
              maxlength="1000"
              placeholder="Describe the edit or leave empty to use preset defaults..."
            ></textarea>
            <div class="hint">Max 1000 characters.</div>
          </div>

          <button id="submit-btn" type="submit">Process Photo</button>
        </form>
      </section>

      <section class="card">
        <h2>Result Preview</h2>
        <div class="status-bar">
          <div>
            <span id="job-label">No active job</span>
            <span class="job-sub" id="job-timing"></span>
          </div>
          <span class="status-pill" id="job-status">idle</span>
        </div>

        <div class="error-box" id="error-box" role="alert"></div>

        <div class="preview-grid">
          <div class="preview-box">
            <h3>Before</h3>
            <div class="img-frame">
              <img id="before-img" alt="Original uploaded photo" />
              <span class="placeholder" id="before-placeholder">Select an image to preview</span>
            </div>
          </div>

          <div class="preview-box">
            <h3>After</h3>
            <div class="img-frame checkerboard">
              <img id="after-img" alt="Processed result photo" />
              <span class="placeholder" id="after-placeholder">Processed output will appear here</span>
            </div>
          </div>
        </div>

        <div class="actions">
          <a id="download-link" class="download-btn" href="#" download>Download Result</a>
        </div>
      </section>
    </div>

    <section class="card layers-card" id="layers-card">
      <h2>Интерактивный редактор слоёв (перетаскивай слои мышкой на холсте)</h2>
      <div class="layers-workspace">
        <div>
          <div id="layer-stage" class="layer-stage checkerboard"></div>
          <div class="hint" id="layer-coords">Выбери слой и перетаскивай его по холсту.</div>
        </div>
        <div class="layer-sidebar">
          <ul id="layer-list" class="layer-list"></ul>
          <div class="layer-controls" id="layer-controls">
            <div><strong id="selected-layer-title">Слой не выбран</strong></div>
            <label>Прозрачность: <span id="opacity-val">100%</span>
              <input id="layer-opacity" type="range" min="0" max="100" value="100" />
            </label>
            <label>Масштаб: <span id="scale-val">100%</span>
              <input id="layer-scale" type="range" min="20" max="200" value="100" />
            </label>
          </div>
          <div class="layer-toolbar">
            <button type="button" class="action-btn" id="reset-layers-btn">Сбросить позиции</button>
            <button type="button" class="action-btn primary" id="export-composite-btn">Скачать композит PNG</button>
          </div>
        </div>
      </div>
    </section>

    <section class="card jobs-card">
      <h2>Recent Jobs</h2>
      <ul id="jobs-list" class="jobs-list"></ul>
    </section>
  </div>

  <script>
    (function () {{
      const PRESET_META = {preset_meta_json};
      const form = document.getElementById("upload-form");
      const fileInput = document.getElementById("file-input");
      const presetSelect = document.getElementById("preset-select");
      const presetDesc = document.getElementById("preset-desc");
      const promptInput = document.getElementById("prompt-input");
      const submitBtn = document.getElementById("submit-btn");

      const jobLabel = document.getElementById("job-label");
      const jobTiming = document.getElementById("job-timing");
      const jobStatus = document.getElementById("job-status");
      const errorBox = document.getElementById("error-box");

      const beforeImg = document.getElementById("before-img");
      const beforePlaceholder = document.getElementById("before-placeholder");
      const afterImg = document.getElementById("after-img");
      const afterPlaceholder = document.getElementById("after-placeholder");
      const downloadLink = document.getElementById("download-link");
      const jobsList = document.getElementById("jobs-list");

      const layersCard = document.getElementById("layers-card");
      const layerStage = document.getElementById("layer-stage");
      const layerList = document.getElementById("layer-list");
      const layerCoords = document.getElementById("layer-coords");
      const selectedLayerTitle = document.getElementById("selected-layer-title");
      const layerOpacityInput = document.getElementById("layer-opacity");
      const opacityVal = document.getElementById("opacity-val");
      const layerScaleInput = document.getElementById("layer-scale");
      const scaleVal = document.getElementById("scale-val");
      const resetLayersBtn = document.getElementById("reset-layers-btn");
      const exportCompositeBtn = document.getElementById("export-composite-btn");

      let pollTimer = null;
      let localPreviewUrl = null;
      let currentLayersJobId = null;
      let layerStates = [];
      let selectedLayerIdx = null;
      let dragState = null;
      let stageNaturalW = 0;
      let stageNaturalH = 0;

      function updatePresetMeta() {{
        const meta = PRESET_META[presetSelect.value];
        presetDesc.textContent = meta ? meta.description : "";
        promptInput.required = presetSelect.value === "custom";
      }}

      function showError(msg) {{
        if (!msg) {{
          errorBox.style.display = "none";
          errorBox.textContent = "";
          return;
        }}
        errorBox.style.display = "block";
        errorBox.textContent = msg;
      }}

      function setStatus(statusText) {{
        jobStatus.textContent = statusText;
        jobStatus.className = "status-pill status-" + statusText;
      }}

      function showBefore(url) {{
        if (url) {{
          beforeImg.src = url;
          beforeImg.style.display = "block";
          beforePlaceholder.style.display = "none";
        }} else {{
          beforeImg.removeAttribute("src");
          beforeImg.style.display = "none";
          beforePlaceholder.style.display = "block";
        }}
      }}

      function showAfter(url) {{
        if (url) {{
          afterImg.src = url;
          afterImg.style.display = "block";
          afterPlaceholder.style.display = "none";
        }} else {{
          afterImg.removeAttribute("src");
          afterImg.style.display = "none";
          afterPlaceholder.style.display = "block";
        }}
      }}

      function getStageFit() {{
        const rect = layerStage.getBoundingClientRect();
        const natW = stageNaturalW || rect.width || 1;
        const natH = stageNaturalH || rect.height || 1;
        const fitScale = Math.min(rect.width / natW, rect.height / natH) || 1;
        const offsetX = (rect.width - natW * fitScale) / 2;
        const offsetY = (rect.height - natH * fitScale) / 2;
        return {{ rect: rect, fitScale: fitScale, offsetX: offsetX, offsetY: offsetY }};
      }}

      function applyLayerTransform(st) {{
        if (!st || !st.el) return;
        const fit = getStageFit();
        const leftPx = fit.offsetX + st.bboxX * fit.fitScale + st.x;
        const topPx = fit.offsetY + st.bboxY * fit.fitScale + st.y;
        const wPx = st.cropW * fit.fitScale;
        const hPx = st.cropH * fit.fitScale;

        st.el.style.display = st.visible ? "block" : "none";
        st.el.style.opacity = String(st.opacity);
        st.el.style.zIndex = String(st.zIndex);
        st.el.style.left = leftPx.toFixed(1) + "px";
        st.el.style.top = topPx.toFixed(1) + "px";
        st.el.style.width = wPx.toFixed(1) + "px";
        st.el.style.height = hPx.toFixed(1) + "px";
        st.el.style.transform = "scale(" + st.scale.toFixed(2) + ")";
        if (st.index === selectedLayerIdx) {{
          st.el.classList.add("selected");
        }} else {{
          st.el.classList.remove("selected");
        }}
      }}

      function trimLayerAlpha(imgEl, state) {{
        const natW = imgEl.naturalWidth;
        const natH = imgEl.naturalHeight;
        if (!natW || !natH) return;
        if (!stageNaturalW || !stageNaturalH) {{
          stageNaturalW = natW;
          stageNaturalH = natH;
        }}
        const tmp = document.createElement("canvas");
        tmp.width = natW;
        tmp.height = natH;
        const ctx = tmp.getContext("2d", {{ willReadFrequently: true }});
        ctx.drawImage(imgEl, 0, 0);
        const imgData = ctx.getImageData(0, 0, natW, natH).data;

        let minX = natW;
        let minY = natH;
        let maxX = -1;
        let maxY = -1;
        for (let y = 0; y < natH; y++) {{
          const rowOff = y * natW * 4;
          for (let x = 0; x < natW; x++) {{
            if (imgData[rowOff + x * 4 + 3] > 12) {{
              if (x < minX) minX = x;
              if (x > maxX) maxX = x;
              if (y < minY) minY = y;
              if (y > maxY) maxY = y;
            }}
          }}
        }}

        if (maxX < minX || maxY < minY) {{
          minX = 0;
          minY = 0;
          maxX = natW - 1;
          maxY = natH - 1;
        }}

        const cropW = maxX - minX + 1;
        const cropH = maxY - minY + 1;
        const cropCanvas = document.createElement("canvas");
        cropCanvas.width = cropW;
        cropCanvas.height = cropH;
        const cropCtx = cropCanvas.getContext("2d", {{ willReadFrequently: true }});
        cropCtx.drawImage(tmp, minX, minY, cropW, cropH, 0, 0, cropW, cropH);

        const croppedData = cropCtx.getImageData(0, 0, cropW, cropH).data;
        const alphaMask = new Uint8Array(cropW * cropH);
        for (let i = 0; i < cropW * cropH; i++) {{
          alphaMask[i] = croppedData[i * 4 + 3];
        }}

        state.bboxX = minX;
        state.bboxY = minY;
        state.cropW = cropW;
        state.cropH = cropH;
        state.alphaMask = alphaMask;
        state.cropCanvas = cropCanvas;
        state.trimmedUrl = cropCanvas.toDataURL("image/png");
        state.el.src = state.trimmedUrl;
        applyLayerTransform(state);
        renderLayerSidebar();
      }}

      function hitTestLayer(clientX, clientY) {{
        const fit = getStageFit();
        const sx = clientX - fit.rect.left;
        const sy = clientY - fit.rect.top;
        const topFirst = [...layerStates].sort(function (a, b) {{ return b.zIndex - a.zIndex; }});

        for (const st of topFirst) {{
          if (!st.visible || !st.cropW || !st.cropH) continue;
          const leftPx = fit.offsetX + st.bboxX * fit.fitScale + st.x;
          const topPx = fit.offsetY + st.bboxY * fit.fitScale + st.y;
          const wPx = st.cropW * fit.fitScale;
          const hPx = st.cropH * fit.fitScale;
          const cx = leftPx + wPx / 2;
          const cy = topPx + hPx / 2;

          const unscaledX = (sx - cx) / st.scale + wPx / 2;
          const unscaledY = (sy - cy) / st.scale + hPx / 2;
          if (unscaledX < 0 || unscaledY < 0 || unscaledX >= wPx || unscaledY >= hPx) {{
            continue;
          }}
          const px = Math.floor(unscaledX / fit.fitScale);
          const py = Math.floor(unscaledY / fit.fitScale);
          if (px < 0 || py < 0 || px >= st.cropW || py >= st.cropH) continue;
          if (st.alphaMask) {{
            if (st.alphaMask[py * st.cropW + px] > 12) {{
              return st;
            }}
          }} else {{
            return st;
          }}
        }}
        return null;
      }}

      layerStage.addEventListener("pointerdown", function (ev) {{
        const hit = hitTestLayer(ev.clientX, ev.clientY);
        if (!hit) return;
        ev.preventDefault();
        selectLayer(hit.index);
        dragState = {{
          state: hit,
          startX: ev.clientX,
          startY: ev.clientY,
          origX: hit.x,
          origY: hit.y,
          pointerId: ev.pointerId,
        }};
        layerStage.style.cursor = "grabbing";
        if (layerStage.setPointerCapture) {{
          layerStage.setPointerCapture(ev.pointerId);
        }}
      }});

      layerStage.addEventListener("pointermove", function (ev) {{
        if (dragState) {{
          dragState.state.x = dragState.origX + (ev.clientX - dragState.startX);
          dragState.state.y = dragState.origY + (ev.clientY - dragState.startY);
          applyLayerTransform(dragState.state);
          syncSelectedControls();
          return;
        }}
        const hit = hitTestLayer(ev.clientX, ev.clientY);
        layerStage.style.cursor = hit ? "grab" : "default";
      }});

      const endStageDrag = function () {{
        if (dragState) {{
          dragState = null;
          layerStage.style.cursor = "grab";
        }}
      }};
      layerStage.addEventListener("pointerup", endStageDrag);
      layerStage.addEventListener("pointercancel", endStageDrag);
      window.addEventListener("resize", function () {{
        for (const st of layerStates) {{
          applyLayerTransform(st);
        }}
      }});

      function syncSelectedControls() {{
        const st = layerStates.find(function (item) {{ return item.index === selectedLayerIdx; }});
        if (!st) {{
          selectedLayerTitle.textContent = "Слой не выбран";
          layerCoords.textContent = "Выбери слой и перетаскивай его по холсту.";
          return;
        }}
        selectedLayerTitle.textContent = st.name;
        const opPct = Math.round(st.opacity * 100);
        const scPct = Math.round(st.scale * 100);
        layerOpacityInput.value = String(opPct);
        opacityVal.textContent = opPct + "%";
        layerScaleInput.value = String(scPct);
        scaleVal.textContent = scPct + "%";
        layerCoords.textContent =
          st.name + " — смещение X: " + Math.round(st.x) + " px, Y: " + Math.round(st.y) + " px, масштаб: " + scPct + "%";
      }}

      function selectLayer(idx) {{
        selectedLayerIdx = idx;
        for (const st of layerStates) {{
          applyLayerTransform(st);
        }}
        renderLayerSidebar();
        syncSelectedControls();
      }}

      function moveLayerOrder(idx, delta) {{
        const ordered = [...layerStates].sort(function (a, b) {{ return a.zIndex - b.zIndex; }});
        const pos = ordered.findIndex(function (s) {{ return s.index === idx; }});
        const target = pos + delta;
        if (pos < 0 || target < 0 || target >= ordered.length) return;
        const tmp = ordered[pos].zIndex;
        ordered[pos].zIndex = ordered[target].zIndex;
        ordered[target].zIndex = tmp;
        for (const st of layerStates) {{
          applyLayerTransform(st);
        }}
        renderLayerSidebar();
      }}

      function renderLayerSidebar() {{
        while (layerList.firstChild) {{
          layerList.removeChild(layerList.firstChild);
        }}
        const topFirst = [...layerStates].sort(function (a, b) {{ return b.zIndex - a.zIndex; }});
        for (const st of topFirst) {{
          const li = document.createElement("li");
          li.className = "layer-row" + (st.index === selectedLayerIdx ? " active" : "");
          li.addEventListener("click", function () {{
            selectLayer(st.index);
          }});

          const left = document.createElement("div");
          left.className = "layer-row-left";

          const visBtn = document.createElement("button");
          visBtn.type = "button";
          visBtn.className = "mini-btn";
          visBtn.textContent = st.visible ? "👁" : "🚫";
          visBtn.title = st.visible ? "Скрыть слой" : "Показать слой";
          visBtn.addEventListener("click", function (ev) {{
            ev.stopPropagation();
            st.visible = !st.visible;
            applyLayerTransform(st);
            renderLayerSidebar();
          }});

          const nameSpan = document.createElement("span");
          nameSpan.className = "layer-row-name";
          nameSpan.textContent = st.name;

          left.appendChild(visBtn);
          left.appendChild(nameSpan);

          const btns = document.createElement("div");
          btns.className = "layer-row-btns";

          const upBtn = document.createElement("button");
          upBtn.type = "button";
          upBtn.className = "mini-btn";
          upBtn.textContent = "↑";
          upBtn.title = "Выше";
          upBtn.addEventListener("click", function (ev) {{
            ev.stopPropagation();
            moveLayerOrder(st.index, 1);
          }});

          const downBtn = document.createElement("button");
          downBtn.type = "button";
          downBtn.className = "mini-btn";
          downBtn.textContent = "↓";
          downBtn.title = "Ниже";
          downBtn.addEventListener("click", function (ev) {{
            ev.stopPropagation();
            moveLayerOrder(st.index, -1);
          }});

          const dlBtn = document.createElement("a");
          dlBtn.className = "mini-btn";
          dlBtn.href = st.trimmedUrl || st.url;
          dlBtn.download = "layer_" + st.index + ".png";
          dlBtn.textContent = "⬇";
          dlBtn.title = "Скачать слой PNG (без прозрачных полей)";
          dlBtn.addEventListener("click", function (ev) {{
            ev.stopPropagation();
          }});

          btns.appendChild(upBtn);
          btns.appendChild(downBtn);
          btns.appendChild(dlBtn);

          li.appendChild(left);
          li.appendChild(btns);
          layerList.appendChild(li);
        }}
      }}

      function renderLayersEditor(job) {{
        const layers = Array.isArray(job.layers) ? job.layers : [];
        if (job.status !== "succeeded" || layers.length === 0) {{
          layersCard.style.display = "none";
          currentLayersJobId = null;
          layerStates = [];
          while (layerStage.firstChild) {{
            layerStage.removeChild(layerStage.firstChild);
          }}
          return;
        }}
        layersCard.style.display = "block";
        if (currentLayersJobId === job.id && layerStates.length === layers.length) {{
          return;
        }}
        currentLayersJobId = job.id;
        layerStates = [];
        stageNaturalW = 0;
        stageNaturalH = 0;
        while (layerStage.firstChild) {{
          layerStage.removeChild(layerStage.firstChild);
        }}
        for (let i = 0; i < layers.length; i++) {{
          const layer = layers[i];
          const url =
            "/api/v1/jobs/" +
            encodeURIComponent(job.id) +
            "/layers/" +
            encodeURIComponent(String(layer.index));
          const img = document.createElement("img");
          img.className = "layer-node";
          img.alt = layer.name;
          img.draggable = false;

          const state = {{
            index: layer.index,
            name: layer.name,
            url: url,
            trimmedUrl: null,
            x: 0,
            y: 0,
            bboxX: 0,
            bboxY: 0,
            cropW: 0,
            cropH: 0,
            alphaMask: null,
            cropCanvas: null,
            scale: 1,
            opacity: 1,
            visible: true,
            zIndex: i + 1,
            el: img,
          }};

          const loader = new Image();
          loader.onload = function () {{
            trimLayerAlpha(loader, state);
          }};
          loader.src = url;

          layerStage.appendChild(img);
          layerStates.push(state);
        }}
        const defaultIdx = layerStates.length > 1 ? layerStates[1].index : layerStates[0].index;
        selectLayer(defaultIdx);
      }}

      layerOpacityInput.addEventListener("input", function () {{
        const st = layerStates.find(function (item) {{ return item.index === selectedLayerIdx; }});
        if (!st) return;
        st.opacity = Number(layerOpacityInput.value) / 100;
        applyLayerTransform(st);
        syncSelectedControls();
      }});

      layerScaleInput.addEventListener("input", function () {{
        const st = layerStates.find(function (item) {{ return item.index === selectedLayerIdx; }});
        if (!st) return;
        st.scale = Number(layerScaleInput.value) / 100;
        applyLayerTransform(st);
        syncSelectedControls();
      }});

      resetLayersBtn.addEventListener("click", function () {{
        layerStates.forEach(function (st, idx) {{
          st.x = 0;
          st.y = 0;
          st.scale = 1;
          st.opacity = 1;
          st.visible = true;
          st.zIndex = idx + 1;
          applyLayerTransform(st);
        }});
        renderLayerSidebar();
        syncSelectedControls();
      }});

      exportCompositeBtn.addEventListener("click", function () {{
        if (!layerStates.length || !stageNaturalW || !stageNaturalH) return;
        const fit = getStageFit();
        const canvas = document.createElement("canvas");
        canvas.width = stageNaturalW;
        canvas.height = stageNaturalH;
        const ctx = canvas.getContext("2d");
        const ordered = [...layerStates].sort(function (a, b) {{ return a.zIndex - b.zIndex; }});
        for (const st of ordered) {{
          if (!st.visible || !st.cropCanvas) continue;
          ctx.save();
          ctx.globalAlpha = st.opacity;
          const dx = st.x / fit.fitScale;
          const dy = st.y / fit.fitScale;
          const cx = st.bboxX + st.cropW / 2 + dx;
          const cy = st.bboxY + st.cropH / 2 + dy;
          ctx.translate(cx, cy);
          ctx.scale(st.scale, st.scale);
          ctx.drawImage(st.cropCanvas, -st.cropW / 2, -st.cropH / 2, st.cropW, st.cropH);
          ctx.restore();
        }}
        const a = document.createElement("a");
        a.href = canvas.toDataURL("image/png");
        a.download = "nanabanana_composite_" + (currentLayersJobId || "layers") + ".png";
        a.click();
      }});

      function renderJobState(job) {{
        jobLabel.textContent = job.input_filename + " (" + job.preset + ")";
        jobTiming.textContent =
          job.processing_ms !== null && job.processing_ms !== undefined
            ? " — " + job.processing_ms + " ms"
            : "";
        setStatus(job.status);

        showBefore("/api/v1/jobs/" + encodeURIComponent(job.id) + "/input");

        if (job.status === "succeeded") {{
          const resultUrl = "/api/v1/jobs/" + encodeURIComponent(job.id) + "/result";
          showAfter(resultUrl);
          downloadLink.href = resultUrl;
          downloadLink.download = "nanabanana_" + job.id;
          downloadLink.style.display = "inline-block";
          showError("");
        }} else if (job.status === "failed") {{
          showAfter(null);
          downloadLink.style.display = "none";
          const codePrefix = job.error_code ? "[" + job.error_code + "] " : "";
          showError(codePrefix + (job.error_message || "Processing failed."));
        }} else {{
          showAfter(null);
          downloadLink.style.display = "none";
          showError("");
        }}
        renderLayersEditor(job);
      }}

      async function loadRecentJobs() {{
        try {{
          const res = await fetch("/api/v1/jobs?limit=15");
          if (!res.ok) return;
          const data = await res.json();
          while (jobsList.firstChild) {{
            jobsList.removeChild(jobsList.firstChild);
          }}
          const jobs = Array.isArray(data.jobs) ? data.jobs : [];
          if (jobs.length === 0) {{
            const empty = document.createElement("li");
            empty.className = "job-sub";
            empty.textContent = "No jobs yet.";
            jobsList.appendChild(empty);
            return;
          }}
          for (const job of jobs) {{
            const li = document.createElement("li");
            li.className = "job-item";
            li.addEventListener("click", function () {{
              renderJobState(job);
            }});

            const left = document.createElement("div");
            left.className = "job-meta";

            const nameSpan = document.createElement("strong");
            nameSpan.textContent = job.input_filename;

            const presetSpan = document.createElement("span");
            presetSpan.className = "job-sub";
            presetSpan.textContent = job.preset;

            const idSpan = document.createElement("span");
            idSpan.className = "job-sub";
            idSpan.textContent = job.id.slice(0, 8);

            left.appendChild(nameSpan);
            left.appendChild(presetSpan);
            left.appendChild(idSpan);

            const right = document.createElement("div");
            right.className = "job-meta";

            if (job.processing_ms !== null && job.processing_ms !== undefined) {{
              const msSpan = document.createElement("span");
              msSpan.className = "job-sub";
              msSpan.textContent = job.processing_ms + " ms";
              right.appendChild(msSpan);
            }}

            const statusSpan = document.createElement("span");
            statusSpan.className = "status-pill status-" + job.status;
            statusSpan.textContent = job.status;
            right.appendChild(statusSpan);

            li.appendChild(left);
            li.appendChild(right);
            jobsList.appendChild(li);
          }}
        }} catch (_err) {{
          // Ignore transient polling errors for recent list
        }}
      }}

      async function pollJob(jobId) {{
        if (pollTimer !== null) {{
          clearTimeout(pollTimer);
          pollTimer = null;
        }}
        try {{
          const res = await fetch("/api/v1/jobs/" + encodeURIComponent(jobId));
          if (!res.ok) {{
            showError("Failed to fetch job status (HTTP " + res.status + ").");
            submitBtn.disabled = false;
            return;
          }}
          const payload = await res.json();
          const job = payload.job;
          renderJobState(job);
          if (job.status === "queued" || job.status === "processing") {{
            pollTimer = setTimeout(function () {{
              pollJob(jobId);
            }}, 350);
          }} else {{
            submitBtn.disabled = false;
            loadRecentJobs();
          }}
        }} catch (err) {{
          showError("Network error polling job: " + (err && err.message ? err.message : String(err)));
          submitBtn.disabled = false;
        }}
      }}

      fileInput.addEventListener("change", function () {{
        if (localPreviewUrl) {{
          URL.revokeObjectURL(localPreviewUrl);
          localPreviewUrl = null;
        }}
        const file = fileInput.files && fileInput.files[0];
        if (file) {{
          localPreviewUrl = URL.createObjectURL(file);
          showBefore(localPreviewUrl);
        }} else {{
          showBefore(null);
        }}
      }});

      presetSelect.addEventListener("change", updatePresetMeta);

      form.addEventListener("submit", async function (event) {{
        event.preventDefault();
        const file = fileInput.files && fileInput.files[0];
        if (!file) {{
          showError("Please choose an image file first.");
          return;
        }}
        showError("");
        submitBtn.disabled = true;
        setStatus("queued");
        jobLabel.textContent = file.name + " (" + presetSelect.value + ")";
        jobTiming.textContent = "";
        showAfter(null);
        downloadLink.style.display = "none";

        const formData = new FormData();
        formData.append("file", file);
        formData.append("preset", presetSelect.value);
        formData.append("prompt", promptInput.value);

        try {{
          const res = await fetch("/api/v1/jobs", {{
            method: "POST",
            body: formData,
          }});
          const payload = await res.json();
          if (!res.ok) {{
            const errMsg =
              payload && payload.error && payload.error.message
                ? "[" + payload.error.code + "] " + payload.error.message
                : "Upload failed (HTTP " + res.status + ").";
            showError(errMsg);
            setStatus("failed");
            submitBtn.disabled = false;
            return;
          }}
          renderJobState(payload.job);
          await loadRecentJobs();
          pollJob(payload.job.id);
        }} catch (err) {{
          showError("Upload request failed: " + (err && err.message ? err.message : String(err)));
          setStatus("failed");
          submitBtn.disabled = false;
        }}
      }});

      updatePresetMeta();
      loadRecentJobs();
    }})();
  </script>
</body>
</html>
"""
