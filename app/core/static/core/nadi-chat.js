/* Nadi's chat box on every page (core/chat.py, core/_nadi_chat.html).
   The conversation is kept only in this browser tab (sessionStorage), so it
   follows the person from page to page and is gone when the tab closes.
   Vitalage's server keeps no chat text. */
(function () {
  "use strict";
  var root = document.getElementById("nadi");
  if (!root) return;
  var STORE = "nadi-chat", OPEN = "nadi-open", MAX_KEEP = 40, MAX_SEND = 6;
  var fab = root.querySelector(".nadi-fab");
  var panel = root.querySelector(".nadi-panel");
  var closeBtn = root.querySelector(".nadi-close");
  var state = root.getAttribute("data-state");
  var key = root.getAttribute("data-key") || "";

  function store(name, value) { try { if (value === null) sessionStorage.removeItem(name); else sessionStorage.setItem(name, value); } catch (e) {} }
  function stored(name) { try { return sessionStorage.getItem(name); } catch (e) { return null; } }

  // Only a signed-in person who turned Nadi on keeps a chat in the tab.
  if (state !== "ready") store(STORE, null);

  function setOpen(open, focus) {
    panel.hidden = !open;
    fab.setAttribute("aria-expanded", open ? "true" : "false");
    root.classList.toggle("is-open", open);
    store(OPEN, open ? "1" : null);
    if (open && focus) {
      var box = panel.querySelector("textarea") || panel.querySelector(".btn") || closeBtn;
      box.focus();
    }
    if (!open && focus) fab.focus();
  }
  fab.addEventListener("click", function () { setOpen(true, true); });
  closeBtn.addEventListener("click", function () { setOpen(false, true); });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape" && !panel.hidden) setOpen(false, true); });
  if (stored(OPEN) === "1") setOpen(true, false);

  if (state !== "ready") return;

  var log = panel.querySelector(".nadi-log");
  var form = panel.querySelector(".nadi-form");
  var box = form.querySelector("textarea");
  var sendBtn = form.querySelector(".nadi-send");
  var useReport = form.querySelector("input[name=use_report]");
  var strings = document.getElementById("nadi-strings");
  var endpoint = root.getAttribute("data-endpoint");
  var token = form.querySelector("input[name=csrfmiddlewaretoken]").value;
  var starters = log.querySelector("[data-starters]");
  var busy = false;

  function load() {
    try {
      var data = JSON.parse(stored(STORE) || "null");
      if (data && data.key === key && Array.isArray(data.items)) return data.items;
    } catch (e) {}
    return [];
  }
  var items = load();
  function save() { store(STORE, JSON.stringify({ key: key, items: items.slice(-MAX_KEEP) })); }

  // Plain text only: lines that start with "- " become a list.
  function textBlock(parent, text) {
    var list = null;
    String(text).split(/\n+/).forEach(function (line) {
      line = line.trim();
      if (!line) return;
      var m = line.match(/^[-•*]\s+(.*)$/);
      if (m) {
        if (!list) { list = document.createElement("ul"); parent.appendChild(list); }
        var li = document.createElement("li"); li.textContent = m[1]; list.appendChild(li);
      } else {
        list = null;
        var p = document.createElement("p"); p.textContent = line; parent.appendChild(p);
      }
    });
  }

  function chipsFor(questions) {
    var wrap = document.createElement("div");
    wrap.className = "nadi-chips";
    questions.forEach(function (q) {
      var b = document.createElement("button");
      b.type = "button"; b.className = "nadi-chip"; b.textContent = q;
      wrap.appendChild(b);
    });
    return wrap;
  }

  function render(item, withChips) {
    var div = document.createElement("div");
    div.className = "nadi-msg " + (item.role === "person" ? "nadi-me" : "nadi-from") + (item.kind === "error" ? " nadi-error" : "");
    if (item.notice) {
      var n = document.createElement("p"); n.className = "nadi-notice"; n.setAttribute("role", "alert");
      n.textContent = item.notice; div.appendChild(n);
    }
    if (item.kind === "support") div.classList.add("nadi-support");
    textBlock(div, item.text);
    if (item.consent) {
      var a = document.createElement("a"); a.className = "btn"; a.href = strings.dataset.consentUrl;
      a.textContent = strings.dataset.turnOn; div.appendChild(a);
    }
    log.appendChild(div);
    if (withChips && item.follow_ups && item.follow_ups.length) log.appendChild(chipsFor(item.follow_ups));
    return div;
  }

  function redraw() {
    Array.prototype.slice.call(log.querySelectorAll(".nadi-msg:not(:first-child), .nadi-chips:not([data-starters])"))
      .forEach(function (el) { el.remove(); });
    starters.hidden = items.length > 0;
    items.forEach(function (item, i) { render(item, i === items.length - 1); });
    log.scrollTop = log.scrollHeight;
  }
  redraw();

  function history() {
    return items.filter(function (i) { return i.kind !== "error" && i.kind !== "support"; })
      .slice(-MAX_SEND).map(function (i) { return { role: i.role, text: i.text }; });
  }

  function ask(question) {
    question = (question || "").trim();
    if (!question || busy) return;
    var earlier = history();
    busy = true; sendBtn.disabled = true;
    items.push({ role: "person", text: question });
    save(); starters.hidden = true;
    render(items[items.length - 1]);
    box.value = "";
    var wait = render({ role: "nadi", text: strings.dataset.thinking });
    wait.classList.add("nadi-wait");
    log.scrollTop = log.scrollHeight;

    fetch(endpoint, {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "Accept": "application/json", "X-CSRFToken": token },
      body: JSON.stringify({ question: question, history: earlier, use_report: useReport.checked, page: document.title })
    }).then(function (r) {
      return r.json().catch(function () { return { error: strings.dataset.failed }; });
    }).catch(function () {
      return { error: strings.dataset.failed };
    }).then(function (data) {
      wait.remove();
      var item = data.error
        ? { role: "nadi", kind: "error", text: data.error, consent: !!data.needs_consent }
        : { role: "nadi", kind: data.kind || "answer", text: data.answer, notice: data.notice || "", follow_ups: data.follow_ups || [] };
      // Earlier suggestions are replaced by the newest ones.
      Array.prototype.slice.call(log.querySelectorAll(".nadi-chips:not([data-starters])"))
        .forEach(function (el) { el.remove(); });
      items.push(item); save(); render(item, true);
      log.scrollTop = log.scrollHeight;
      busy = false; sendBtn.disabled = false; box.focus();
    });
  }

  form.addEventListener("submit", function (e) { e.preventDefault(); ask(box.value); });
  box.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing && window.matchMedia("(pointer: fine)").matches) {
      e.preventDefault(); ask(box.value);
    }
  });
  log.addEventListener("click", function (e) {
    var chip = e.target.closest(".nadi-chip");
    if (chip) ask(chip.textContent);
  });
  form.querySelector(".nadi-clear").addEventListener("click", function () {
    items = []; save(); redraw(); box.focus();
  });
})();
