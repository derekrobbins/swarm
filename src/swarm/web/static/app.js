// Keeps a page current. Every two seconds it asks /poll what was recorded; when something was,
// it adds the new activity lines, updates the attention count in the title and replaces what
// <main> holds with <main> of a fresh copy of this same page. A replacement that cannot be
// made yet (the operator is typing, or the fetch failed) is kept as stale and retried each tick.
(function () {
  "use strict";
  // The sign-in page has nothing to update, and a token being typed must not be lost.
  if (location.pathname === "/sign-in") return;
  const INTERVAL = 2000;
  const first = document.querySelector("main");
  // The newest activity line the page was rendered after; null on a page without one.
  let seq = first === null || !first.dataset.seq ? null : Number(first.dataset.seq);
  let stale = false; // something was recorded that the page does not show yet

  function setCount(attention) {
    const bare = document.title.replace(/^\(\d+\) /, "");
    document.title = attention > 0 ? "(" + attention + ") " + bare : bare;
  }

  function showNewest() {
    const activity = document.getElementById("activity");
    if (activity !== null) activity.scrollTop = activity.scrollHeight;
  }

  function typing(main) {
    const active = document.activeElement;
    return main.contains(active) && active.closest("form") !== null;
  }

  // Whether a field holds something the operator entered and has not sent.
  function hasDraft(main) {
    return Array.from(main.querySelectorAll("textarea, input, select")).some(function (f) {
      if (f.tagName === "SELECT") {
        // The default is the options marked selected; a single select with none shows its first.
        const options = Array.from(f.options);
        const marked = options.some(function (o) { return o.defaultSelected; });
        return options.some(function (o, i) { return o.selected !== (marked ? o.defaultSelected : !f.multiple && i === 0); });
      }
      if (f.type === "checkbox" || f.type === "radio") return f.checked !== f.defaultChecked;
      return f.value !== f.defaultValue;
    });
  }

  // The open <details> in <main>, found again after a replacement: a <details> with an id by
  // that id, one without by the nearest element above it that has one and its place inside.
  function openDetails(main) {
    const keys = [];
    main.querySelectorAll("details[open]").forEach(function (d) {
      const owner = d.id ? d : d.parentElement.closest("[id]");
      if (owner === null) return;
      keys.push([owner.id, owner === d ? -1 : Array.from(owner.querySelectorAll("details")).indexOf(d)]);
    });
    return keys;
  }

  function reopen(main, keys) {
    keys.forEach(function (key) {
      const owner = document.getElementById(key[0]);
      const d = owner === null || !main.contains(owner) ? null
        : key[1] < 0 ? owner : owner.querySelectorAll("details")[key[1]];
      if (d) d.open = true;
    });
  }

  function signIn() {
    location.href = "/sign-in";
  }

  // Replaces <main> with the page's fresh one. Clears `stale` only when that was done, or when
  // there is nothing to replace it with (a refusal or an error page is left as shown).
  async function replaceMain() {
    const main = document.querySelector("main");
    if (main === null) {
      stale = false;
      return;
    }
    if (typing(main) || hasDraft(main)) return;
    const response = await fetch(location.href, { credentials: "same-origin" });
    if (response.status === 401 || new URL(response.url).pathname === "/sign-in") return signIn();
    if (!response.ok) {
      stale = false;
      return;
    }
    const text = await response.text();
    const fresh = new DOMParser().parseFromString(text, "text/html").querySelector("main");
    if (fresh === null) {
      stale = false;
      return;
    }
    if (typing(main) || hasDraft(main)) return; // the operator began typing while it loaded
    const keys = openDetails(main);
    main.replaceChildren(...Array.from(fresh.childNodes).map(function (n) { return document.adoptNode(n); }));
    reopen(main, keys);
    if (fresh.dataset.seq) seq = Number(fresh.dataset.seq);
    stale = false;
    showNewest();
  }

  async function poll() {
    const response = await fetch("/poll" + (seq === null ? "" : "?after=" + seq), { credentials: "same-origin" });
    if (response.status === 401) return signIn();
    const answer = await response.json();
    setCount(answer.attention);
    if (seq === null) {
      seq = answer.seq; // a page that does not say where it was rendered: start from now
      return;
    }
    if (answer.seq > seq) {
      stale = true;
      const activity = document.getElementById("activity");
      if (activity !== null) {
        answer.lines.forEach(function (line) {
          const li = document.createElement("li");
          li.textContent = line;
          activity.appendChild(li);
        });
        showNewest();
      }
      seq = answer.seq;
    }
    if (stale) await replaceMain();
  }

  // The next poll is set only once this one has finished, so a slow server is never queued
  // up, and a failed fetch (the server stopped) is tried again at the next tick.
  async function tick() {
    try {
      await poll();
    } catch (e) {
      // try again at the next tick
    }
    setTimeout(tick, INTERVAL);
  }

  showNewest();
  setTimeout(tick, INTERVAL);
})();
