(function () {
  "use strict";

  function renderCall(container, call) {
    if (call.show_header) {
      var header = document.createElement("div");
      header.className = "talkgroup-header";
      header.textContent = call.talkgroup_name;
      container.appendChild(header);
    }
    var row = document.createElement("div");
    row.className = "call-row";
    row.dataset.id = call.id;

    var time = document.createElement("span");
    time.className = "call-time";
    time.textContent = call.display_time;

    var text = document.createElement("span");
    text.className = "call-transcript";
    text.textContent = call.transcript;

    row.appendChild(time);
    row.appendChild(text);

    if (window.RS_SHOW_RADIO_ID && call.radio_id) {
      var radio = document.createElement("span");
      radio.className = "call-radio";
      radio.textContent = "[" + call.radio_id + "]";
      row.appendChild(radio);
    }

    container.appendChild(row);
  }

  function initLive() {
    var feed = document.getElementById("feed");
    var lastId = parseInt(feed.dataset.lastId, 10) || 0;

    function isNearBottom() {
      return window.innerHeight + window.scrollY >= document.body.scrollHeight - 80;
    }

    function poll() {
      var stickToBottom = isNearBottom();
      fetch("/api/live?since_id=" + lastId)
        .then(function (r) { return r.json(); })
        .then(function (data) {
          if (data.calls.length) {
            var empty = feed.querySelector(".empty");
            if (empty) empty.remove();
            data.calls.forEach(function (call) { renderCall(feed, call); });
            lastId = data.last_id;
            if (stickToBottom) window.scrollTo(0, document.body.scrollHeight);
          }
        })
        .catch(function () {})
        .finally(function () { setTimeout(poll, 3000); });
    }

    setTimeout(poll, 3000);
  }

  function initHistory() {
    var results = document.getElementById("results");
    var form = document.getElementById("filters");
    var prevBtn = document.getElementById("p-prev");
    var nextBtn = document.getElementById("p-next");
    var status = document.getElementById("p-status");
    var clearBtn = document.getElementById("f-clear");
    var clearHistoryBtn = document.getElementById("clear-all-history");
    var page = 1;
    var pageSize = 50;

    function load() {
      var params = new URLSearchParams({
        date: document.getElementById("f-date").value,
        talkgroup: document.getElementById("f-talkgroup").value,
        keyword: document.getElementById("f-keyword").value,
        page: page
      });
      fetch("/api/history?" + params.toString())
        .then(function (r) { return r.json(); })
        .then(function (data) {
          pageSize = data.page_size;
          results.innerHTML = "";
          if (!data.calls.length) {
            var empty = document.createElement("p");
            empty.className = "empty";
            empty.textContent = "No matching calls.";
            results.appendChild(empty);
          } else {
            data.calls.forEach(function (call) { renderCall(results, call); });
          }
          var totalPages = Math.max(Math.ceil(data.total / pageSize), 1);
          status.textContent = "Page " + page + " of " + totalPages + " (" + data.total + " calls)";
          prevBtn.disabled = page <= 1;
          nextBtn.disabled = page >= totalPages;
        })
        .catch(function () {});
    }

    form.addEventListener("submit", function (e) {
      e.preventDefault();
      page = 1;
      load();
    });
    clearBtn.addEventListener("click", function () {
      form.reset();
      page = 1;
      load();
    });
    prevBtn.addEventListener("click", function () {
      if (page > 1) { page -= 1; load(); }
    });
    nextBtn.addEventListener("click", function () {
      page += 1; load();
    });
    clearHistoryBtn.addEventListener("click", function () {
      if (!confirm("This permanently deletes ALL call history (database + daily text logs). This cannot be undone. Continue?")) return;
      fetch("/api/clear-history", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ confirm: true })
      })
        .then(function (r) { return r.json(); })
        .then(function (data) {
          alert(data.message || data.error || "Done.");
          page = 1;
          load();
        })
        .catch(function () {});
    });

    load();
  }

  function initScan() {
    var breadcrumb = document.getElementById("breadcrumb");
    var folderList = document.getElementById("folder-list");
    var scanBtn = document.getElementById("scan-start");
    var setLiveBtn = document.getElementById("scan-set-live");
    var cancelBtn = document.getElementById("scan-cancel");
    var noStabilityCheckbox = document.getElementById("scan-no-stability");
    var statusEl = document.getElementById("scan-status");
    var outputEl = document.getElementById("scan-output");
    var restartBtn = document.getElementById("restart-live");
    var stopBtn = document.getElementById("stop-live");

    var currentPath = null;
    var isDriveList = false;
    var liveWatcherRunning = false;
    var scanRunning = false;

    function updateButtons() {
      var canAct = currentPath !== null && !isDriveList;
      scanBtn.disabled = !canAct || liveWatcherRunning || scanRunning;
      setLiveBtn.disabled = !canAct || scanRunning;
      cancelBtn.style.display = scanRunning ? "" : "none";
      restartBtn.disabled = scanRunning;
      stopBtn.disabled = scanRunning || !liveWatcherRunning;
    }

    function browse(path) {
      var url = "/api/browse" + (path ? "?path=" + encodeURIComponent(path) : "");
      fetch(url)
        .then(function (r) { return r.json(); })
        .then(function (data) {
          if (data.error) {
            breadcrumb.textContent = data.error;
            return;
          }
          currentPath = data.is_drive_list ? null : data.path;
          isDriveList = data.is_drive_list;
          breadcrumb.textContent = data.is_drive_list ? "This PC" : data.path;
          folderList.innerHTML = "";

          if (data.parent !== null && data.parent !== undefined) {
            var up = document.createElement("div");
            up.className = "folder-row folder-up";
            up.textContent = ".. (up)";
            up.addEventListener("click", function () { browse(data.parent); });
            folderList.appendChild(up);
          }

          data.folders.forEach(function (f) {
            var row = document.createElement("div");
            row.className = "folder-row";
            row.textContent = f.name;
            row.addEventListener("click", function () { browse(f.path); });
            folderList.appendChild(row);
          });

          updateButtons();
        })
        .catch(function () {});
    }

    function pollStatus() {
      fetch("/api/scan/status")
        .then(function (r) { return r.json(); })
        .then(function (data) {
          liveWatcherRunning = data.live_watcher_running;
          scanRunning = data.state === "running";

          if (scanRunning) {
            statusEl.textContent = "Scanning " + (data.path || "") + "...";
          } else if (liveWatcherRunning) {
            statusEl.textContent = "Live watcher is running -- stop it before scanning.";
          } else if (data.state === "done") {
            statusEl.textContent = data.summary ? ("Done: " + data.summary) : "Done.";
          } else {
            statusEl.textContent = "";
          }

          outputEl.textContent = (data.output_tail || []).join("\n");
          updateButtons();
        })
        .catch(function () {})
        .finally(function () { setTimeout(pollStatus, 3000); });
    }

    scanBtn.addEventListener("click", function () {
      if (!currentPath) return;
      fetch("/api/scan", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: currentPath, no_stability_check: noStabilityCheckbox.checked })
      })
        .then(function (r) { return r.json(); })
        .then(function (data) { statusEl.textContent = data.error || data.message || ""; })
        .catch(function () {});
    });

    setLiveBtn.addEventListener("click", function () {
      if (!currentPath) return;
      fetch("/api/set-live-folder", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: currentPath })
      })
        .then(function (r) { return r.json(); })
        .then(function (data) { statusEl.textContent = data.error || data.message || ""; })
        .catch(function () {});
    });

    cancelBtn.addEventListener("click", function () {
      fetch("/api/scan/cancel", { method: "POST" }).catch(function () {});
    });

    restartBtn.addEventListener("click", function () {
      if (!confirm("Restart the live watcher (and its capture tool, e.g. SDRTrunk, if auto-launched)?")) return;
      restartBtn.disabled = true;
      fetch("/api/restart-live", { method: "POST" })
        .then(function (r) { return r.json(); })
        .then(function (data) { statusEl.textContent = data.error || data.message || ""; })
        .catch(function () {});
    });

    stopBtn.addEventListener("click", function () {
      if (!confirm("Stop the live watcher (and its capture tool, e.g. SDRTrunk, if auto-launched)? It will stay stopped until you restart it.")) return;
      stopBtn.disabled = true;
      fetch("/api/stop-live", { method: "POST" })
        .then(function (r) { return r.json(); })
        .then(function (data) { statusEl.textContent = data.error || data.message || ""; })
        .catch(function () {});
    });

    browse(null);
    pollStatus();
  }

  if (window.RS_MODE === "live") initLive();
  if (window.RS_MODE === "history") initHistory();
  if (window.RS_MODE === "scan") initScan();
})();
