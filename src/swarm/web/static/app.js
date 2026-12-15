// Keeps a page current. Every two seconds it asks /poll what was recorded; when something was,
// it adds the new activity lines, updates the attention count in the title and replaces what
// <main> holds with <main> of a fresh copy of this same page. A replacement that cannot be
// made yet (the operator is typing, or the fetch failed) is kept as stale and retried each tick.
// When the page cannot update for a while, #notice says why.
(function () {
  "use strict";
  // The sign-in page has nothing to update, and a token being typed must not be lost.
  if (location.pathname === "/sign-in") return;
  const INTERVAL = 2000;
  const first = document.querySelector("main");
  // The newest activity line the page was rendered after; null on a page without one.
  let seq = first === null || !first.dataset.seq ? null : Number(first.dataset.seq);
  let stale = false; // something was recorded that the page does not show yet
  // The attention count the page last knew: at first, the one in the title it was served with.
  const counted = /^\((\d+)\) /.exec(document.title);
  let known = counted === null ? 0 : Number(counted[1]);
  let held = 0; // ticks in a row a replacement was held back by the operator's typing
  let failures = 0; // polls in a row that failed
  let cut = false; // the session was refused while the page held a draft

  const HELD = "This page has an unsent answer, so it is not updating. Send it, or reload the page to drop it.";
  const DOWN = "Swarm is not answering, so this page is not updating. Reload it to try again.";

  function notify() {
    const notice = document.getElementById("notice");
    if (notice === null) return;
    const text = failures >= 3 || cut ? DOWN : held > 1 ? HELD : "";
    notice.textContent = text;
    notice.hidden = text === "";
  }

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

  // The session was refused. Going to the sign-in page would lose an unsent draft, so with one
  // the page stays, says Swarm is not answering, and keeps asking.
  function signIn() {
    const main = document.querySelector("main");
    if (main !== null && hasDraft(main)) {
      cut = true;
      return;
    }
    location.href = "/sign-in";
  }

  // Replaces <main> with the page's fresh one. Clears `stale` only when that was done, or when
  // there is nothing to replace it with (a refusal or an error page is left as shown). Returns
  // true when the operator's typing held it back.
  async function replaceMain() {
    const main = document.querySelector("main");
    if (main === null) {
      stale = false;
      return false;
    }
    if (typing(main) || hasDraft(main)) return true;
    const response = await fetch(location.href, { credentials: "same-origin" });
    if (response.status === 401 || new URL(response.url).pathname === "/sign-in") {
      signIn();
      return false;
    }
    if (!response.ok) {
      stale = false;
      return false;
    }
    const text = await response.text();
    const fresh = new DOMParser().parseFromString(text, "text/html").querySelector("main");
    if (fresh === null) {
      stale = false;
      return false;
    }
    if (typing(main) || hasDraft(main)) return true; // the operator began typing while it loaded
    const keys = openDetails(main);
    main.replaceChildren(...Array.from(fresh.childNodes).map(function (n) { return document.adoptNode(n); }));
    reopen(main, keys);
    if (fresh.dataset.seq) seq = Number(fresh.dataset.seq);
    stale = false;
    showNewest();
    return false;
  }

  async function poll() {
    const response = await fetch("/poll" + (seq === null ? "" : "?after=" + seq), { credentials: "same-origin" });
    if (response.status === 401) return signIn();
    if (response.status !== 200) throw new Error("poll answered " + response.status);
    const answer = await response.json();
    failures = 0;
    cut = false;
    setCount(answer.attention);
    if (seq === null) {
      seq = answer.seq; // a page that does not say where it was rendered: start from now
      known = answer.attention;
      return;
    }
    // Something counted for attention changed without a line (a project created or removed).
    if (answer.attention !== known) stale = true;
    known = answer.attention;
    // A number below the page's is a new swarm run's, which numbers from the start again.
    if (answer.seq !== seq) {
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
    const heldBack = stale && (await replaceMain());
    held = heldBack ? held + 1 : 0;
  }

  // The next poll is set only once this one has finished, so a slow server is never queued
  // up, and a failed fetch (the server stopped) is tried again at the next tick.
  async function tick() {
    try {
      await poll();
    } catch (e) {
      failures += 1; // tried again at the next tick
    }
    notify();
    setTimeout(tick, INTERVAL);
  }

  showNewest();
  setTimeout(tick, INTERVAL);
})();
