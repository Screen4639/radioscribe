(function () {
  "use strict";

  // Auto-attaches the CSRF token (rendered into a <meta> tag by base.html
  // only when auth.enabled) to every mutating fetch() call in this file,
  // present or future, without touching each call site individually. A
  // no-op with auth off, since the meta tag won't exist.
  var csrfMeta = document.querySelector('meta[name="csrf-token"]');
  if (csrfMeta) {
    var csrfToken = csrfMeta.content;
    var nativeFetch = window.fetch;
    window.fetch = function (url, options) {
      options = options || {};
      var method = (options.method || "GET").toUpperCase();
      if (method !== "GET") {
        options.headers = options.headers || {};
        options.headers["X-CSRF-Token"] = csrfToken;
      }
      return nativeFetch.call(window, url, options);
    };
  }

  // Populated once from /api/monitoring-groups (empty in legacy installs --
  // see loadMonitoringGroups). channelLabels is channel_id -> "Group · Channel"
  // for the source badge; monitoringGroupsData is the raw group/channel list,
  // reused by the Live page's channel-status strip so it doesn't need its own fetch.
  var channelLabels = {};
  var monitoringGroupsData = [];

  function announce(message) {
    var el = document.getElementById("app-announcer");
    if (el) el.textContent = message;
  }

  function confirmAction(options) {
    var overlay = document.getElementById("confirm-dialog-overlay");
    var title = document.getElementById("confirm-dialog-title");
    var message = document.getElementById("confirm-dialog-message");
    var cancel = document.getElementById("confirm-dialog-cancel");
    var accept = document.getElementById("confirm-dialog-accept");
    var previousFocus = document.activeElement;
    title.textContent = options.title || "Confirm action";
    message.textContent = options.message;
    accept.textContent = options.acceptLabel || "Continue";
    overlay.hidden = false;
    cancel.focus();
    function close(accepted) {
      overlay.hidden = true;
      cancel.onclick = null;
      accept.onclick = null;
      document.removeEventListener("keydown", onKey);
      if (previousFocus) previousFocus.focus();
      if (accepted) options.onAccept();
    }
    function onKey(e) {
      if (e.key === "Escape") close(false);
      if (e.key === "Tab") {
        if (e.shiftKey && document.activeElement === cancel) { e.preventDefault(); accept.focus(); }
        else if (!e.shiftKey && document.activeElement === accept) { e.preventDefault(); cancel.focus(); }
      }
    }
    cancel.onclick = function () { close(false); };
    accept.onclick = function () { close(true); };
    document.addEventListener("keydown", onKey);
  }

  function loadMonitoringGroups(onReady) {
    fetch("/api/monitoring-groups")
      .then(function (r) { return r.json(); })
      .then(function (data) {
        monitoringGroupsData = data.groups || [];
        monitoringGroupsData.forEach(function (group) {
          (group.channels || []).forEach(function (channel) {
            channelLabels[channel.id] = group.name + " · " + channel.name;
          });
        });
        if (onReady) onReady();
      })
      .catch(function () {});
  }

  // On-demand per-row playback (History and Live) -- deliberately a
  // separate <audio> element from Live's #live-audio-player, which is busy
  // driving the sequential auto-play queue and shouldn't be interrupted by
  // someone clicking an individual older row.
  var rowAudioPlayer = null;
  var rowAudioPlayingBtn = null;

  function setRowPlayButtonState(btn) {
    if (rowAudioPlayingBtn && rowAudioPlayingBtn !== btn) {
      rowAudioPlayingBtn.textContent = "▶";
      rowAudioPlayingBtn.disabled = false;
    }
    rowAudioPlayingBtn = btn;
    if (btn) btn.textContent = "⏸";
  }

  function getRowAudioPlayer() {
    if (!rowAudioPlayer) {
      rowAudioPlayer = document.createElement("audio");
      rowAudioPlayer.style.display = "none";
      document.body.appendChild(rowAudioPlayer);
      rowAudioPlayer.addEventListener("ended", function () { setRowPlayButtonState(null); });
      rowAudioPlayer.addEventListener("error", function () {
        if (rowAudioPlayingBtn) {
          rowAudioPlayingBtn.textContent = "Audio not retained";
          rowAudioPlayingBtn.disabled = true;
        }
        rowAudioPlayingBtn = null;
      });
    }
    return rowAudioPlayer;
  }

  function toggleRowAudio(btn, callId) {
    var player = getRowAudioPlayer();
    if (rowAudioPlayingBtn === btn && !player.paused) {
      player.pause();
      setRowPlayButtonState(null);
      return;
    }
    btn.disabled = false;
    btn.textContent = "▶";
    player.src = "/api/audio/" + callId;
    player.play().catch(function () {});
    setRowPlayButtonState(btn);
  }

  function renderCall(container, call, editable) {
    if (call.show_header) {
      var header = document.createElement("div");
      header.className = "talkgroup-header";
      header.textContent = call.talkgroup_name;
      container.appendChild(header);
    }
    var row = document.createElement("div");
    row.className = "call-row";
    row.dataset.id = call.id;

    if (window.RS_MODE === "history") {
      var select = document.createElement("input");
      select.type = "checkbox";
      select.className = "call-select";
      select.value = call.id;
      select.setAttribute("aria-label", "Select call " + call.id);
      row.appendChild(select);
    }

    var time = document.createElement("span");
    time.className = "call-time";
    time.textContent = call.display_time;

    row.appendChild(time);

    if (call.channel_id && channelLabels[call.channel_id]) {
      var badge = document.createElement("span");
      badge.className = "call-source-badge";
      badge.textContent = channelLabels[call.channel_id];
      row.appendChild(badge);
    }

    var text = document.createElement("span");
    var pendingLabel = {
      queued: "Waiting for transcription...",
      transcribing: "Transcribing...",
      off: "(recorded, not transcribed)",
      failed: "Transcription failed"
    }[call.transcription_state];
    if (!call.transcript && pendingLabel) {
      text.className = "call-transcript call-transcript-pending";
      text.textContent = pendingLabel;
    } else {
      text.className = "call-transcript";
      text.textContent = call.transcript;
    }
    row.appendChild(text);

    if (call.edited) {
      var editedBadge = document.createElement("span");
      editedBadge.className = "call-edited-badge";
      editedBadge.title = "Transcript edited";
      editedBadge.textContent = "edited";
      row.appendChild(editedBadge);
    }

    if (call.assigned_name || (window.RS_SHOW_RADIO_ID && call.radio_id)) {
      var radio = document.createElement("span");
      radio.className = "call-radio";
      radio.textContent = call.assigned_name ? call.assigned_name : "[" + call.radio_id + "]";
      row.appendChild(radio);
    }

    if (window.RS_MAP_ENABLED && call.latitude != null && call.longitude != null) {
      var locationLink = document.createElement("a");
      locationLink.className = "call-location";
      locationLink.href = "https://www.openstreetmap.org/?mlat=" + call.latitude + "&mlon=" + call.longitude;
      locationLink.target = "_blank";
      locationLink.rel = "noopener";
      locationLink.textContent = "location";
      row.appendChild(locationLink);
    }

    if (window.RS_AUDIO_OUTPUT_ENABLED) {
      var playBtn = document.createElement("button");
      playBtn.type = "button";
      playBtn.className = "call-play-btn";
      playBtn.title = "Play recording";
      playBtn.textContent = "▶";
      playBtn.addEventListener("click", function () { toggleRowAudio(playBtn, call.id); });
      row.appendChild(playBtn);
    }

    if (editable) {
      var editBtn = document.createElement("button");
      editBtn.type = "button";
      editBtn.className = "call-edit-btn";
      editBtn.textContent = "Edit";
      row.appendChild(editBtn);
    }

    container.appendChild(row);

    var notesEl = null;
    if (call.notes) {
      notesEl = document.createElement("div");
      notesEl.className = "call-notes";
      notesEl.textContent = call.notes;
      container.appendChild(notesEl);
    }

    if (editable) {
      row.querySelector(".call-edit-btn").addEventListener("click", function () {
        openCallEditor(container, row, notesEl, call);
      });
    }
  }

  function openCallEditor(container, row, notesEl, call) {
    var form = document.createElement("div");
    form.className = "call-edit-form";
    form.innerHTML =
      '<textarea class="call-edit-transcript" rows="2"></textarea>' +
      '<textarea class="call-edit-notes" rows="2" placeholder="Notes (optional)"></textarea>' +
      '<div class="call-edit-actions">' +
      '<button type="button" class="call-edit-save">Save</button>' +
      '<button type="button" class="call-edit-cancel secondary">Cancel</button>' +
      '</div>';
    form.querySelector(".call-edit-transcript").value = call.transcript;
    form.querySelector(".call-edit-notes").value = call.notes || "";

    row.style.display = "none";
    if (notesEl) notesEl.style.display = "none";
    container.insertBefore(form, row);

    form.querySelector(".call-edit-cancel").addEventListener("click", function () {
      form.remove();
      row.style.display = "";
      if (notesEl) notesEl.style.display = "";
    });

    form.querySelector(".call-edit-save").addEventListener("click", function () {
      var newTranscript = form.querySelector(".call-edit-transcript").value;
      var newNotes = form.querySelector(".call-edit-notes").value;
      fetch("/api/calls/" + call.id + "/edit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ transcript: newTranscript, notes: newNotes })
      })
        .then(function (r) { return r.json(); })
        .then(function (data) {
          if (data.error) {
            alert(data.error);
            return;
          }
          call.transcript = newTranscript;
          call.notes = newNotes;
          call.edited = data.edited;

          row.querySelector(".call-transcript").textContent = newTranscript;
          var existingBadge = row.querySelector(".call-edited-badge");
          if (call.edited && !existingBadge) {
            var badge = document.createElement("span");
            badge.className = "call-edited-badge";
            badge.title = "Transcript edited";
            badge.textContent = "edited";
            row.querySelector(".call-transcript").insertAdjacentElement("afterend", badge);
          }

          if (notesEl) notesEl.remove();
          notesEl = null;
          if (newNotes) {
            notesEl = document.createElement("div");
            notesEl.className = "call-notes";
            notesEl.textContent = newNotes;
            container.insertBefore(notesEl, form);
          }

          form.remove();
          row.style.display = "";
        })
        .catch(function () { alert("Save failed."); });
    });
  }

  var SORT_ORDER_KEY = "radioscribe.sortOrder";

  // Ports logstore.compute_display's gap logic to the client so headers and
  // collapsed times are correct no matter which direction the feed is
  // displayed in -- "adjacent" means adjacent in display order, not
  // necessarily forward-chronological order, so gap uses an absolute
  // difference rather than assuming epoch is increasing.
  function computeDisplayClientSide(rows, activeWindowSeconds, headerSilenceMinutes) {
    var out = [];
    var lastEpoch = null;
    var lastTg = null;
    rows.forEach(function (row) {
      var gap = lastEpoch !== null ? Math.abs(row.epoch - lastEpoch) : null;
      var copy = {};
      for (var k in row) copy[k] = row[k];
      copy.display_time = (gap !== null && gap <= activeWindowSeconds)
        ? row.call_time
        : (row.call_date + " " + row.call_time);
      copy.show_header = (gap === null) || (gap > headerSilenceMinutes * 60) || (row.talkgroup_id !== lastTg);
      out.push(copy);
      lastEpoch = row.epoch;
      lastTg = row.talkgroup_id;
    });
    return out;
  }

  var AUDIO_ENABLED_KEY = "radioscribe.audioOutput";
  var AUDIO_CHANNEL_FILTER_KEY = "radioscribe.audioChannelFilter";
  var MAX_AUDIO_QUEUE = 20;

  var TRANSCRIPTION_STATE_LABELS = {
    off: "Transcription off",
    queued: "Waiting for transcription",
    transcribing: "Transcribing...",
    complete: "Transcribed",
    failed: "Transcription failed",
    idle: "Idle"
  };

  // Per-channel indicator strip on the Live page: recording is read straight
  // from monitoring_groups config (Record on/off is a fixed setting, not
  // something that meaningfully pulses -- see the Monitoring Groups plan's
  // note on recording_state fidelity); transcription_state is the one
  // genuinely live dimension, polled from channel_status.
  function initChannelStatusStrip() {
    var container = document.getElementById("channel-status-strip");
    if (!container) return;

    var statusById = {};

    function render() {
      container.innerHTML = "";
      monitoringGroupsData.forEach(function (group) {
        (group.channels || []).forEach(function (channel) {
          var status = statusById[channel.id];
          var tState = status ? status.transcription_state : (channel.transcribe_enabled ? "queued" : "off");
          var tLabel = TRANSCRIPTION_STATE_LABELS[tState] || tState;

          var row = document.createElement("div");
          row.className = "channel-status-row";

          var name = document.createElement("span");
          name.className = "channel-status-name";
          name.textContent = group.name + " · " + channel.name;
          row.appendChild(name);

          var recording = document.createElement("span");
          recording.className = "channel-status-item";
          recording.innerHTML = '<span class="status-dot ' + (channel.recording_enabled ? "dot-on" : "dot-off") + '"></span>' +
            (channel.recording_enabled ? "Recording" : "Not retained");
          row.appendChild(recording);

          var transcription = document.createElement("span");
          transcription.className = "channel-status-item";
          transcription.innerHTML = '<span class="status-dot dot-' + tState + '"></span>' + tLabel;
          row.appendChild(transcription);

          if (channel.priority === "primary" || channel.priority === "secondary") {
            var badge = document.createElement("span");
            badge.className = "priority-badge priority-" + channel.priority;
            badge.textContent = channel.priority.toUpperCase();
            row.appendChild(badge);
          }

          container.appendChild(row);
        });
      });
    }

    function pollStatus() {
      fetch("/api/channel-status")
        .then(function (r) { return r.json(); })
        .then(function (data) {
          statusById = {};
          (data.channels || []).forEach(function (c) { statusById[c.channel_id] = c; });
          render();
        })
        .catch(function () {})
        .finally(function () { setTimeout(pollStatus, 3000); });
    }

    render();
    pollStatus();
  }

  function initLive() {
    var feed = document.getElementById("feed");
    var toggleBtn = document.getElementById("sort-toggle");
    var clearViewBtn = document.getElementById("clear-live-view");
    var pauseBtn = document.getElementById("pause-live");
    var newCallCount = document.getElementById("new-call-count");
    var connectionLabel = document.getElementById("live-connection-label");
    var healthBanner = document.getElementById("live-health-banner");
    var lastId = parseInt(feed.dataset.lastId, 10) || 0;
    var activeWindowSeconds = window.RS_ACTIVE_WINDOW_SECONDS || 60;
    var headerSilenceMinutes = window.RS_HEADER_SILENCE_MINUTES || 10;

    var audioToggleBtn = document.getElementById("audio-toggle");
    var audioPlayer = document.getElementById("live-audio-player");
    var audioEnabled = audioToggleBtn && localStorage.getItem(AUDIO_ENABLED_KEY) === "on";
    var audioQueue = [];
    var paused = false;
    var pausedCalls = [];

    function setConnection(ok) {
      healthBanner.classList.toggle("connection-error", !ok);
      connectionLabel.textContent = ok ? "Live connection active" : "Live connection interrupted — retrying";
    }

    function updatePausedState() {
      pauseBtn.textContent = paused ? "Catch up" : "Pause";
      pauseBtn.setAttribute("aria-pressed", paused ? "true" : "false");
      newCallCount.hidden = !pausedCalls.length;
      newCallCount.textContent = pausedCalls.length + (pausedCalls.length === 1 ? " new call" : " new calls");
    }

    pauseBtn.addEventListener("click", function () {
      paused = !paused;
      if (!paused && pausedCalls.length) {
        allCalls = allCalls.concat(pausedCalls);
        pausedCalls = [];
        renderAll();
        announce("Caught up to the live feed.");
      }
      updatePausedState();
    });

    // Group/channel filter on the auto-play queue -- independent of Whisper
    // (it only filters which already-transcribed call ids get enqueued for
    // playback; the transcription backlog for other channels keeps moving
    // regardless of what's selected here).
    var audioChannelFilterSelect = document.getElementById("audio-channel-filter");
    var audioChannelFilter = (audioChannelFilterSelect && localStorage.getItem(AUDIO_CHANNEL_FILTER_KEY)) || "";
    if (audioChannelFilterSelect) {
      audioChannelFilterSelect.addEventListener("change", function () {
        audioChannelFilter = audioChannelFilterSelect.value;
        localStorage.setItem(AUDIO_CHANNEL_FILTER_KEY, audioChannelFilter);
      });
    }

    function populateAudioChannelFilter() {
      if (!audioChannelFilterSelect) return;
      monitoringGroupsData.forEach(function (group) {
        (group.channels || []).forEach(function (channel) {
          var opt = document.createElement("option");
          opt.value = channel.id;
          opt.textContent = "Audio: " + group.name + " · " + channel.name;
          if (channel.id === audioChannelFilter) opt.selected = true;
          audioChannelFilterSelect.appendChild(opt);
        });
      });
    }

    function updateAudioToggleLabel() {
      audioToggleBtn.textContent = audioEnabled ? "Audio: On" : "Audio: Off";
    }

    function playNextAudio() {
      if (!audioQueue.length) return;
      var callId = audioQueue.shift();
      audioPlayer.src = "/api/audio/" + callId;
      audioPlayer.play().catch(function () {});
    }

    function enqueueAudio(callId) {
      audioQueue.push(callId);
      if (audioQueue.length > MAX_AUDIO_QUEUE) audioQueue.splice(0, audioQueue.length - MAX_AUDIO_QUEUE);
      if (audioPlayer.paused) playNextAudio();
    }

    if (audioToggleBtn) {
      updateAudioToggleLabel();
      audioPlayer.addEventListener("ended", playNextAudio);
      audioToggleBtn.addEventListener("click", function () {
        audioEnabled = !audioEnabled;
        localStorage.setItem(AUDIO_ENABLED_KEY, audioEnabled ? "on" : "off");
        updateAudioToggleLabel();
        if (audioEnabled && lastId) {
          // A click is a user gesture -- priming playback here on the most
          // recent call both confirms audio works and satisfies browsers'
          // autoplay-permission requirement for the later programmatic
          // plays triggered from poll().
          audioQueue = [];
          enqueueAudio(lastId);
        } else {
          audioQueue = [];
        }
      });
    }

    var allCalls = [];
    try {
      allCalls = JSON.parse(document.getElementById("live-initial-data").textContent) || [];
    } catch (e) {}

    var sortOrder = localStorage.getItem(SORT_ORDER_KEY) === "newest-top" ? "newest-top" : "newest-bottom";

    function updateToggleLabel() {
      toggleBtn.textContent = sortOrder === "newest-top" ? "Sort: Newest first" : "Sort: Newest last";
    }

    function isNearBottom() {
      return window.innerHeight + window.scrollY >= document.body.scrollHeight - 80;
    }

    function isNearTop() {
      return window.scrollY <= 80;
    }

    function renderAll() {
      var ordered = allCalls.slice().sort(function (a, b) { return a.id - b.id; });
      if (sortOrder === "newest-top") ordered.reverse();

      var display = computeDisplayClientSide(ordered, activeWindowSeconds, headerSilenceMinutes);
      feed.innerHTML = "";
      if (!display.length) {
        var empty = document.createElement("p");
        empty.className = "empty";
        empty.textContent = "No calls logged yet.";
        feed.appendChild(empty);
        return;
      }
      display.forEach(function (call) { renderCall(feed, call); });
    }

    toggleBtn.addEventListener("click", function () {
      sortOrder = sortOrder === "newest-top" ? "newest-bottom" : "newest-top";
      localStorage.setItem(SORT_ORDER_KEY, sortOrder);
      updateToggleLabel();
      renderAll();
      window.scrollTo(0, sortOrder === "newest-top" ? 0 : document.body.scrollHeight);
    });

    clearViewBtn.addEventListener("click", function () {
      // Display-only -- doesn't touch the database. lastId is already the
      // newest call we've seen, so future polls naturally only bring in
      // calls logged after this point.
      allCalls = [];
      renderAll();
    });

    function poll() {
      var stickToBottom = sortOrder === "newest-bottom" && isNearBottom();
      var stickToTop = sortOrder === "newest-top" && isNearTop();
      fetch("/api/live?since_id=" + lastId)
        .then(function (r) { if (!r.ok) throw new Error("live unavailable"); return r.json(); })
        .then(function (data) {
          setConnection(true);
          if (data.calls.length) {
            lastId = data.last_id;
            if (paused) {
              pausedCalls = pausedCalls.concat(data.calls);
              updatePausedState();
            } else {
              allCalls = allCalls.concat(data.calls);
              renderAll();
              announce(data.calls.length + (data.calls.length === 1 ? " new call." : " new calls."));
            }
            if (stickToBottom) window.scrollTo(0, document.body.scrollHeight);
            if (stickToTop) window.scrollTo(0, 0);
            if (audioEnabled) {
              data.calls.forEach(function (call) {
                if (!audioChannelFilter || call.channel_id === audioChannelFilter) enqueueAudio(call.id);
              });
            }
          }
        })
        .catch(function () { setConnection(false); })
        .finally(function () { setTimeout(poll, 3000); });
    }

    updateToggleLabel();
    updatePausedState();
    renderAll();
    loadMonitoringGroups(function () {
      renderAll();  // re-render once so already-visible rows pick up their source badge
      initChannelStatusStrip();
      populateAudioChannelFilter();
    });
    setTimeout(poll, 3000);
    document.addEventListener("keydown", function (e) {
      if (e.target.matches("input, textarea, select")) return;
      if (e.key === " " || e.key.toLowerCase() === "p") { e.preventDefault(); pauseBtn.click(); }
      if (e.key.toLowerCase() === "s") toggleBtn.click();
      if (e.key.toLowerCase() === "l") window.scrollTo(0, sortOrder === "newest-top" ? 0 : document.body.scrollHeight);
    });
  }

  function initHistory() {
    var results = document.getElementById("results");
    var form = document.getElementById("filters");
    var prevBtn = document.getElementById("p-prev");
    var nextBtn = document.getElementById("p-next");
    var status = document.getElementById("p-status");
    var clearBtn = document.getElementById("f-clear");
    var clearHistoryBtn = document.getElementById("clear-all-history");
    var exportBtn = document.getElementById("f-export");
    var exportFormat = document.getElementById("f-export-format");
    var resultCount = document.getElementById("result-count");
    var selectPage = document.getElementById("select-page");
    var selectionCount = document.getElementById("selection-count");
    var savedSelect = document.getElementById("saved-searches");
    var savedKey = "radioscribe.savedSearches." + window.RS_CURRENT_USERNAME;
    var page = 1;
    var pageSize = 50;

    function filterParams() {
      return {
        date_from: document.getElementById("f-date-from").value,
        date_to: document.getElementById("f-date-to").value,
        time_from: document.getElementById("f-time-from").value,
        time_to: document.getElementById("f-time-to").value,
        talkgroup: document.getElementById("f-talkgroup").value,
        keyword: document.getElementById("f-keyword").value,
        person: document.getElementById("f-person").value,
        channel: document.getElementById("f-channel").value,
        state: document.getElementById("f-state").value,
        sort: document.getElementById("f-sort").value
      };
    }

    function applyFilters(values) {
      Object.keys(values).forEach(function (name) {
        var el = form.elements[name];
        if (el) el.value = values[name] || "";
      });
    }

    function syncUrl() {
      var params = new URLSearchParams(filterParams());
      Object.keys(filterParams()).forEach(function (key) { if (!filterParams()[key]) params.delete(key); });
      if (page > 1) params.set("page", page);
      history.replaceState(null, "", location.pathname + (params.toString() ? "?" + params : ""));
    }

    function selectedIds() {
      return Array.from(results.querySelectorAll(".call-select:checked")).map(function (el) { return el.value; });
    }

    function updateSelection() {
      var count = selectedIds().length;
      selectionCount.textContent = count + " selected";
      var boxes = results.querySelectorAll(".call-select");
      selectPage.checked = boxes.length > 0 && count === boxes.length;
      selectPage.indeterminate = count > 0 && count < boxes.length;
    }

    function getSaved() {
      try { return JSON.parse(localStorage.getItem(savedKey)) || {}; } catch (e) { return {}; }
    }

    function renderSaved() {
      var selected = savedSelect.value;
      savedSelect.innerHTML = '<option value="">Choose…</option>';
      Object.keys(getSaved()).sort().forEach(function (name) {
        var option = document.createElement("option");
        option.value = name;
        option.textContent = name;
        savedSelect.appendChild(option);
      });
      savedSelect.value = selected;
    }

    function populateChannels() {
      var channel = document.getElementById("f-channel");
      monitoringGroupsData.forEach(function (group) {
        (group.channels || []).forEach(function (item) {
          var option = document.createElement("option");
          option.value = item.id;
          option.textContent = group.name + " · " + item.name;
          channel.appendChild(option);
        });
      });
      applyFilters(Object.fromEntries(new URLSearchParams(location.search)));
    }

    function load() {
      var params = new URLSearchParams(filterParams());
      params.set("page", page);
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
            data.calls.forEach(function (call) { renderCall(results, call, window.RS_EDITING_ENABLED); });
          }
          var totalPages = Math.max(Math.ceil(data.total / pageSize), 1);
          status.textContent = "Page " + page + " of " + totalPages + " (" + data.total + " calls)";
          prevBtn.disabled = page <= 1;
          nextBtn.disabled = page >= totalPages;
          resultCount.textContent = data.total + (data.total === 1 ? " call" : " calls");
          updateSelection();
          syncUrl();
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
      confirmAction({
        title: "Permanently clear call history?",
        message: "This deletes every call from the database and all daily text logs. It cannot be recovered from this screen.",
        acceptLabel: "Delete all history",
        onAccept: function () {
          fetch("/api/clear-history", {
            method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ confirm: true })
          }).then(function (r) { return r.json(); }).then(function (data) {
            announce(data.message || data.error || "History cleared."); page = 1; load();
          }).catch(function () { announce("History could not be cleared."); });
        }
      });
    });
    exportBtn.addEventListener("click", function () {
      var params = new URLSearchParams(filterParams());
      var ids = selectedIds();
      if (ids.length) params.set("ids", ids.join(","));
      window.location.href = "/api/history/export." + exportFormat.value + "?" + params.toString();
    });

    results.addEventListener("change", function (e) { if (e.target.classList.contains("call-select")) updateSelection(); });
    selectPage.addEventListener("change", function () {
      results.querySelectorAll(".call-select").forEach(function (box) { box.checked = selectPage.checked; });
      updateSelection();
    });
    document.getElementById("save-search").addEventListener("click", function () {
      var name = prompt("Name this search:");
      if (!name || !name.trim()) return;
      var saved = getSaved();
      saved[name.trim()] = filterParams();
      localStorage.setItem(savedKey, JSON.stringify(saved));
      renderSaved(); savedSelect.value = name.trim(); announce("Search saved.");
    });
    document.getElementById("delete-search").addEventListener("click", function () {
      if (!savedSelect.value) return;
      var saved = getSaved(); delete saved[savedSelect.value];
      localStorage.setItem(savedKey, JSON.stringify(saved)); renderSaved(); announce("Saved search deleted.");
    });
    savedSelect.addEventListener("change", function () {
      var saved = getSaved();
      if (savedSelect.value && saved[savedSelect.value]) { applyFilters(saved[savedSelect.value]); page = 1; load(); }
    });

    var urlValues = Object.fromEntries(new URLSearchParams(location.search));
    applyFilters(urlValues);
    page = Math.max(parseInt(new URLSearchParams(location.search).get("page"), 10) || 1, 1);
    renderSaved();
    loadMonitoringGroups(function () { populateChannels(); load(); });
  }

  function initPreferences() {
    var initialData = {};
    try {
      initialData = JSON.parse(document.getElementById("prefs-initial-data").textContent);
    } catch (e) {}

    // ---- Whisper model select (Custom / local path reveal) ----
    var modelSelect = document.getElementById("p-model");
    var modelCustomInput = document.getElementById("p-model-custom");
    modelSelect.addEventListener("change", function () {
      modelCustomInput.style.display = modelSelect.value === "__custom__" ? "block" : "none";
    });

    // ---- Folder browser (scan historical audio + fill path fields) ----
    var breadcrumb = document.getElementById("breadcrumb");
    var folderList = document.getElementById("folder-list");
    var useAsRecordingsBtn = document.getElementById("use-as-recordings");
    var useAsLogsBtn = document.getElementById("use-as-logs");
    var scanBtn = document.getElementById("scan-start");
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
      useAsRecordingsBtn.disabled = !canAct;
      useAsLogsBtn.disabled = !canAct;
      scanBtn.disabled = !canAct || liveWatcherRunning || scanRunning;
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

    useAsRecordingsBtn.addEventListener("click", function () {
      if (currentPath) document.getElementById("p-recordings-dir").value = currentPath;
    });
    useAsLogsBtn.addEventListener("click", function () {
      if (currentPath) document.getElementById("p-logs-dir").value = currentPath;
    });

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

    // ---- Talkgroups (dynamic id -> name rows) ----
    var talkgroupList = document.getElementById("talkgroup-list");
    var talkgroupAddBtn = document.getElementById("talkgroup-add");
    var teamTalkgroupIds = (initialData.team_talkgroups || []).map(function (id) { return String(id); });

    function addTalkgroupRow(id, name, isOurs) {
      var row = document.createElement("div");
      row.className = "dynamic-row";
      row.innerHTML =
        '<input type="text" class="tg-id" placeholder="Talkgroup ID" style="width:120px">' +
        '<input type="text" class="tg-name" placeholder="Friendly name" style="flex:1 1 200px">' +
        '<label style="display:flex;align-items:center;gap:0.3rem;font-size:0.85rem;">' +
        '<input type="checkbox" class="tg-ours"> Ours</label>' +
        '<button type="button" class="row-remove">Remove</button>';
      row.querySelector(".tg-id").value = id || "";
      row.querySelector(".tg-name").value = name || "";
      row.querySelector(".tg-ours").checked = !!isOurs;
      row.querySelector(".row-remove").addEventListener("click", function () { row.remove(); });
      talkgroupList.appendChild(row);
    }

    Object.keys(initialData.talkgroups || {}).forEach(function (id) {
      addTalkgroupRow(id, initialData.talkgroups[id], teamTalkgroupIds.indexOf(String(id)) !== -1);
    });
    talkgroupAddBtn.addEventListener("click", function () { addTalkgroupRow("", "", false); });

    function collectTalkgroups() {
      var out = {};
      talkgroupList.querySelectorAll(".dynamic-row").forEach(function (row) {
        var id = row.querySelector(".tg-id").value.trim();
        var name = row.querySelector(".tg-name").value.trim();
        if (id && name) out[id] = name;
      });
      return out;
    }

    function collectTeamTalkgroups() {
      var out = [];
      talkgroupList.querySelectorAll(".dynamic-row").forEach(function (row) {
        var id = row.querySelector(".tg-id").value.trim();
        if (id && row.querySelector(".tg-ours").checked) out.push(id);
      });
      return out;
    }

    function setTalkgroupName(id, name) {
      var rows = talkgroupList.querySelectorAll(".dynamic-row");
      for (var i = 0; i < rows.length; i++) {
        if (rows[i].querySelector(".tg-id").value.trim() === id) {
          rows[i].querySelector(".tg-name").value = name;
          return;
        }
      }
      addTalkgroupRow(id, name);
    }

    // ---- Monitoring Groups (nested dynamic lists: groups -> channels) ----
    var groupList = document.getElementById("monitoring-group-list");
    var groupAddBtn = document.getElementById("monitoring-group-add");
    var usedSlugs = {};

    function slugify(text, fallback) {
      var slug = (text || "").toLowerCase().trim().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");
      return slug || fallback;
    }

    function uniqueSlug(text, fallback) {
      var base = slugify(text, fallback);
      var slug = base;
      var n = 2;
      while (usedSlugs[slug]) { slug = base + "_" + n; n += 1; }
      usedSlugs[slug] = true;
      return slug;
    }

    function enforceSinglePrimary(chosenSelect) {
      if (chosenSelect.value !== "primary") return;
      groupList.querySelectorAll(".channel-priority").forEach(function (sel) {
        if (sel !== chosenSelect && sel.value === "primary") sel.value = "secondary";
      });
    }

    function addChannelRow(channelListEl, channel) {
      channel = channel || { id: "", name: "", talkgroup_id: "", system_name: "", recording_enabled: true, transcribe_enabled: true, priority: "secondary" };
      var row = document.createElement("div");
      row.className = "dynamic-row channel-row";
      row.dataset.channelId = channel.id || "";
      row.innerHTML =
        '<input type="text" class="channel-name" placeholder="Channel name (e.g. Dispatch)" style="width:160px">' +
        '<input type="text" class="channel-talkgroup" placeholder="Talkgroup ID" style="width:110px">' +
        '<input type="text" class="channel-system" placeholder="System name (optional)" style="width:150px">' +
        '<label style="display:flex;align-items:center;gap:0.3rem;font-size:0.85rem;">' +
        '<input type="checkbox" class="channel-recording"> Record</label>' +
        '<label style="display:flex;align-items:center;gap:0.3rem;font-size:0.85rem;">' +
        '<input type="checkbox" class="channel-transcribe"> Transcribe</label>' +
        '<select class="channel-priority">' +
        '<option value="none">No priority</option><option value="secondary">Secondary</option><option value="primary">Primary</option>' +
        '</select>' +
        '<button type="button" class="row-remove">Remove</button>';
      row.querySelector(".channel-name").value = channel.name || "";
      row.querySelector(".channel-talkgroup").value = channel.talkgroup_id != null ? channel.talkgroup_id : "";
      row.querySelector(".channel-system").value = channel.system_name || "";
      row.querySelector(".channel-recording").checked = channel.recording_enabled !== false;
      var transcribeCb = row.querySelector(".channel-transcribe");
      var prioritySelect = row.querySelector(".channel-priority");
      transcribeCb.checked = channel.transcribe_enabled !== false;
      prioritySelect.value = channel.priority || "secondary";
      prioritySelect.disabled = !transcribeCb.checked;

      transcribeCb.addEventListener("change", function () {
        prioritySelect.disabled = !transcribeCb.checked;
        prioritySelect.value = transcribeCb.checked ? "secondary" : "none";
      });
      prioritySelect.addEventListener("change", function () { enforceSinglePrimary(prioritySelect); });
      row.querySelector(".row-remove").addEventListener("click", function () { row.remove(); });
      channelListEl.appendChild(row);
    }

    function addGroupRow(group) {
      group = group || { id: "", name: "", channels: [] };
      var card = document.createElement("div");
      card.className = "dynamic-row monitoring-group-card";
      card.dataset.groupId = group.id || "";
      card.innerHTML =
        '<div class="monitoring-group-header">' +
        '<input type="text" class="group-name" placeholder="Group name (e.g. Fire)">' +
        '<label style="display:flex;align-items:center;gap:0.3rem;font-size:0.85rem;">' +
        '<input type="checkbox" class="group-enabled"> Enabled</label>' +
        '<button type="button" class="row-remove">Remove group</button>' +
        '</div>' +
        '<div class="dynamic-list channel-list"></div>' +
        '<button type="button" class="secondary channel-add">Add channel</button>';
      card.querySelector(".group-name").value = group.name || "";
      card.querySelector(".group-enabled").checked = group.enabled !== false;
      var channelListEl = card.querySelector(".channel-list");
      (group.channels || []).forEach(function (channel) { addChannelRow(channelListEl, channel); });
      card.querySelector(".channel-add").addEventListener("click", function () { addChannelRow(channelListEl); });
      card.querySelector(".row-remove").addEventListener("click", function () { card.remove(); });
      groupList.appendChild(card);
    }

    (initialData.monitoring_groups || []).forEach(addGroupRow);
    groupAddBtn.addEventListener("click", function () { addGroupRow(); });

    function collectMonitoringGroups() {
      usedSlugs = {};
      var groups = [];
      groupList.querySelectorAll(".monitoring-group-card").forEach(function (card) {
        var name = card.querySelector(".group-name").value.trim();
        var channelListEl = card.querySelector(".channel-list");
        var channels = [];
        channelListEl.querySelectorAll(".channel-row").forEach(function (row) {
          var talkgroupRaw = row.querySelector(".channel-talkgroup").value.trim();
          if (!talkgroupRaw) return;  // a channel needs at least a talkgroup id to mean anything
          var channelName = row.querySelector(".channel-name").value.trim();
          channels.push({
            id: uniqueSlug(row.dataset.channelId || channelName || talkgroupRaw, "channel_" + talkgroupRaw),
            name: channelName || talkgroupRaw,
            talkgroup_id: talkgroupRaw,
            system_name: row.querySelector(".channel-system").value.trim(),
            recording_enabled: row.querySelector(".channel-recording").checked,
            transcribe_enabled: row.querySelector(".channel-transcribe").checked,
            priority: row.querySelector(".channel-priority").value
          });
        });
        if (!name && !channels.length) return;  // skip a fully-empty group card
        var enabledEl = card.querySelector(".group-enabled");
        groups.push({
          id: uniqueSlug(card.dataset.groupId || name, "group_" + groups.length),
          name: name || "Group",
          enabled: enabledEl ? enabledEl.checked : true,
          channels: channels
        });
      });
      return groups;
    }

    // ---- Import talkgroup names from SDRTrunk playlist ----
    var sdrtrunkPathInput = document.getElementById("p-sdrtrunk-playlist");
    var sdrtrunkFindBtn = document.getElementById("sdrtrunk-import-find");
    var sdrtrunkStatusEl = document.getElementById("sdrtrunk-import-status");
    var sdrtrunkResultsEl = document.getElementById("sdrtrunk-import-results");
    var sdrtrunkActionsEl = document.getElementById("sdrtrunk-import-actions");
    var sdrtrunkApplyBtn = document.getElementById("sdrtrunk-import-apply");

    sdrtrunkFindBtn.addEventListener("click", function () {
      sdrtrunkResultsEl.innerHTML = "";
      sdrtrunkActionsEl.style.display = "none";
      var path = sdrtrunkPathInput.value.trim();
      if (!path) {
        sdrtrunkStatusEl.textContent = "Enter a path to SDRTrunk's playlist XML file first.";
        return;
      }
      sdrtrunkStatusEl.textContent = "Reading playlist...";
      fetch("/api/sdrtrunk-aliases/preview?path=" + encodeURIComponent(path))
        .then(function (r) { return r.json(); })
        .then(function (data) {
          if (data.error) {
            sdrtrunkStatusEl.textContent = data.error;
            return;
          }
          if (!data.matches.length) {
            sdrtrunkStatusEl.textContent = "Parsed " + data.total_aliases_parsed + " alias(es) -- no new or changed names found for talkgroups already listed above or heard in your call history.";
            return;
          }
          sdrtrunkStatusEl.textContent = "Parsed " + data.total_aliases_parsed + " alias(es) -- " + data.matches.length + " suggestion(s):";
          data.matches.forEach(function (match) {
            var row = document.createElement("div");
            row.className = "dynamic-row";
            var label = match.current_name
              ? match.talkgroup_id + ": \"" + match.current_name + "\" → \"" + match.proposed_name + "\""
              : match.talkgroup_id + ": (unnamed) → \"" + match.proposed_name + "\"";
            row.innerHTML =
              '<label style="display:flex;align-items:center;gap:0.5rem;flex:1 1 auto;">' +
              '<input type="checkbox" class="import-select" checked>' +
              '<span></span></label>';
            row.querySelector("span").textContent = label;
            row.dataset.talkgroupId = match.talkgroup_id;
            row.dataset.proposedName = match.proposed_name;
            sdrtrunkResultsEl.appendChild(row);
          });
          sdrtrunkActionsEl.style.display = "";
        })
        .catch(function () { sdrtrunkStatusEl.textContent = "Request failed."; });
    });

    sdrtrunkApplyBtn.addEventListener("click", function () {
      var applied = 0;
      sdrtrunkResultsEl.querySelectorAll(".dynamic-row").forEach(function (row) {
        if (row.querySelector(".import-select").checked) {
          setTalkgroupName(row.dataset.talkgroupId, row.dataset.proposedName);
          applied += 1;
        }
      });
      sdrtrunkResultsEl.innerHTML = "";
      sdrtrunkActionsEl.style.display = "none";
      sdrtrunkStatusEl.textContent = "Applied " + applied + " name(s) to the list above -- click Save Preferences to persist.";
    });

    // ---- Notification rules (dynamic list) ----
    var ruleList = document.getElementById("rule-list");
    var ruleAddBtn = document.getElementById("rule-add");

    function addRuleRow(rule) {
      rule = rule || { name: "", enabled: true, match: "all", keywords: [], talkgroups: [] };
      var row = document.createElement("div");
      row.className = "dynamic-row";
      row.innerHTML =
        '<input type="text" class="rule-name" placeholder="Rule name" style="width:160px">' +
        '<label style="display:flex;align-items:center;gap:0.3rem;font-size:0.85rem;">' +
        '<input type="checkbox" class="rule-enabled"> Enabled</label>' +
        '<select class="rule-match">' +
        '<option value="all">all</option><option value="talkgroup">talkgroup</option><option value="keyword">keyword</option>' +
        '</select>' +
        '<input type="text" class="rule-extra" placeholder="comma-separated keywords or talkgroup ids" style="flex:1 1 220px">' +
        '<button type="button" class="row-remove">Remove</button>';
      row.querySelector(".rule-name").value = rule.name || "";
      row.querySelector(".rule-enabled").checked = !!rule.enabled;
      row.querySelector(".rule-match").value = rule.match || "all";
      var extra = rule.match === "keyword" ? (rule.keywords || []) : (rule.talkgroups || []);
      row.querySelector(".rule-extra").value = extra.join(", ");
      row.querySelector(".row-remove").addEventListener("click", function () { row.remove(); });
      ruleList.appendChild(row);
    }

    (initialData.notification_rules || []).forEach(addRuleRow);
    ruleAddBtn.addEventListener("click", function () { addRuleRow(); });

    function collectRules() {
      var out = [];
      ruleList.querySelectorAll(".dynamic-row").forEach(function (row) {
        var name = row.querySelector(".rule-name").value.trim();
        var match = row.querySelector(".rule-match").value;
        var enabled = row.querySelector(".rule-enabled").checked;
        var extraRaw = row.querySelector(".rule-extra").value;
        var extraList = extraRaw.split(",").map(function (s) { return s.trim(); }).filter(Boolean);
        var rule = { name: name, enabled: enabled, match: match };
        if (match === "keyword") rule.keywords = extraList;
        if (match === "talkgroup") rule.talkgroups = extraList.map(function (s) { return parseInt(s, 10); }).filter(function (n) { return !isNaN(n); });
        out.push(rule);
      });
      return out;
    }

    // ---- Auto-start on boot ----
    var autostartCheckbox = document.getElementById("p-autostart");
    var autostartStatusEl = document.getElementById("autostart-status");

    autostartStatusEl.textContent = "Checking...";
    fetch("/api/autostart/status")
      .then(function (r) { return r.json(); })
      .then(function (data) {
        autostartCheckbox.checked = !!data.registered;
        autostartStatusEl.textContent = "";
      })
      .catch(function () {
        autostartStatusEl.textContent = "Couldn't check status.";
      })
      .finally(function () {
        autostartCheckbox.disabled = false;
      });

    autostartCheckbox.addEventListener("change", function () {
      var enabled = autostartCheckbox.checked;
      autostartStatusEl.textContent = "Working...";
      fetch("/api/autostart", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled: enabled })
      })
        .then(function (r) { return r.json(); })
        .then(function (data) {
          if (data.error) {
            autostartCheckbox.checked = !enabled;
            autostartStatusEl.textContent = data.error;
          } else {
            autostartStatusEl.textContent = data.message || "";
          }
        })
        .catch(function () {
          autostartCheckbox.checked = !enabled;
          autostartStatusEl.textContent = "Request failed.";
        });
    });

    // ---- Accounts ----
    var accountList = document.getElementById("account-list");
    var pendingAccountList = document.getElementById("pending-account-list");
    var accountCreateBtn = document.getElementById("account-create");
    var accountStatusEl = document.getElementById("account-status");

    function addAccountRow(username, role) {
      var row = document.createElement("div");
      row.className = "dynamic-row";
      row.dataset.username = username;

      if (window.RS_CURRENT_ROLE === "admin") {
        var label = document.createElement("span");
        label.textContent = username;
        var select = document.createElement("select");
        select.className = "account-role-select";
        ["viewer", "editor", "admin"].forEach(function (r) {
          var opt = document.createElement("option");
          opt.value = r;
          opt.textContent = r.charAt(0).toUpperCase() + r.slice(1);
          if (r === role) opt.selected = true;
          select.appendChild(opt);
        });
        row.appendChild(label);
        row.appendChild(select);
      } else {
        var staticLabel = document.createElement("span");
        staticLabel.textContent = username + " (" + role + ")";
        row.appendChild(staticLabel);
      }

      var accessLabel = document.createElement("label");
      accessLabel.className = "account-personnel-access-label";
      var accessCheckbox = document.createElement("input");
      accessCheckbox.type = "checkbox";
      accessCheckbox.className = "account-personnel-access";
      accessLabel.appendChild(accessCheckbox);
      accessLabel.appendChild(document.createTextNode("Personnel access"));
      row.appendChild(accessLabel);

      var removeBtn = document.createElement("button");
      removeBtn.type = "button";
      removeBtn.className = "row-remove account-delete";
      removeBtn.textContent = "Remove";
      row.appendChild(removeBtn);
      accountList.appendChild(row);
      return row;
    }

    function wireAccountDelete(row) {
      row.querySelector(".account-delete").addEventListener("click", function () {
        var username = row.dataset.username;
        if (!confirm("Remove account '" + username + "'?")) return;
        fetch("/api/accounts/" + encodeURIComponent(username), { method: "DELETE" })
          .then(function (r) { return r.json(); })
          .then(function (data) {
            if (data.error) {
              accountStatusEl.textContent = data.error;
            } else {
              row.remove();
              accountStatusEl.textContent = data.message || "";
            }
          })
          .catch(function () { accountStatusEl.textContent = "Request failed."; });
      });
    }

    function wireAccountRoleSelect(row) {
      var select = row.querySelector(".account-role-select");
      if (!select) return;
      select.addEventListener("change", function () {
        var username = row.dataset.username;
        var newRole = select.value;
        var previousRole = select.dataset.previousRole || newRole;
        fetch("/api/accounts/" + encodeURIComponent(username) + "/role", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ role: newRole })
        })
          .then(function (r) { return r.json(); })
          .then(function (data) {
            accountStatusEl.textContent = data.message || data.error || "";
            if (data.error) {
              select.value = previousRole;
            } else {
              select.dataset.previousRole = newRole;
            }
          })
          .catch(function () {
            accountStatusEl.textContent = "Request failed.";
            select.value = previousRole;
          });
      });
      select.dataset.previousRole = select.value;
    }

    function wireAccountPersonnelAccess(row) {
      var checkbox = row.querySelector(".account-personnel-access");
      if (!checkbox) return;
      checkbox.addEventListener("change", function () {
        var username = row.dataset.username;
        var allowed = checkbox.checked;
        fetch("/api/accounts/" + encodeURIComponent(username) + "/personnel-access", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ allowed: allowed })
        })
          .then(function (r) { return r.json(); })
          .then(function (data) {
            accountStatusEl.textContent = data.message || data.error || "";
            if (data.error) checkbox.checked = !allowed;
          })
          .catch(function () {
            accountStatusEl.textContent = "Request failed.";
            checkbox.checked = !allowed;
          });
      });
    }

    accountList.querySelectorAll(".dynamic-row").forEach(function (row) {
      wireAccountDelete(row);
      wireAccountRoleSelect(row);
      wireAccountPersonnelAccess(row);
    });
    if (pendingAccountList) {
      pendingAccountList.querySelectorAll(".dynamic-row").forEach(function (row) {
        wireAccountDelete(row);
        row.querySelector(".account-approve").addEventListener("click", function () {
          var username = row.dataset.username;
          fetch("/api/accounts/" + encodeURIComponent(username) + "/approve", { method: "POST" })
            .then(function (r) { return r.json(); })
            .then(function (data) {
              if (data.error) {
                accountStatusEl.textContent = data.error;
                return;
              }
              var role = row.querySelector("span").textContent.match(/\(([^)]+)\)/);
              row.remove();
              var newRow = addAccountRow(username, role ? role[1] : "viewer");
              wireAccountDelete(newRow);
              wireAccountRoleSelect(newRow);
              wireAccountPersonnelAccess(newRow);
              accountStatusEl.textContent = data.message || "";
            })
            .catch(function () { accountStatusEl.textContent = "Request failed."; });
        });
      });
    }

    accountCreateBtn.addEventListener("click", function () {
      var username = document.getElementById("p-new-username").value.trim();
      var password = document.getElementById("p-new-password").value;
      var role = document.getElementById("p-new-role").value;
      accountStatusEl.textContent = "Creating...";
      fetch("/api/accounts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: username, password: password, role: role })
      })
        .then(function (r) { return r.json(); })
        .then(function (data) {
          accountStatusEl.textContent = data.message || data.error || "";
          if (!data.error) {
            var newRow = addAccountRow(username.toLowerCase(), role);
            wireAccountDelete(newRow);
            wireAccountRoleSelect(newRow);
            wireAccountPersonnelAccess(newRow);
            document.getElementById("p-new-username").value = "";
            document.getElementById("p-new-password").value = "";
          }
        })
        .catch(function () { accountStatusEl.textContent = "Request failed."; });
    });

    // ---- Save Preferences ----
    var saveBtn = document.getElementById("prefs-save");
    var saveStatusEl = document.getElementById("prefs-save-status");

    saveBtn.addEventListener("click", function () {
      var payload = {
        scalars: {
          "paths.recordings_dir": document.getElementById("p-recordings-dir").value,
          "paths.logs_dir": document.getElementById("p-logs-dir").value,
          "capture.plugin": document.getElementById("p-plugin").value,
          "capture.auto_launch": document.getElementById("p-auto-launch").checked,
          "capture.executable": document.getElementById("p-executable").value,
          "capture.arguments": document.getElementById("p-arguments").value.split("\n").map(function (s) { return s.trim(); }).filter(Boolean),
          "capture.restart_on_exit": document.getElementById("p-restart-on-exit").checked,
          "capture.restart_delay_seconds": parseInt(document.getElementById("p-restart-delay").value, 10) || 0,
          "whisper.model": document.getElementById("p-model").value === "__custom__"
            ? document.getElementById("p-model-custom").value.trim()
            : document.getElementById("p-model").value,
          "whisper.device": document.getElementById("p-device").value,
          "whisper.compute_type": document.getElementById("p-compute-type").value,
          "whisper.beam_size": parseInt(document.getElementById("p-beam-size").value, 10) || 1,
          "whisper.vad_filter": document.getElementById("p-vad-filter").checked,
          "logging.active_window_seconds": parseInt(document.getElementById("p-active-window").value, 10) || 0,
          "logging.header_silence_minutes": parseInt(document.getElementById("p-header-silence").value, 10) || 0,
          "logging.show_radio_id": document.getElementById("p-show-radio-id").checked,
          "logging.hallucination_phrases": document.getElementById("p-hallucination-phrases").value.split("\n").map(function (s) { return s.trim(); }).filter(Boolean),
          "logging.sdrtrunk_playlist_path": document.getElementById("p-sdrtrunk-playlist").value.trim(),
          "notifications.enabled": document.getElementById("p-notif-enabled").checked,
          "notifications.ntfy.server": document.getElementById("p-ntfy-server").value,
          "notifications.ntfy.topic": document.getElementById("p-ntfy-topic").value,
          "notifications.telegram.enabled": document.getElementById("p-tg-enabled").checked,
          "notifications.telegram.bot_token": document.getElementById("p-tg-token").value.trim(),
          "notifications.telegram.chat_id": document.getElementById("p-tg-chat").value.trim(),
          "notifications.email.enabled": document.getElementById("p-email-enabled").checked,
          "notifications.email.smtp_host": document.getElementById("p-email-host").value.trim(),
          "notifications.email.smtp_port": parseInt(document.getElementById("p-email-port").value, 10) || 587,
          "notifications.email.use_tls": document.getElementById("p-email-tls").checked,
          "notifications.email.username": document.getElementById("p-email-user").value.trim(),
          "notifications.email.password": document.getElementById("p-email-pass").value,
          "notifications.email.from": document.getElementById("p-email-from").value.trim(),
          "notifications.email.to": document.getElementById("p-email-to").value.trim(),
          "dashboard.host": document.getElementById("p-host").value,
          "dashboard.port": parseInt(document.getElementById("p-port").value, 10) || 8420,
          "dashboard.page_size": parseInt(document.getElementById("p-page-size").value, 10) || 50,
          "debug.show_console": document.getElementById("p-show-console").checked,
          "auth.enabled": document.getElementById("p-auth-enabled").checked,
          "features.map_enabled": document.getElementById("p-map-enabled").checked,
          "features.editing_enabled": document.getElementById("p-editing-enabled").checked,
          "features.personnel_enabled": document.getElementById("p-personnel-enabled").checked,
          "features.viewers_can_edit_radios": document.getElementById("p-viewers-edit-radios").checked,
          "features.audio_output_enabled": document.getElementById("p-audio-output-enabled").checked
        },
        talkgroups: collectTalkgroups(),
        notification_rules: collectRules(),
        team_talkgroups: collectTeamTalkgroups(),
        monitoring_groups: collectMonitoringGroups()
      };

      saveStatusEl.textContent = "Saving...";
      fetch("/api/preferences", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      })
        .then(function (r) { return r.json(); })
        .then(function (data) {
          saveStatusEl.textContent = data.error || data.message || "";
          if (data.error) return;

          if (data.download_needed) {
            restartModalText.textContent = "Preferences saved. The new Whisper model isn't downloaded yet -- " +
              "download it before restarting the live watcher.";
            restartModalDownloadBtn.hidden = false;
            restartModalRestartBtn.hidden = true;
            restartModalOverlay.hidden = false;
          } else if (data.restart_recommended && data.live_watcher_running) {
            restartModalText.textContent = "Preferences saved. Some changes need the live watcher restarted to take effect.";
            restartModalDownloadBtn.hidden = true;
            restartModalRestartBtn.hidden = false;
            restartModalOverlay.hidden = false;
          }
        })
        .catch(function () { saveStatusEl.textContent = "Save failed."; });
    });

    // ---- Restart-live-watcher / download-model prompt (shown after a Save that needs one) ----
    var restartModalOverlay = document.getElementById("restart-modal-overlay");
    var restartModalText = document.getElementById("restart-modal-text");
    var restartModalProgress = document.getElementById("restart-modal-progress");
    var restartModalDownloadBtn = document.getElementById("restart-modal-download");
    var restartModalRestartBtn = document.getElementById("restart-modal-restart");
    var downloadPollTimer = null;

    function closeRestartModal() {
      restartModalOverlay.hidden = true;
      restartModalProgress.textContent = "";
      if (downloadPollTimer) { clearInterval(downloadPollTimer); downloadPollTimer = null; }
    }

    document.getElementById("restart-modal-close").addEventListener("click", closeRestartModal);
    document.getElementById("restart-modal-later").addEventListener("click", closeRestartModal);
    restartModalOverlay.addEventListener("click", function (e) {
      if (e.target === restartModalOverlay) closeRestartModal();
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && !restartModalOverlay.hidden) closeRestartModal();
    });

    restartModalRestartBtn.addEventListener("click", function () {
      restartModalRestartBtn.disabled = true;
      restartModalProgress.textContent = "Restarting -- this can take a few seconds while it's verified...";
      fetch("/api/restart-live", { method: "POST" })
        .then(function (r) { return r.json(); })
        .then(function (data) {
          saveStatusEl.textContent = data.error || data.message || "";
          restartModalRestartBtn.disabled = false;
          closeRestartModal();
        })
        .catch(function () {
          saveStatusEl.textContent = "Restart failed.";
          restartModalRestartBtn.disabled = false;
          closeRestartModal();
        });
    });

    restartModalDownloadBtn.addEventListener("click", function () {
      restartModalDownloadBtn.disabled = true;
      restartModalProgress.textContent = "Starting download...";
      fetch("/api/download-model", { method: "POST" })
        .then(function (r) { return r.json(); })
        .then(function (data) {
          if (data.error) {
            restartModalProgress.textContent = data.error;
            restartModalDownloadBtn.disabled = false;
            return;
          }
          downloadPollTimer = setInterval(function () {
            fetch("/api/download-model/status")
              .then(function (r) { return r.json(); })
              .then(function (status) {
                if (status.state === "running") {
                  restartModalProgress.textContent = "Downloading and verifying model -- this can take a while " +
                    "on a large model; safe to leave this open.";
                  return;
                }
                clearInterval(downloadPollTimer);
                downloadPollTimer = null;
                restartModalDownloadBtn.disabled = false;
                if (status.state === "done") {
                  restartModalText.textContent = "Model downloaded and verified.";
                  restartModalProgress.textContent = "You can restart the live watcher now.";
                  restartModalDownloadBtn.hidden = true;
                  restartModalRestartBtn.hidden = false;
                } else {
                  restartModalProgress.textContent = "Download failed -- check logs/download_latest.log for details.";
                }
              });
          }, 2000);
        })
        .catch(function () {
          restartModalProgress.textContent = "Failed to start download.";
          restartModalDownloadBtn.disabled = false;
        });
    });
  }

  // ---- Shut down system -- lives in the sidebar (base.html), so it's on every page ----
  function initShutdown() {
    var shutdownBtn = document.getElementById("shutdown-system");
    if (!shutdownBtn) return;

    var shutdownZone = document.getElementById("shutdown-zone");
    var shutdownChoices = document.getElementById("shutdown-choices");
    var shutdownStopAllBtn = document.getElementById("shutdown-stop-all");
    var shutdownKeepRecordingBtn = document.getElementById("shutdown-keep-recording");
    var shutdownCancelBtn = document.getElementById("shutdown-cancel");
    var shutdownStatusEl = document.getElementById("shutdown-status");

    function doShutdown(mode, confirmMessage) {
      if (!confirm(confirmMessage)) return;
      shutdownStopAllBtn.disabled = true;
      shutdownKeepRecordingBtn.disabled = true;
      fetch("/api/shutdown", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mode: mode })
      })
        .then(function (r) { return r.json(); })
        .then(function (data) { shutdownStatusEl.textContent = data.message || data.error || "Shutting down..."; })
        .catch(function () { shutdownStatusEl.textContent = "Shutting down..."; });
    }

    shutdownBtn.addEventListener("click", function () {
      shutdownZone.style.display = "none";
      shutdownChoices.style.display = "";
    });
    shutdownCancelBtn.addEventListener("click", function () {
      shutdownChoices.style.display = "none";
      shutdownZone.style.display = "";
    });
    shutdownStopAllBtn.addEventListener("click", function () {
      doShutdown("stop_all", "Stop the live watcher, its capture tool, and this dashboard? You'll need to relaunch RadioScribe to use it again.");
    });
    shutdownKeepRecordingBtn.addEventListener("click", function () {
      doShutdown("keep_recording", "Close this dashboard while the live watcher and its capture tool keep running unattended? " +
        "If you later close the capture tool (e.g. SDRTrunk) yourself, the live watcher will stop instead of relaunching it.");
    });
  }

  function initSidebarDrawer() {
    var toggle = document.getElementById("sidebar-toggle");
    var sidebar = document.getElementById("sidebar");
    var backdrop = document.getElementById("sidebar-backdrop");
    if (!toggle || !sidebar || !backdrop) return;

    function close() {
      sidebar.classList.remove("open");
      backdrop.hidden = true;
      toggle.setAttribute("aria-expanded", "false");
    }
    function open() {
      sidebar.classList.add("open");
      backdrop.hidden = false;
      toggle.setAttribute("aria-expanded", "true");
    }

    toggle.addEventListener("click", function () {
      if (sidebar.classList.contains("open")) close(); else open();
    });
    backdrop.addEventListener("click", close);
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && sidebar.classList.contains("open")) close();
    });
    sidebar.querySelectorAll("nav a").forEach(function (a) {
      a.addEventListener("click", close);
    });
  }

  function initVersionBadge() {
    var badge = document.getElementById("version-badge");
    var dot = document.getElementById("version-update-dot");
    var overlay = document.getElementById("version-modal-overlay");
    var body = document.getElementById("version-modal-body");
    var closeBtn = document.getElementById("version-modal-close");
    if (!badge) return;

    var data = null;
    var loading = false;

    function escapeHtml(s) {
      return String(s).replace(/[&<>"']/g, function (c) {
        return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
      });
    }

    function renderModal() {
      if (!data) {
        body.textContent = loading ? "Loading version history..." : "Couldn't load version history.";
        return;
      }
      var banner = "";
      if (!data.up_to_date) {
        banner = '<p class="version-update-banner">Update available: v' + escapeHtml(data.latest) +
          ' -- <a href="' + data.repo_url + '" target="_blank" rel="noopener">view on GitHub</a></p>';
      } else if (!data.checked_remote) {
        banner = '<p class="version-update-banner version-offline-note">' +
          "Couldn't check for newer releases (offline?) -- showing installed version history.</p>";
      }
      var rows = data.entries.map(function (e) {
        return '<tr class="' + (e.current ? "version-row-current" : "") + '">' +
          "<td>" + escapeHtml(e.version) + (e.current ? ' <span class="version-current-tag">current</span>' : "") + "</td>" +
          "<td>" + escapeHtml(e.date) + "</td>" +
          "<td>" + e.body_html + "</td>" +
          "</tr>";
      }).join("");
      body.innerHTML = banner +
        '<table class="version-table"><thead><tr><th>Version</th><th>Date</th><th>Release Notes</th></tr></thead>' +
        "<tbody>" + rows + "</tbody></table>";
    }

    function load() {
      if (data || loading) return;
      loading = true;
      fetch("/api/version-history")
        .then(function (r) { return r.json(); })
        .then(function (d) {
          data = d;
          loading = false;
          dot.hidden = d.up_to_date;
          renderModal();
        })
        .catch(function () { loading = false; renderModal(); });
    }

    badge.addEventListener("click", function () {
      overlay.hidden = false;
      if (data) { renderModal(); } else { body.textContent = "Loading version history..."; load(); }
    });
    closeBtn.addEventListener("click", function () { overlay.hidden = true; });
    overlay.addEventListener("click", function (e) { if (e.target === overlay) overlay.hidden = true; });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && !overlay.hidden) overlay.hidden = true;
    });
  }

  function initSessions() {
    var createBtn = document.getElementById("session-create");
    var statusEl = document.getElementById("session-status");
    var nameInput = document.getElementById("s-new-name");
    var folderInput = document.getElementById("s-new-folder");
    var pathPreview = document.getElementById("s-full-path-preview");
    var rootDisplay = document.getElementById("s-root-display");
    var rootChangeBtn = document.getElementById("s-root-change");

    var sessionsRoot = rootDisplay.textContent === "not set" ? null : rootDisplay.textContent;

    function joinPath(root, leaf) {
      return root.replace(/[\\/]+$/, "") + "/" + leaf.replace(/^[\\/]+/, "");
    }

    function updatePreview() {
      var leaf = folderInput.value.trim();
      if (!sessionsRoot) {
        pathPreview.textContent = "-- pick a sessions folder above --";
      } else if (!leaf) {
        pathPreview.textContent = joinPath(sessionsRoot, "...");
      } else {
        pathPreview.textContent = joinPath(sessionsRoot, leaf);
      }
    }
    folderInput.addEventListener("input", updatePreview);
    updatePreview();

    // ---- Popup folder browser (change the sessions folder) ----
    var rootOverlay = document.getElementById("s-root-modal-overlay");
    var rootCloseBtn = document.getElementById("s-root-modal-close");
    var rootStatusEl = document.getElementById("s-root-status");
    var sBreadcrumb = document.getElementById("s-breadcrumb");
    var sFolderList = document.getElementById("s-folder-list");
    var sUseFolderBtn = document.getElementById("s-use-folder");
    var sCurrentPath = null;
    var sIsDriveList = false;

    function sBrowse(path) {
      var url = "/api/browse" + (path ? "?path=" + encodeURIComponent(path) : "");
      fetch(url)
        .then(function (r) { return r.json(); })
        .then(function (data) {
          if (data.error) {
            sBreadcrumb.textContent = data.error;
            return;
          }
          sCurrentPath = data.is_drive_list ? null : data.path;
          sIsDriveList = data.is_drive_list;
          sBreadcrumb.textContent = data.is_drive_list ? "This PC" : data.path;
          sFolderList.innerHTML = "";

          if (data.parent !== null && data.parent !== undefined) {
            var up = document.createElement("div");
            up.className = "folder-row folder-up";
            up.textContent = ".. (up)";
            up.addEventListener("click", function () { sBrowse(data.parent); });
            sFolderList.appendChild(up);
          }

          data.folders.forEach(function (f) {
            var row = document.createElement("div");
            row.className = "folder-row";
            row.textContent = f.name;
            row.addEventListener("click", function () { sBrowse(f.path); });
            sFolderList.appendChild(row);
          });

          sUseFolderBtn.disabled = sCurrentPath === null || sIsDriveList;
        })
        .catch(function () {});
    }

    rootChangeBtn.addEventListener("click", function () {
      rootStatusEl.textContent = "";
      rootOverlay.hidden = false;
      sBrowse(sessionsRoot);
    });
    rootCloseBtn.addEventListener("click", function () { rootOverlay.hidden = true; });
    rootOverlay.addEventListener("click", function (e) { if (e.target === rootOverlay) rootOverlay.hidden = true; });

    sUseFolderBtn.addEventListener("click", function () {
      if (!sCurrentPath) return;
      sUseFolderBtn.disabled = true;
      rootStatusEl.textContent = "Saving...";
      fetch("/api/sessions/root", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: sCurrentPath })
      })
        .then(function (r) { return r.json(); })
        .then(function (data) {
          sUseFolderBtn.disabled = false;
          if (data.error) {
            rootStatusEl.textContent = data.error;
            return;
          }
          sessionsRoot = data.path;
          rootDisplay.textContent = sessionsRoot;
          updatePreview();
          rootOverlay.hidden = true;
        })
        .catch(function () { sUseFolderBtn.disabled = false; rootStatusEl.textContent = "Request failed."; });
    });

    document.querySelectorAll(".session-activate").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var row = btn.closest(".session-row");
        var id = row.dataset.id;
        if (!confirm("Switch to this session? The live watcher must be stopped first.")) return;
        btn.disabled = true;
        fetch("/api/sessions/" + encodeURIComponent(id) + "/activate", { method: "POST" })
          .then(function (r) { return r.json(); })
          .then(function (data) {
            if (data.error) {
              statusEl.textContent = data.error;
              btn.disabled = false;
            } else {
              window.location.reload();
            }
          })
          .catch(function () { statusEl.textContent = "Request failed."; btn.disabled = false; });
      });
    });

    createBtn.addEventListener("click", function () {
      var name = nameInput.value.trim();
      var leaf = folderInput.value.trim();
      if (!name || !leaf) {
        statusEl.textContent = "Name and folder name are both required.";
        return;
      }
      if (!sessionsRoot) {
        statusEl.textContent = "Pick a sessions folder above first.";
        return;
      }
      var baseDir = joinPath(sessionsRoot, leaf);
      createBtn.disabled = true;
      statusEl.textContent = "Creating...";
      fetch("/api/sessions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: name, base_dir: baseDir })
      })
        .then(function (r) { return r.json(); })
        .then(function (data) {
          if (data.error) {
            statusEl.textContent = data.error;
            createBtn.disabled = false;
            return;
          }
          return fetch("/api/sessions/" + encodeURIComponent(data.id) + "/activate", { method: "POST" })
            .then(function (r) { return r.json(); })
            .then(function (activateData) {
              if (activateData.error) {
                statusEl.textContent = activateData.error;
                createBtn.disabled = false;
              } else {
                window.location.reload();
              }
            });
        })
        .catch(function () { statusEl.textContent = "Request failed."; createBtn.disabled = false; });
    });
  }

  function initPersonnel() {
    var personStatus = document.getElementById("person-status");
    var radioStatus = document.getElementById("radio-status");

    function postJSON(url, body) {
      return fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body || {})
      }).then(function (r) { return r.json(); });
    }

    var searchInput = document.getElementById("personnel-search");
    if (searchInput) {
      var filterableLists = ["person-list", "permanent-radio-list", "semi-radio-list", "temp-radio-list"]
        .map(function (id) { return document.getElementById(id); })
        .filter(Boolean);
      searchInput.addEventListener("input", function () {
        var needle = searchInput.value.trim().toLowerCase();
        filterableLists.forEach(function (list) {
          list.querySelectorAll(".dynamic-row").forEach(function (row) {
            row.style.display = !needle || row.textContent.toLowerCase().indexOf(needle) !== -1 ? "" : "none";
          });
        });
      });
    }

    var personAddBtn = document.getElementById("person-add");
    if (personAddBtn) personAddBtn.addEventListener("click", function () {
      var name = document.getElementById("p-new-name").value.trim();
      var title = document.getElementById("p-new-title").value.trim();
      if (!name) { personStatus.textContent = "A name is required."; return; }
      postJSON("/api/personnel", { name: name, title: title })
        .then(function (data) {
          if (data.error) { personStatus.textContent = data.error; return; }
          window.location.reload();
        })
        .catch(function () { personStatus.textContent = "Request failed."; });
    });

    document.querySelectorAll(".person-remove").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var row = btn.closest(".dynamic-row");
        var id = row.dataset.id;
        if (!confirm("Remove this person? Any radios assigned to them will become unassigned.")) return;
        fetch("/api/personnel/" + encodeURIComponent(id), { method: "DELETE" })
          .then(function (r) { return r.json(); })
          .then(function (data) {
            if (data.error) { personStatus.textContent = data.error; return; }
            window.location.reload();
          })
          .catch(function () { personStatus.textContent = "Request failed."; });
      });
    });

    function addRadio(inputId, kind, buttonId, teamInputId) {
      var button = document.getElementById(buttonId);
      if (!button) return;
      button.addEventListener("click", function () {
        var radioId = document.getElementById(inputId).value.trim();
        var teamInput = teamInputId && document.getElementById(teamInputId);
        if (!radioId) { radioStatus.textContent = "A radio ID is required."; return; }
        postJSON("/api/radios", { radio_id: radioId, kind: kind, team_number: teamInput ? teamInput.value.trim() : "" })
          .then(function (data) {
            if (data.error) { radioStatus.textContent = data.error; return; }
            window.location.reload();
          })
          .catch(function () { radioStatus.textContent = "Request failed."; });
      });
    }
    addRadio("p-new-permanent-id", "permanent", "permanent-radio-add", "p-new-permanent-team");
    addRadio("p-new-semi-id", "semi_permanent", "semi-radio-add", "p-new-semi-team");
    addRadio("p-new-temp-id", "temporary", "temp-radio-add", "p-new-temp-team");

    document.querySelectorAll(".radio-team-save").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var row = btn.closest(".radio-row");
        var radioId = row.dataset.id;
        var teamNumber = row.querySelector(".radio-team-number").value.trim();
        postJSON("/api/radios/" + encodeURIComponent(radioId) + "/team-number", { team_number: teamNumber })
          .then(function (data) {
            if (data.error) { radioStatus.textContent = data.error; return; }
            window.location.reload();
          })
          .catch(function () { radioStatus.textContent = "Request failed."; });
      });
    });

    document.querySelectorAll(".radio-remove").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var radioId = btn.closest(".radio-row").dataset.id;
        if (!confirm("Remove radio '" + radioId + "' entirely?")) return;
        fetch("/api/radios/" + encodeURIComponent(radioId), { method: "DELETE" })
          .then(function (r) { return r.json(); })
          .then(function (data) {
            if (data.error) { radioStatus.textContent = data.error; return; }
            window.location.reload();
          })
          .catch(function () { radioStatus.textContent = "Request failed."; });
      });
    });

    document.querySelectorAll(".radio-row[data-kind='semi_permanent'], .radio-row[data-kind='temporary']").forEach(function (row) {
      var targetSelect = row.querySelector(".radio-assign-target");
      var guestInput = row.querySelector(".radio-guest-name");
      if (!targetSelect || !guestInput) return; // assign/return controls hidden -- this account can't link radios
      targetSelect.addEventListener("change", function () {
        guestInput.style.display = targetSelect.value === "guest" ? "" : "none";
      });

      row.querySelector(".radio-assign").addEventListener("click", function () {
        var radioId = row.dataset.id;
        var value = targetSelect.value;
        var body = {};
        if (value === "guest") {
          var guestName = guestInput.value.trim();
          if (!guestName) { radioStatus.textContent = "Enter a guest name."; return; }
          body.guest_name = guestName;
        } else if (value.indexOf("person:") === 0) {
          body.person_id = value.slice("person:".length);
        } else {
          radioStatus.textContent = "Pick a person or guest first.";
          return;
        }
        postJSON("/api/radios/" + encodeURIComponent(radioId) + "/assign", body)
          .then(function (data) {
            if (data.error) { radioStatus.textContent = data.error; return; }
            window.location.reload();
          })
          .catch(function () { radioStatus.textContent = "Request failed."; });
      });

      row.querySelector(".radio-return").addEventListener("click", function () {
        var radioId = row.dataset.id;
        postJSON("/api/radios/" + encodeURIComponent(radioId) + "/return")
          .then(function (data) {
            if (data.error) { radioStatus.textContent = data.error; return; }
            window.location.reload();
          })
          .catch(function () { radioStatus.textContent = "Request failed."; });
      });
    });

    document.querySelectorAll(".radio-row[data-kind='permanent']").forEach(function (row) {
      var reassignBtn = row.querySelector(".radio-reassign");
      if (!reassignBtn) return; // reassign hidden -- this account can't link radios
      reassignBtn.addEventListener("click", function () {
        var radioId = row.dataset.id;
        var personId = row.querySelector(".radio-reassign-target").value;
        if (!personId) { radioStatus.textContent = "Pick who to reassign this radio to."; return; }
        if (!confirm("Reassign this permanent radio to a different person?")) return;
        postJSON("/api/radios/" + encodeURIComponent(radioId) + "/reassign", { person_id: personId })
          .then(function (data) {
            if (data.error) { radioStatus.textContent = data.error; return; }
            window.location.reload();
          })
          .catch(function () { radioStatus.textContent = "Request failed."; });
      });
    });
  }

  initSidebarDrawer();
  initVersionBadge();
  if (window.RS_MODE === "live") initLive();
  if (window.RS_MODE === "history") initHistory();
  if (window.RS_MODE === "preferences") initPreferences();
  if (window.RS_MODE === "sessions") initSessions();
  if (window.RS_MODE === "personnel") initPersonnel();
  initShutdown();
})();
