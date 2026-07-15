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

    load();
  }

  if (window.RS_MODE === "live") initLive();
  if (window.RS_MODE === "history") initHistory();
})();
