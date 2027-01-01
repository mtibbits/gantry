"use strict";
// The daily page's own check (#330): how old the page is, by this device's clock, on load, every minute and when
// the page is shown. Once each refresh interval it asks its own address, and reloads when that answers.
// docs/daily-screen.md, "The page checks its age", states the rules and the words.
// Every check starts from what the build wrote, so a corrected clock clears what a wrong one caused, and what the
// build could not confirm stays so.
// On a page with a Do list (#296) the same check covers the age of the machines' snapshots, each second, and the list
// says that nothing needs the operator only while neither is in doubt. Every text of the list is the build's own.
(function () {
  const SECOND = 1000, MINUTE = 60000;
  const BEHIND = 5 * MINUTE;
  const DEFAULT_INTERVAL = 15, LONGEST_INTERVAL = 1440;  // in minutes, as gantry/config.py gives them
  const KNOWN = ["unchecked", "cannot-confirm", "fires", "fires-unconfirmed"];
  const CLEAR = ["none", "none-at-build"], COMFORTING = ["fires-only", "can-start", "none"];
  const DAMAGED = "this page's own data cannot be read";
  const BUILT = /^([0-9]{4}-[0-9]{2}-[0-9]{2})T([0-9]{2}:[0-9]{2}):[0-9]{2}([+-][0-9]{2}:[0-9]{2})$/;

  const headline = document.querySelector("h1");
  const banner = document.getElementById("banner");
  const reasons = document.getElementById("reasons");  // null on the fallback page
  const list = readList(document.getElementById("do-state"));  // null on a page with no Do list
  const built = readBuilt(headline, CLEAR);
  // What the headline says with nothing in doubt; null when the page does not say it in a form this script knows.
  const clear = list === null ? { state: "none", text: "nothing on fire" } : readChecked(headline, CLEAR);
  const builtAt = readTime(document.body.dataset.builtAt || "");
  const interval = readInterval(document.body.dataset.intervalMinutes || "");
  const reasonItem = document.createElement("li");
  // Its own element, not live: the banner is read aloud when it appears, and not again each minute.
  const minutes = document.createElement("span");
  minutes.setAttribute("aria-live", "off");
  let shown = null;  // the kind of doubt the banner shows

  // A page saved from a browser holds the state of its last check.
  function readBuilt(el, checked) {
    return { state: checked.includes(el.dataset.state) ? "unchecked" : el.dataset.state, text: el.textContent };
  }

  function readChecked(el, known) {
    const { checkedState: state, checkedText: text } = el.dataset;
    return known.includes(state) && text ? { state, text } : null;
  }

  // `clear` is as the headline's; `oldest` and `limit` are null when they cannot be read.
  function readList(el) {
    if (el === null) return null;
    return {
      el, built: readBuilt(el, COMFORTING), clear: readChecked(el, COMFORTING), late: el.dataset.lateText,
      oldest: readTime((el.dataset.oldest || "").replace(/Z$/, "+00:00")),
      limit: readLimit(el.dataset.limitSeconds || ""),
    };
  }

  // {at, text}, or null for a time that cannot be read. Date.parse takes February 30 as March 2.
  function readTime(given) {
    const parts = BUILT.exec(given);
    if (parts === null) return null;
    const at = Date.parse(given), day = Date.parse(parts[1] + "T00:00:00Z");
    if (Number.isNaN(at) || Number.isNaN(day) || new Date(day).toISOString().slice(0, 10) !== parts[1]) return null;
    return { at, text: parts[1] + " " + parts[2] + " (UTC" + parts[3] + ")" };
  }

  function readLimit(given) {
    return /^[1-9][0-9]*$/.test(given) ? Number(given) : null;
  }

  function readInterval(given) {
    const n = /^[0-9]+$/.test(given) ? Number(given) : 0;
    return n >= 1 && n <= LONGEST_INTERVAL ? n : null;
  }

  // {kind, reason, banner} for what stops the page from trusting its age, or null.
  function findDoubt(age) {
    if (builtAt === null || interval === null) {
      return {
        kind: "unreadable", reason: "page is stale",
        banner: ["this page is stale: its build time or refresh interval cannot be read; the refresh job may have stopped"],
      };
    }
    if (age > 2 * interval * MINUTE) {
      return {
        kind: "stale", reason: "page is stale",
        banner: ["this page is stale: built " + builtAt.text + ", ", minutes, " minutes ago; the refresh job may have stopped"],
      };
    }
    if (age < -BEHIND) {
      return {
        kind: "behind", reason: "device clock is behind",
        banner: ["this page's age cannot be checked: this device's clock is behind the time the page was built"],
      };
    }
    return null;
  }

  function write(el, text) {
    if (el.textContent !== text) el.textContent = text;
  }

  function show(el, state, text) {
    if (el.dataset.state !== state) el.dataset.state = state;
    write(el, text);
  }

  // Whether a snapshot is no longer current by this device's clock, or its age cannot be read. A clock that is as far
  // behind cannot tell.
  function snapshotsInDoubt() {
    return list.oldest === null || list.limit === null
      || Math.abs(Date.now() - list.oldest.at) > list.limit * SECOND;
  }

  // `reason` is why the page cannot trust its own age, or null.
  function checkList(reason) {
    const late = snapshotsInDoubt(), { el, built, clear } = list;
    if (built.state === "needs") {
      if (reason === null && !late) show(el, built.state, built.text);
      else show(el, "needs-unconfirmed", built.text + "; cannot confirm the list is complete");
    } else if (built.state === "unchecked") {
      if (reason !== null) show(el, "cannot-confirm", "cannot confirm: " + reason);
      else if (clear === null || !list.late) show(el, "cannot-confirm", "cannot confirm: " + DAMAGED);
      else if (late) show(el, "cannot-confirm", list.late);
      else show(el, clear.state, clear.text);
    }
  }

  function check() {
    const age = builtAt === null ? 0 : Date.now() - builtAt.at;
    const doubt = findDoubt(age);
    const kind = doubt === null ? "" : doubt.kind;
    if (kind === "stale") write(minutes, String(Math.floor(age / MINUTE)));
    if (kind !== shown) {
      banner.replaceChildren(...(doubt === null ? [] : doubt.banner));
      shown = kind;
    }
    if (list !== null) checkList(doubt === null ? null : doubt.reason);
    if (reasons === null) return;  // the fallback page's headline says why it is there
    if (!KNOWN.includes(built.state)) return;  // a state this script does not know is never improved
    const reason = doubt !== null ? doubt.reason : built.state === "unchecked" && clear === null ? DAMAGED : null;
    if (reason === null && built.state === "unchecked") {
      show(headline, clear.state, clear.text);
    } else if (reason === null || built.state === "fires-unconfirmed") {
      show(headline, built.state, built.text);
    } else if (built.state === "fires") {
      show(headline, "fires-unconfirmed", built.text + "; cannot confirm the list is complete");
    } else {
      show(headline, "cannot-confirm", "cannot confirm: " + reason);
    }
    if (reason === null) {
      reasonItem.remove();
    } else {
      write(reasonItem, reason);
      if (reasons.firstChild !== reasonItem) reasons.prepend(reasonItem);
    }
  }

  // Which of the Do list's parts are open, by id, goes with this page's own history entry, so a reload keeps them open.
  const parts = [...document.querySelectorAll("details[id]")];

  function keepOpen() {
    if (parts.length > 0) history.replaceState({ open: parts.filter((one) => one.open).map((one) => one.id) }, "");
  }

  function openAgain() {
    const open = history.state !== null && typeof history.state === "object" ? history.state.open : null;
    for (const one of parts) {
      if (Array.isArray(open) && open.includes(one.id)) one.open = true;
      one.addEventListener("toggle", keepOpen);
    }
  }

  // A redirect is not followed: a sign-in page's answer is not this page's. After any other answer, or none, the
  // page stays as it is, so a wall screen never lands on an error page.
  function ask() {
    fetch(location.href, { method: "HEAD", cache: "no-store", redirect: "manual" }).then(
      (answer) => {
        if (!answer.ok) return;
        keepOpen();
        location.reload();
      }, () => {});
  }

  check();
  openAgain();
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) check();
  });
  setInterval(check, list === null ? MINUTE : SECOND);
  setInterval(ask, (interval === null ? DEFAULT_INTERVAL : interval) * MINUTE);
})();
