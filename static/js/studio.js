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
  window.craftSrcdoc = "";
  const MAX_HISTORY = 15;

  let abortController = null;
  let streamReader = null;
  let stoppedByUser = false;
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
    codeLiveText: document.getElementById("code-live-text"),
    liveDot: document.getElementById("live-dot"),
    codeThinking: document.getElementById("code-thinking"),
    thinkingTitle: document.getElementById("thinking-title"),
    thinkingPreview: document.getElementById("thinking-preview"),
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
  function setLiveStatus(text, active) {
    el.codeLiveText.textContent = text || "";
    el.liveDot.classList.toggle("active", Boolean(active));
  }

  function showThinking(title, preview) {
    el.codeThinking.style.display = "block";
    el.thinkingTitle.textContent = title || "Thinking…";
    el.thinkingPreview.textContent = preview || "";
  }

  function clearThinking() {
    el.codeThinking.style.display = "none";
    el.thinkingTitle.textContent = "Thinking…";
    el.thinkingPreview.textContent = "";
  }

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
      clearThinking();
      el.liveDot.classList.remove("active");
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

        function emitPart(part) {
          let eventType = null;
          const dataChunks = [];

          for (const line of part.split(/\r?\n/)) {
            if (line.startsWith("event:")) {
              eventType = line.slice(6).trim();
            } else if (line.startsWith("data:")) {
              dataChunks.push(line.slice(5).trim());
            }
          }

          if (!eventType || dataChunks.length === 0) return;
          try {
            const data = JSON.parse(dataChunks.join("\n"));
            controller.enqueue({ event: eventType, data });
          } catch (err) {
            console.error("[CraftiPy SSE] malformed event", part, err);
          }
        }

        try {
          while (true) {
            const { done, value } = await reader.read();
            if (done) break;

            buffer += decoder.decode(value, { stream: true });

            // Split on blank-line event boundaries (handles \n and \r\n)
            const parts = buffer.split(/\r?\n\r?\n/);
            buffer = parts.pop(); // keep incomplete tail

            for (const part of parts) emitPart(part);
          }

          buffer += decoder.decode();
          if (buffer.trim()) emitPart(buffer);
          controller.close();
        } catch (err) {
          controller.error(err);
        }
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
    el.codeView.style.display = "flex";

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
  function updatePreview(files, srcdoc) {
    if (typeof srcdoc === "string" && srcdoc.length > 0) {
      el.previewFrame.srcdoc = srcdoc;
      return;
    }
    const entry =
      files["templates/index.html"] ||
      Object.values(files).find((_) => /<html/i.test(_)) ||
      "";
    el.previewFrame.srcdoc = entry;
  }

  function scrollCodeToBottom() {
    const pre = el.codeContent.closest("pre") || el.codeContent;
    pre.scrollTop = pre.scrollHeight;
  }

  function restoreLastSnapshot() {
    if (window.craftHistory.length === 0) return;
    const previous = window.craftHistory.pop();
    window.craftFiles = deepClone(previous.files || previous);
    window.craftSrcdoc = previous.srcdoc || "";
    el.undoCount.textContent = window.craftHistory.length;
    el.undoBtn.disabled = window.craftHistory.length === 0;
    updatePreview(window.craftFiles, window.craftSrcdoc);
    renderFileTree();
  }

  // ------------------------------------------------------------------
  // Push history snapshot
  // ------------------------------------------------------------------
  function pushHistory() {
    if (Object.keys(window.craftFiles).length === 0) return;

    window.craftHistory.push({
      files: deepClone(window.craftFiles),
      srcdoc: window.craftSrcdoc || "",
    });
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
    // Back-compat: older snapshots stored files directly
    window.craftFiles = deepClone(previous.files || previous);
    window.craftSrcdoc = previous.srcdoc || "";
    el.undoCount.textContent = window.craftHistory.length;
    el.undoBtn.disabled = window.craftHistory.length === 0;

    updatePreview(window.craftFiles, window.craftSrcdoc);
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
    window.craftFiles = {};
    window.craftHistory = [];
    window.craftSrcdoc = "";
    el.undoBtn.disabled = true;
    el.undoCount.textContent = "0";
    el.downloadBtn.disabled = true;

    // Switch to code mode immediately so the user sees live activity + coding
    window.craftFiles["templates/index.html"] = "";
    showCode("templates/index.html");
    setLiveStatus("Connecting…", true);
    showThinking("Connecting to the model…", "");

    abortController = new AbortController();
    stoppedByUser = false;

    // Fetch timeout: abort if the server doesn't start responding within 20s
    const fetchTimeout = setTimeout(() => abortController.abort(), 20000);

    try {
      const res = await fetch("/api/generate", {
        method: "POST",
        body: formData,
        signal: abortController.signal,
      });

      clearTimeout(fetchTimeout);

      if (!res.ok) {
        if (res.status === 429) {
          const err = await res.json().catch(() => ({}));
          const retryAfter = err.details?.retry_after || 30;
          showStatusCountdown(
            `Rate limited. Retry after ${Math.ceil(retryAfter)}s`,
            Math.ceil(retryAfter)
          );
          setLiveStatus("Rate limited", false);
          setStreaming(false);
          return;
        }
        const err = await res.json().catch(() => ({}));
        setLiveStatus("Failed", false);
        showStatus(
          err.message || err.detail || "Generation failed",
          "error"
        );
        setStreaming(false);
        return;
      }

      streamReader = parseSSEStream(res).getReader();
      let receivedDone = false;
      let lastError = null;

      while (true) {
        const { done, value } = await streamReader.read();
        if (done) break;

        const { event, data } = value;

        switch (event) {
          case "file_start":
            clearThinking();
            window.craftFiles[data.path] = "";
            renderFileTree();
            setLiveStatus(`Writing ${data.path}…`, true);
            el.streamStatus.textContent = `Writing ${data.path.split("/").pop()}…`;
            // Stay in code mode so the user sees live coding as it happens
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
                scrollCodeToBottom();
              }
            }
            break;

          case "file_end":
            setLiveStatus(`Finished ${data.path}`, true);
            renderFileTree();
            break;

          case "status": {
            if (data.provider) {
              currentProvider = data.provider;
            }
            const provider = data.provider || currentProvider;
            if (data.kind === "thinking") {
              showThinking(`${provider} is thinking…`, data.preview || "");
              setLiveStatus(`${provider} is thinking…`, true);
              el.streamStatus.textContent = `${provider} is thinking…`;
            } else {
              clearThinking();
              const msg = data.message || "Working…";
              setLiveStatus(msg, true);
              el.streamStatus.textContent = msg;
            }
            break;
          }

          case "error":
            lastError = data.message || "Error";
            clearThinking();
            setLiveStatus(lastError, false);
            showStatus(lastError, "error", 0);
            if (data.code === "client_disconnect") {
              setStreaming(false);
              return;
            }
            break;

          case "done":
            receivedDone = true;
            clearThinking();
            setLiveStatus("Done", false);
            window.craftFiles = data.files || {};
            window.craftSrcdoc = data.srcdoc || "";
            // Auto-switch to preview mode when generation is complete
            showPreview();
            updatePreview(window.craftFiles, window.craftSrcdoc);
            renderFileTree();
            el.downloadBtn.disabled =
              Object.keys(window.craftFiles).length === 0;
            showStatus("Generation complete — preview ready", "info", 4000);
            setStreaming(false);
            return;
        }
      }

      // Stream closed without a done event
      if (!receivedDone) {
        clearThinking();
        setLiveStatus(lastError || "No output", false);
        showStatus(
          lastError ||
            "Generation ended without producing files. Please try again.",
          "error",
          0
        );
        setStreaming(false);
      }
    } catch (err) {
      clearTimeout(fetchTimeout);
      clearThinking();
      if (err.name === "AbortError") {
        setLiveStatus(stoppedByUser ? "Stopped" : "Timed out", false);
        if (stoppedByUser) {
          showStatus("Generation stopped", "info", 3000);
        } else {
          showStatus(
            "Request timed out — server took too long to respond",
            "error",
            5000
          );
        }
      } else {
        setLiveStatus("Error", false);
        showStatus("Generation error: " + err.message, "error", 0);
      }
      setStreaming(false);
    }
  }

  el.generateForm.addEventListener("submit", handleGenerate);

  el.stopBtn.addEventListener("click", () => {
    stoppedByUser = true;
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
    const currentPath =
      el.codePath.dataset.path || Object.keys(window.craftFiles)[0];
    if (currentPath) showCode(currentPath);
    setLiveStatus("Connecting…", true);
    showThinking("Connecting to the model…", "");

    abortController = new AbortController();
    stoppedByUser = false;

    // Fetch timeout: abort if the server doesn't start responding within 20s
    const fetchTimeout = setTimeout(() => abortController.abort(), 20000);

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
          const err = await res.json().catch(() => ({}));
          const retryAfter = err.details?.retry_after || 30;
          showStatusCountdown(
            `Rate limited. Retry after ${Math.ceil(retryAfter)}s`,
            Math.ceil(retryAfter)
          );
          setLiveStatus("Rate limited", false);
          setStreaming(false);
          return;
        }
        const err = await res.json().catch(() => ({}));
        setLiveStatus("Failed", false);
        showStatus(
          err.message || err.detail || "Refinement failed",
          "error"
        );
        setStreaming(false);
        return;
      }

      streamReader = parseSSEStream(res).getReader();
      let receivedDone = false;
      let lastError = null;
      let updatedPaths = new Set();

      while (true) {
        const { done, value } = await streamReader.read();
        if (done) break;

        const { event, data } = value;

        switch (event) {
          case "file_start":
            clearThinking();
            // Refinement replaces the full content of each changed file
            window.craftFiles[data.path] = "";
            updatedPaths.add(data.path);
            renderFileTree();
            setLiveStatus(`Updating ${data.path}…`, true);
            el.streamStatus.textContent = `Updating ${data.path.split("/").pop()}…`;
            showCode(data.path);
            break;

          case "file_chunk":
            if (data.path !== undefined) {
              window.craftFiles[data.path] =
                (window.craftFiles[data.path] || "") + data.chunk;
              if (
                activeTab === "code" &&
                el.codePath.dataset.path === data.path
              ) {
                el.codeContent.textContent = window.craftFiles[data.path];
                scrollCodeToBottom();
              }
            }
            break;

          case "file_end":
            setLiveStatus(`Finished ${data.path}`, true);
            renderFileTree();
            break;

          case "status": {
            if (data.provider) {
              currentProvider = data.provider;
            }
            const provider = data.provider || currentProvider;
            if (data.kind === "thinking") {
              showThinking(`${provider} is thinking…`, data.preview || "");
              setLiveStatus(`${provider} is thinking…`, true);
              el.streamStatus.textContent = `${provider} is thinking…`;
            } else {
              clearThinking();
              const msg = data.message || "Working…";
              setLiveStatus(msg, true);
              el.streamStatus.textContent = msg;
            }
            break;
          }

          case "error":
            lastError = data.message || "Error";
            clearThinking();
            setLiveStatus(lastError, false);
            showStatus(lastError, "error", 0);
            if (data.code === "client_disconnect") {
              setStreaming(false);
              return;
            }
            break;

          case "done":
            receivedDone = true;
            clearThinking();
            setLiveStatus("Done", false);
            window.craftFiles = data.files || {};
            window.craftSrcdoc = data.srcdoc || "";
            showPreview();
            updatePreview(window.craftFiles, window.craftSrcdoc);
            renderFileTree();
            el.downloadBtn.disabled =
              Object.keys(window.craftFiles).length === 0;
            el.undoBtn.disabled = window.craftHistory.length === 0;
            el.undoCount.textContent = window.craftHistory.length;
            showStatus("Refinement complete — preview ready", "info", 4000);
            setStreaming(false);
            return;
        }
      }

      if (!receivedDone) {
        clearThinking();
        setLiveStatus(lastError || "No changes", false);
        // Restore pre-refinement state so failed/partial refinements don't clobber files
        restoreLastSnapshot();
        showStatus(
          lastError ||
            "Refinement ended without returning any changed files.",
          "error",
          0
        );
        setStreaming(false);
      }
    } catch (err) {
      clearTimeout(fetchTimeout);
      clearThinking();
      setLiveStatus(stoppedByUser ? "Stopped" : "Error", false);
      restoreLastSnapshot();
      if (err.name === "AbortError") {
        if (stoppedByUser) {
          showStatus("Refinement stopped", "info", 3000);
        } else {
          showStatus(
            "Request timed out — server took too long to respond",
            "error",
            5000
          );
        }
      } else {
        showStatus("Refinement error: " + err.message, "error", 0);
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
  activeTab = "code";
  el.tabPreview.classList.remove("active");
  el.tabCode.classList.add("active");
  el.previewViewport.style.display = "none";
  el.codeView.style.display = "flex";
  el.codePath.textContent = "templates/index.html";
  el.codePath.dataset.path = "templates/index.html";
  el.codeContent.textContent = "";
  clearThinking();
  setLiveStatus("Ready", false);
})();
