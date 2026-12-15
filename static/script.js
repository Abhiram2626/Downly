
const $ = (id) => document.getElementById(id);

let currentJobId = null;
let pollTimer = null;
let historyItems = [];

// FORMAT FILE SIZE
function formatBytes(bytes) {
  const value = Number(bytes || 0);

  if (value < 1024) return `${value} B`;
  if (value < 1024 ** 2) return `${(value / 1024).toFixed(1)} KB`;
  if (value < 1024 ** 3) return `${(value / 1024 ** 2).toFixed(1)} MB`;

  return `${(value / 1024 ** 3).toFixed(2)} GB`;
}

// FORMAT VIDEO DURATION
function formatDuration(seconds) {
  if (seconds == null) return "Duration unavailable";

  const n = Number(seconds);
  const h = Math.floor(n / 3600);
  const m = Math.floor((n % 3600) / 60);
  const s = Math.floor(n % 60);

  return h
    ? `${h}:${String(m).padStart(2,"0")}:${String(s).padStart(2,"0")}`
    : `${m}:${String(s).padStart(2,"0")}`;
}

// SHOW MESSAGES
function setMessage(text, type = "") {
  $("message").textContent = text;
  $("message").className = `message ${type}`;
}

// API REQUEST
async function requestJson(url, options = {}) {
  const response = await fetch(url, options);
  const data = await response.json();

  if (!response.ok) {
    throw new Error(
      data.error || `Request failed (${response.status})`
    );
  }

  return data;
}

// VIDEO PREVIEW
async function previewVideo() {
  const url = $("urlInput").value.trim();

  if (!url) {
    return setMessage("Paste a YouTube URL first.", "error");
  }

  $("previewBtn").disabled = true;
  $("previewBtn").textContent = "Checking...";

  setMessage("Getting video details...");

  try {
    const data = await requestJson("/preview", {
      method: "POST",
      headers: {
        "Content-Type": "application/json"
      },
      body: JSON.stringify({ url })
    });

    $("thumbnail").src = data.thumbnail || "";
    $("thumbnail").alt = data.title || "Video thumbnail";

    $("videoTitle").textContent =
      data.title || "Untitled video";

    $("videoChannel").textContent =
      data.channel || "Unknown creator";

    $("durationBadge").textContent =
      formatDuration(data.duration);

    $("previewCard").classList.remove("hidden");

    setMessage("Video is ready to download.", "success");

  } catch (error) {
    $("previewCard").classList.add("hidden");
    setMessage(error.message, "error");

  } finally {
    $("previewBtn").disabled = false;
    $("previewBtn").textContent = "Preview";
  }
}

// FORMAT OPTIONS
function updateFormatOptions() {
  const isMp3 = $("format").value === "mp3";

  $("qualityWrap").classList.toggle(
    "hidden",
    isMp3
  );
}

// START DOWNLOAD
async function startDownload() {
  const url = $("urlInput").value.trim();

  if (!url) {
    return setMessage("Paste a YouTube URL first.", "error");
  }

  if (currentJobId) {
    return setMessage("A download is already running.", "error");
  }

  $("downloadBtn").disabled = true;

  setMessage("Starting download...");

  $("progressSection").classList.remove("hidden");

  $("status").textContent = "Starting...";
  $("percent").textContent = "0%";
  $("progressBar").style.width = "0%";

  $("downloadDetails").textContent =
    "Connecting to YouTube...";

  try {
    const data = await requestJson("/download", {
      method: "POST",
      headers: {
        "Content-Type": "application/json"
      },
      body: JSON.stringify({
        url,
        format: $("format").value,
        quality: $("quality").value
      })
    });

    currentJobId = data.job_id;

    pollProgress();

  } catch (error) {
    $("downloadBtn").disabled = false;

    $("progressSection").classList.add("hidden");

    setMessage(error.message, "error");
  }
}

// CHECK DOWNLOAD PROGRESS
async function pollProgress() {
  if (!currentJobId) return;

  try {
    const data = await requestJson(
      `/progress/${currentJobId}`
    );

    const percent = Math.max(
      0,
      Math.min(100, Number(data.percent || 0))
    );

    $("percent").textContent =
      `${Math.round(percent)}%`;

    $("progressBar").style.width =
      `${percent}%`;

    const labels = {
      queued: "Queued...",
      starting: "Starting download...",
      downloading: "Downloading...",
      processing: "Processing media...",
      completed: "Download complete!",
      cancelled: "Download cancelled",
      error: "Download failed"
    };

    $("status").textContent =
      labels[data.status] || "Working...";

    const speed = data.speed
      ? `${formatBytes(data.speed)}/s`
      : "";

    const eta = data.eta != null
      ? `${data.eta}s left`
      : "";

    const sizes = data.total
      ? `${formatBytes(data.downloaded)} / ${formatBytes(data.total)}`
      : "";

    $("downloadDetails").textContent =
      [sizes, speed, eta].filter(Boolean).join(" · ")
      || "Please wait...";

    // COMPLETED
    if (data.status === "completed") {
      const jobId = currentJobId;

      currentJobId = null;

      $("downloadBtn").disabled = false;
      $("cancelBtn").disabled = true;

      $("downloadDetails").textContent =
        "Preparing your file...";

      await downloadBlob(
        `/file/${jobId}`,
        "downly-download"
      );

      setMessage(
        "Your download is ready.",
        "success"
      );

      await loadHistory();

      $("cancelBtn").disabled = false;

      return;
    }

    // CANCELLED
    if (data.status === "cancelled") {
      currentJobId = null;

      $("downloadBtn").disabled = false;
      $("cancelBtn").disabled = false;

      setMessage("Download cancelled.", "error");

      return;
    }

    // ERROR
    if (data.status === "error") {
      currentJobId = null;

      $("downloadBtn").disabled = false;
      $("cancelBtn").disabled = false;

      setMessage(
        data.error || "Download failed.",
        "error"
      );

      return;
    }

    pollTimer = setTimeout(pollProgress, 1000);

  } catch (error) {
    currentJobId = null;

    $("downloadBtn").disabled = false;
    $("cancelBtn").disabled = false;

    setMessage(error.message, "error");
  }
}

// DOWNLOAD FILE
async function downloadBlob(url, fallbackName) {
  const response = await fetch(url);

  if (!response.ok) {
    let message = "Could not retrieve the downloaded file.";

    try {
      const data = await response.json();
      message = data.error || message;
    } catch (_) {}

    throw new Error(message);
  }

  const blob = await response.blob();

  const objectUrl = URL.createObjectURL(blob);

  const anchor = document.createElement("a");

  anchor.href = objectUrl;
  anchor.download = fallbackName;

  document.body.appendChild(anchor);

  anchor.click();
  anchor.remove();

  URL.revokeObjectURL(objectUrl);
}

// CANCEL DOWNLOAD
async function cancelDownload() {
  if (!currentJobId) return;

  $("cancelBtn").disabled = true;

  try {
    await requestJson(
      `/cancel/${currentJobId}`,
      { method: "POST" }
    );

    $("status").textContent = "Cancelling...";

  } catch (error) {
    setMessage(error.message, "error");

    $("cancelBtn").disabled = false;
  }
}

// DASHBOARD STATISTICS
async function loadDashboard() {
  try {
    const data = await requestJson("/stats");

    $("statTotal").textContent =
      data.total_downloads;

    $("statMP4").textContent =
      data.mp4_downloads;

    $("statMP3").textContent =
      data.mp3_downloads;

    $("statStorage").textContent =
      formatBytes(data.storage_used);

  } catch (error) {
    console.error("Dashboard error:", error);
  }
}

// SAFE HTML TEXT
function escapeHtml(value) {
  return String(value ?? "").replace(
    /[&<>"']/g,
    char => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;"
    }[char])
  );
}

// RENDER HISTORY
function renderHistory() {
  const query = $("historySearch")
    .value.trim().toLowerCase();

  const filter = $("historyFilter").value;

  const filtered = historyItems.filter(item => {
    const matchesText =
      `${item.title} ${item.channel} ${item.filename}`
        .toLowerCase()
        .includes(query);

    return matchesText &&
      (filter === "all" || item.format === filter);
  });

  $("historyCount").textContent =
    historyItems.length;

  if (!filtered.length) {
    $("historyList").innerHTML = `
      <div class="empty-state">
        <div class="empty-icon">◷</div>
        <p>
          ${historyItems.length
            ? "No matching downloads."
            : "Your download history will appear here."}
        </p>
      </div>
    `;

    return;
  }

  $("historyList").innerHTML = filtered.map(item => {
    const image = item.thumbnail
      ? `<img class="history-thumb"
          src="${escapeHtml(item.thumbnail)}"
          alt=""
          loading="lazy">`
      : `<div class="history-thumb"></div>`;

    const date = item.created_at
      ? new Date(item.created_at).toLocaleString()
      : "";

    return `
      <article class="history-item">

        ${image}

        <div class="history-info">

          <h3 title="${escapeHtml(item.title)}">
            ${escapeHtml(item.title)}
          </h3>

          <div class="history-meta">
            <span>${escapeHtml(item.channel || "Unknown creator")}</span>
            <span>${formatBytes(item.file_size)}</span>
            <span>${escapeHtml(date)}</span>
            <span class="format-pill">
              ${escapeHtml(item.format)}
            </span>
          </div>

        </div>

        <div class="history-actions">

          <button
            class="icon-button"
            type="button"
            title="Download again"
            aria-label="Download again"
            data-action="download"
            data-id="${escapeHtml(item.id)}"
            ${item.available ? "" : "disabled"}
          >↓</button>

          <button
            class="icon-button delete"
            type="button"
            title="Delete"
            aria-label="Delete"
            data-action="delete"
            data-id="${escapeHtml(item.id)}"
          >×</button>

        </div>

      </article>
    `;
  }).join("");
}

// LOAD HISTORY
async function loadHistory() {
  try {
    const data = await requestJson("/history");

    historyItems = data.history || [];

    renderHistory();

    await loadDashboard();

  } catch (error) {
    $("historyList").innerHTML = `
      <div class="empty-state">
        Could not load history:
        ${escapeHtml(error.message)}
      </div>
    `;
  }
}

// HISTORY BUTTON ACTIONS
async function handleHistoryAction(event) {
  const button = event.target.closest(
    "button[data-action]"
  );

  if (!button) return;

  const id = button.dataset.id;
  const action = button.dataset.action;

  button.disabled = true;

  try {
    if (action === "download") {
      await downloadBlob(
        `/history/${encodeURIComponent(id)}/download`,
        "downly-download"
      );

    } else if (action === "delete") {
      await requestJson(
        `/history/${encodeURIComponent(id)}`,
        { method: "DELETE" }
      );

      await loadHistory();
    }

  } catch (error) {
    alert(error.message);
    button.disabled = false;
  }
}

// CLEAR HISTORY
async function clearHistory() {
  if (!historyItems.length) return;

  const confirmed = confirm(
    `Delete all ${historyItems.length} history items and their saved files?`
  );

  if (!confirmed) return;

  $("clearHistory").disabled = true;

  try {
    for (const item of [...historyItems]) {
      await requestJson(
        `/history/${encodeURIComponent(item.id)}`,
        { method: "DELETE" }
      );
    }

    await loadHistory();

  } catch (error) {
    alert(
      `Some items may not have been deleted: ${error.message}`
    );

    await loadHistory();

  } finally {
    $("clearHistory").disabled = false;
  }
}

// EVENT LISTENERS
$("previewBtn").addEventListener(
  "click",
  previewVideo
);

$("downloadBtn").addEventListener(
  "click",
  startDownload
);

$("cancelBtn").addEventListener(
  "click",
  cancelDownload
);

$("format").addEventListener(
  "change",
  updateFormatOptions
);

$("refreshHistory").addEventListener(
  "click",
  loadHistory
);

$("historySearch").addEventListener(
  "input",
  renderHistory
);

$("historyFilter").addEventListener(
  "change",
  renderHistory
);

$("historyList").addEventListener(
  "click",
  handleHistoryAction
);

$("clearHistory").addEventListener(
  "click",
  clearHistory
);

$("urlInput").addEventListener(
  "keydown",
  event => {
    if (event.key === "Enter") {
      previewVideo();
    }
  }
);

// INITIALIZE APP
updateFormatOptions();
loadHistory();
loadDashboard();