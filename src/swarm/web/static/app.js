// Keeps a page current. Every two seconds it asks /poll what was recorded; when something was,
// it adds the new activity lines, updates the attention count in the title and replaces what
// <main> holds with <main> of a fresh copy of this same page.
(function () {
  "use strict";
  const INTERVAL = 2000;
  let seq = null; // null until the first answer: the page as served is the baseline

  function setCount(attention) {
    const bare = document.title.replace(/^\(\d+\) /, "");
    document.title = attention > 0 ? "(" + attention + ") " + bare : bare;
  }

  function typing(main) {
    const active = document.activeElement;
    return main.contains(active) && active.closest("form") !== null;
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

  async function replaceMain() {
    const main = document.querySelector("main");
    if (main === null || typing(main)) return;
    const response = await fetch(location.href, { credentials: "same-origin" });
    if (response.status === 401 || new URL(response.url).pathname === "/sign-in") return signIn();
    const text = await response.text();
    const fresh = new DOMParser().parseFromString(text, "text/html").querySelector("main");
    if (fresh === null || typing(main)) return; // the operator began typing while it loaded
    const keys = openDetails(main);
    main.replaceChildren(...Array.from(fresh.childNodes).map(function (n) { return document.adoptNode(n); }));
    reopen(main, keys);
  }

  async function poll() {
    const response = await fetch("/poll" + (seq === null ? "" : "?after=" + seq), { credentials: "same-origin" });
    if (response.status === 401) return signIn();
    const answer = await response.json();
    setCount(answer.attention);
    const advanced = seq !== null && answer.seq !== seq;
    seq = answer.seq;
    if (!advanced) return;
    const activity = document.getElementById("activity");
    if (activity !== null) {
      answer.lines.forEach(function (line) {
        const li = document.createElement("li");
        li.textContent = line;
        activity.appendChild(li);
      });
    }
    await replaceMain();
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

  setTimeout(tick, INTERVAL);
})();
