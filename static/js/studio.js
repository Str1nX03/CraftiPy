// ============================================================================
// CraftiPy — Studio Client
// SSE streaming, undo history, file tree, code viewer, ZIP download
// ============================================================================

(function () {
  // ------------------------------------------------------------------
  // Global state
  // ------------------------------------------------------------------
  window.craftFiles = {};
  window.craftHistory = [];
  const MAX_HISTORY = 15;

  let abortController = null;
  let streamReader = null;
  let currentProvider = "nvidia"; // tracked from SSE status events

  // ------------------------------------------------------------------
  // DOM elements
  // ------------------------------------------------------------------
  const el = {
    generateForm: document.getElementById("generate-form"),
    refineForm: document.getElementById("refine-form"),
    promptInput: document.getElementById("prompt-input"),
    themeSelect: document.getElementById("theme-select"),
    fileInput: document.getElementById("file-input"),
    fileDrop: document.getElementById("file-drop"),
    fileList: document.getElementById("file-list"),
    generateBtn: document.getElementById("generate-btn"),
    stopBtn: document.getElementById("stop-btn"),
    refineBtn: document.getElementById("refine-btn"),
    refineInput: document.getElementById("refine-input"),
    undoBtn: document.getElementById("undo-btn"),
    undoCount: document.getElementById("undo-count"),
    downloadBtn: document.getElementById("download-btn"),
    previewFrame: document.getElementById("preview-frame"),
    statusBanner: document.getElementById("status-banner"),
    streamStatus: document.getElementById("stream-status"),
    tabPreview: document.getElementById("tab-preview"),
    tabCode: document.getElementById("tab-code"),
    previewViewport: document.getElementById("preview-viewport"),
    codeView: document.getElementById("code-view"),
    codeContent: document.getElementById("code-content"),
    codePath: document.getElementById("code-path"),
    fileTreeContent: document.getElementById("file-tree-content"),
    copyCodeBtn: document.getElementById("copy-code-btn"),
    fileNodeTemplate: document.getElementById("file-node-template"),
  };

  let selectedFiles = []; // File objects for upload
  let activeTab = "preview"; // 'preview' | 'code'
  let statusTimer = null;

  // ------------------------------------------------------------------
  // Helpers
  // ------------------------------------------------------------------
  function setStreaming(active) {
    if (active) {
      el.generateBtn.disabled = true;
      el.refineBtn.disabled = true;
      el.undoBtn.disabled = true;
      el.downloadBtn.disabled = true;
      el.stopBtn.style.display = "inline-flex";
      el.fileInput.disabled = true;
      el.promptInput.disabled = true;
      el.refineInput.disabled = true;
      el.streamStatus.textContent = "Streaming…";
      el.streamStatus.className = "stream-status streaming";
    } else {
      el.generateBtn.disabled = false;
      el.refineBtn.disabled = false;
      el.undoBtn.disabled = window.craftHistory.length === 0;
      el.downloadBtn.disabled =
        Object.keys(window.craftFiles).length === 0;
      el.stopBtn.style.display = "none";
      el.fileInput.disabled = false;
      el.promptInput.disabled = false;
      el.refineInput.disabled = false;
      el.streamStatus.textContent = "Idle";
      el.streamStatus.className = "stream-status";
      streamReader = null;
    }
  }

  function clearStatus() {
    if (statusTimer) {
      clearTimeout(statusTimer);
      statusTimer = null;
    }
    el.statusBanner.style.display = "none";
  }

  function showStatus(message, type = "info", duration = 8000) {
    clearStatus();
    el.statusBanner.textContent = message;
    el.statusBanner.className = `status-banner ${type}`;
    el.statusBanner.style.display = "block";
    if (duration > 0) {
      statusTimer = setTimeout(() => {
        el.statusBanner.style.display = "none";
      }, duration);
    }
  }

  function showStatusCountdown(message, seconds) {
    clearStatus();
    el.statusBanner.textContent = message;
    el.statusBanner.className = "status-banner warn";
    el.statusBanner.style.display = "block";

    let remaining = seconds;
    statusTimer = setInterval(() => {
      remaining -= 1;
      if (remaining <= 0) {
        clearInterval(statusTimer);
        statusTimer = null;
        el.statusBanner.style.display = "none";
        return;
      }
      el.statusBanner.textContent = `${message} (${remaining}s)`;
    }, 1000);
  }

  function escapeHtml(unsafe) {
    return unsafe
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");
  }

  function deepClone(obj) {
    return JSON.parse(JSON.stringify(obj));
  }

  function humanFileSize(bytes) {
    if (bytes === 0) return "0 B";
    const k = 1024;
    const sizes = ["B", "KB", "MB", "GB"];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return parseFloat((bytes / Math.pow(k, i)).toFixed(2)) + " " + sizes[i];
  }

  // ------------------------------------------------------------------
  // File selection (drag & drop + click)
  // ------------------------------------------------------------------
  selectedFiles = [];

  el.fileDrop.addEventListener("click", () => {
    el.fileInput.click();
  });

  el.fileDrop.addEventListener("dragover", (e) => {
    e.preventDefault();
    el.fileDrop.classList.add("drag-over");
  });

  el.fileDrop.addEventListener("dragleave", () => {
    el.fileDrop.classList.remove("drag-over");
  });

  el.fileDrop.addEventListener("drop", (e) => {
    e.preventDefault();
    el.fileDrop.classList.remove("drag-over");
    const files = Array.from(e.dataTransfer.files).filter((f) =>
      f.name.endsWith(".py")
    );
    addFiles(files);
  });

  el.fileInput.addEventListener("change", (e) => {
    const files = Array.from(e.target.files).filter((f) =>
      f.name.endsWith(".py")
    );
    addFiles(files);
    e.target.value = ""; // reset so same file can be re-selected
  });

  function addFiles(files) {
    for (const file of files) {
      if (selectedFiles.some((f) => f.name === file.name)) continue;
      selectedFiles.push(file);
    }
    renderFileList();
  }

  function removeFile(name) {
    selectedFiles = selectedFiles.filter((f) => f.name !== name);
    renderFileList();
  }

  function renderFileList() {
    el.fileList.innerHTML = "";
    for (const file of selectedFiles) {
      const div = document.createElement("div");
      div.className = "file-item";
      div.innerHTML = `
        <span class="file-name">${escapeHtml(file.name)} (${humanFileSize(file.size)})</span>
        <button type="button" class="file-remove" data-name="${escapeHtml(
          file.name
        )}">&times;</button>
      `;
      div.querySelector(".file-remove").addEventListener("click", () => {
        removeFile(file.name);
      });
      el.fileList.appendChild(div);
    }
  }

  // ------------------------------------------------------------------
  // SSE parser
  // ------------------------------------------------------------------
  function parseSSEStream(response) {
    return new ReadableStream({
      async start(controller) {
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";

        async function pump() {
          const { done, value } = await reader.read();
          if (done) {
            controller.close();
            return;
          }
          buffer += decoder.decode(value, { stream: true });

          // Split on blank-line event boundaries
          const parts = buffer.split(/\n\n/);
          buffer = parts.pop(); // keep incomplete tail

          for (const part of parts) {
            const lines = part.split("\n");
            let eventType = null;
            let dataChunks = [];

            for (const line of lines) {
              if (line.startsWith("event:")) {
                eventType = line.slice(6).trim();
              } else if (line.startsWith("data:")) {
                dataChunks.push(line.slice(5).trim());
              }
            }

            if (eventType && dataChunks.length) {
              const data = JSON.parse(dataChunks.join("\n"));
              controller.enqueue({ event: eventType, data });
            }
          }

          await pump();
        }

        await pump();
      },
    });
  }

  // ------------------------------------------------------------------
  // Render file tree + code viewer
  // ------------------------------------------------------------------
  function renderFileTree() {
    const paths = Object.keys(window.craftFiles).sort();
    el.fileTreeContent.innerHTML = "";

    for (const path of paths) {
      const div = document.createElement("div");
      div.className = "file-node";
      div.dataset.path = path;
      div.textContent = path;
      div.addEventListener("click", () => showCode(path));
      el.fileTreeContent.appendChild(div);
    }

    // Highlight active file
    const active = el.fileTreeContent.querySelector(
      `.file-node[data-path="${escapeHtmlSelector(el.codePath.textContent)}"]`
    );
    if (active) {
      active.classList.add("active");
    }
  }

  // CSS.escape for selectors (safe fallback)
  function escapeHtmlSelector(sel) {
    return sel.replace(/[!"#$%&'()*+,./:;<=>?@[\\]^`{|}~]/g, "\\$&");
  }

  function showCode(path) {
    const content = window.craftFiles[path];
    if (content === undefined) return;

    el.codePath.textContent = path;
    el.codeContent.textContent = content;
    el.codePath.dataset.path = path;

    activeTab = "code";
    el.tabPreview.classList.remove("active");
    el.tabCode.classList.add("active");
    el.previewViewport.style.display = "none";
    el.codeView.style.display = "block";

    renderFileTree();
  }

  function showPreview() {
    activeTab = "preview";
    el.tabPreview.classList.add("active");
    el.tabCode.classList.remove("active");
    el.previewViewport.style.display = "block";
    el.codeView.style.display = "none";
    renderFileTree();
  }

  el.tabPreview.addEventListener("click", showPreview);
  el.tabCode.addEventListener("click", () => {
    const path =
      el.codePath.dataset.path || Object.keys(window.craftFiles)[0];
    if (path) showCode(path);
  });

  el.copyCodeBtn.addEventListener("click", () => {
    navigator.clipboard.writeText(el.codeContent.textContent);
    const original = el.copyCodeBtn.textContent;
    el.copyCodeBtn.textContent = "Copied!";
    setTimeout(() => {
      el.copyCodeBtn.textContent = original;
    }, 1200);
  });

  // ------------------------------------------------------------------
  // Update preview iframe
  // ------------------------------------------------------------------
  function updatePreview(files) {
    const entry =
      files["templates/index.html"] ||
      Object.values(files).find((_) => /<html/i.test(_)) ||
      "";
    el.previewFrame.srcdoc = entry;
  }

  // ------------------------------------------------------------------
  // Push history snapshot
  // ------------------------------------------------------------------
  function pushHistory() {
    if (Object.keys(window.craftFiles).length === 0) return;

    window.craftHistory.push(deepClone(window.craftFiles));
    if (window.craftHistory.length > MAX_HISTORY) {
      window.craftHistory.shift();
    }
    el.undoBtn.disabled = false;
    el.undoCount.textContent = window.craftHistory.length;
  }

  // ------------------------------------------------------------------
  // Undo
  // ------------------------------------------------------------------
  function undoLastRefinement() {
    if (window.craftHistory.length === 0) return;

    const previous = window.craftHistory.pop();
    window.craftFiles = deepClone(previous);
    el.undoCount.textContent = window.craftHistory.length;
    el.undoBtn.disabled = window.craftHistory.length === 0;

    updatePreview(window.craftFiles);
    renderFileTree();
    if (activeTab === "code") {
      const path = el.codePath.dataset.path;
      if (path && window.craftFiles[path] !== undefined) {
        showCode(path);
      }
    }

    showStatus("Undid last refinement", "info", 3000);
  }

  el.undoBtn.addEventListener("click", undoLastRefinement);

  // ------------------------------------------------------------------
  // Download ZIP
  // ------------------------------------------------------------------
  async function downloadZip() {
    if (Object.keys(window.craftFiles).length === 0) return;

    try {
      const res = await fetch("/api/download", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          files: window.craftFiles,
          project_name: "craftipy-site",
        }),
      });

      if (!res.ok) {
        const err = await res.json();
        showStatus(err.message || "Download failed", "error");
        return;
      }

      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "craftipy-site.zip";
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);

      showStatus("ZIP downloaded", "info", 3000);
    } catch (err) {
      showStatus("Download failed: " + err.message, "error");
    }
  }

  el.downloadBtn.addEventListener("click", downloadZip);

  // ------------------------------------------------------------------
  // Generate
  // ------------------------------------------------------------------
  async function handleGenerate(e) {
    e.preventDefault();

    const prompt = el.promptInput.value.trim();
    if (!prompt) {
      showStatus("Prompt is required", "error");
      return;
    }

    const themeId = el.themeSelect.value;

    const formData = new FormData();
    formData.append("prompt", prompt);
    formData.append("theme_id", themeId);
    for (const file of selectedFiles) {
      formData.append("files", file);
    }

    setStreaming(true);
    clearStatus();
    showStatus("Generating UI…", "info");
    window.craftFiles = {};
    window.craftHistory = [];
    el.undoBtn.disabled = true;
    el.undoCount.textContent = "0";
    el.downloadBtn.disabled = true;

    // Switch to code mode immediately so the user sees live coding
    window.craftFiles["templates/index.html"] = "";
    showCode("templates/index.html");

    abortController = new AbortController();

    // Fetch timeout: abort if the server doesn't respond within 15s
    const fetchTimeout = setTimeout(() => abortController.abort(), 15000);

    try {
      const res = await fetch("/api/generate", {
        method: "POST",
        body: formData,
        signal: abortController.signal,
      });

      clearTimeout(fetchTimeout);

      if (!res.ok) {
        if (res.status === 429) {
          const err = await res.json();
          const retryAfter = err.details?.retry_after || 30;
          showStatusCountdown(
            `Rate limited. Retry after ${Math.ceil(retryAfter)}s`,
            Math.ceil(retryAfter)
          );
          return;
        }
        const err = await res.json();
        showStatus(err.message || "Generation failed", "error");
        setStreaming(false);
        return;
      }

      streamReader = parseSSEStream(res).getReader();

      while (true) {
        const { done, value } = await streamReader.read();
        if (done) break;

        const { event, data } = value;
        console.log("[CraftiPy SSE]", event, data);

        switch (event) {
          case "file_start":
            window.craftFiles[data.path] = "";
            renderFileTree();
            // Switch to code mode so the user sees live coding as it happens
            showCode(data.path);
            break;

          case "file_chunk":
            if (data.path !== undefined) {
              window.craftFiles[data.path] =
                (window.craftFiles[data.path] || "") + data.chunk;
              // Live-update the code view if this is the file currently on screen
              if (
                activeTab === "code" &&
                el.codePath.dataset.path === data.path
              ) {
                el.codeContent.textContent = window.craftFiles[data.path];
              }
            }
            break;

          case "file_end":
            renderFileTree();
            break;

          case "status":
            showStatus(data.message || "Working…", "info", 0);
            if (data.provider) {
              currentProvider = data.provider;
            }
            break;

          case "error":
            showStatus(data.message || "Error", "error");
            if (data.code === "client_disconnect") {
              setStreaming(false);
              return;
            }
            break;

          case "done":
            window.craftFiles = data.files || {};
            // Auto-switch to preview mode when generation is complete
            showPreview();
            updatePreview(window.craftFiles);
            renderFileTree();
            el.downloadBtn.disabled = false;
            showStatus(
              "Generation complete — preview ready",
              "info",
              3000
            );
            setStreaming(false);
            return;
        }
      }
    } catch (err) {
      clearTimeout(fetchTimeout);
      if (err.name === "AbortError") {
        showStatus("Request timed out — server took too long to respond", "error", 5000);
      } else {
        showStatus("Generation error: " + err.message, "error");
      }
      setStreaming(false);
    }
  }

  el.generateForm.addEventListener("submit", handleGenerate);

  el.stopBtn.addEventListener("click", () => {
    if (abortController) {
      abortController.abort();
    }
    if (streamReader) {
      streamReader.cancel().catch(() => {});
    }
    setStreaming(false);
  });

  // ------------------------------------------------------------------
  // Refine
  // ------------------------------------------------------------------
  async function handleRefine(e) {
    e.preventDefault();

    const instruction = el.refineInput.value.trim();
    if (!instruction) {
      showStatus("Instruction is required", "error");
      return;
    }

    if (Object.keys(window.craftFiles).length === 0) {
      showStatus("No files to refine. Generate first.", "error");
      return;
    }

    const themeId = el.themeSelect.value;

    pushHistory();

    const body = {
      instruction,
      current_files: deepClone(window.craftFiles),
      theme_id: themeId,
    };

    setStreaming(true);
    clearStatus();
    showStatus("Refining UI…", "info");

    abortController = new AbortController();

    // Fetch timeout: abort if the server doesn't respond within 15s
    const fetchTimeout = setTimeout(() => abortController.abort(), 15000);

    try {
      const res = await fetch("/api/refine", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
        signal: abortController.signal,
      });

      clearTimeout(fetchTimeout);

      if (!res.ok) {
        if (res.status === 429) {
          const err = await res.json();
          const retryAfter = err.details?.retry_after || 30;
          showStatusCountdown(
            `Rate limited. Retry after ${Math.ceil(retryAfter)}s`,
            Math.ceil(retryAfter)
          );
          return;
        }
        const err = await res.json();
        showStatus(err.message || "Refinement failed", "error");
        setStreaming(false);
        return;
      }

      streamReader = parseSSEStream(res).getReader();

      while (true) {
        const { done, value } = await streamReader.read();
        if (done) break;

        const { event, data } = value;
        console.log("[CraftiPy SSE]", event, data);

        switch (event) {
          case "file_start":
            break;

          case "file_chunk":
            if (data.path !== undefined) {
              window.craftFiles[data.path] =
                (window.craftFiles[data.path] || "") + data.chunk;
            }
            break;

          case "file_end":
            break;

          case "status":
            showStatus(data.message || "Working…", "info", 0);
            if (data.provider) {
              currentProvider = data.provider;
            }
            break;

          case "error":
            showStatus(data.message || "Error", "error");
            if (data.code === "client_disconnect") {
              setStreaming(false);
              return;
            }
            break;

          case "done":
            window.craftFiles = data.files || {};
            updatePreview(window.craftFiles);
            renderFileTree();
            el.downloadBtn.disabled = false;
            el.undoBtn.disabled = false;
            el.undoCount.textContent = window.craftHistory.length;
            showStatus("Refinement complete", "info", 3000);
            setStreaming(false);
            return;
        }
      }
    } catch (err) {
      clearTimeout(fetchTimeout);
      if (err.name === "AbortError") {
        showStatus("Request timed out — server took too long to respond", "error", 5000);
      } else {
        showStatus("Refinement error: " + err.message, "error");
      }
      setStreaming(false);
    }
  }

  el.refineForm.addEventListener("submit", handleRefine);

  // ------------------------------------------------------------------
  // Keyboard shortcuts
  // ------------------------------------------------------------------
  document.addEventListener("keydown", (e) => {
    // Cmd/Ctrl + Enter to generate (when focused on prompt)
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
      if (document.activeElement === el.promptInput) {
        e.preventDefault();
        el.generateForm.requestSubmit();
      }
      if (document.activeElement === el.refineInput) {
        e.preventDefault();
        el.refineForm.requestSubmit();
      }
    }
    // Cmd/Ctrl + Z to undo
    if ((e.metaKey || e.ctrlKey) && e.key === "z" && !e.shiftKey) {
      if (!el.generateBtn.disabled && !el.refineBtn.disabled) {
        e.preventDefault();
        undoLastRefinement();
      }
    }
  });

  // ------------------------------------------------------------------
  // Init
  // ------------------------------------------------------------------
  el.undoBtn.disabled = true;
  el.downloadBtn.disabled = true;
  el.stopBtn.style.display = "none";

  renderFileTree();
  // Default to code mode — the studio opens ready to write code
  el.tabPreview.classList.remove("active");
  el.tabCode.classList.add("active");
  el.previewViewport.style.display = "none";
  el.codeView.style.display = "block";
  el.codePath.textContent = "templates/index.html";
  el.codePath.dataset.path = "templates/index.html";
  el.codeContent.textContent = "";
})();
