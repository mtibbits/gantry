"use strict";
// The daily page's own check (#330): how old the page is, by this device's clock, on load, every minute and when
// the page is shown. Once each refresh interval it asks its own address, and reloads when that answers.
// docs/daily-screen.md, "The page checks its age", states the rules and the words.
// Every check starts from what the build wrote, so a corrected clock clears what a wrong one caused, and what the
// build could not confirm stays so.
(function () {
  const MINUTE = 60000;
  const BEHIND = 5 * MINUTE;
  const DEFAULT_INTERVAL = 15, LONGEST_INTERVAL = 1440;  // in minutes, as gantry/config.py gives them
  const BUILT = /^([0-9]{4}-[0-9]{2}-[0-9]{2})T([0-9]{2}:[0-9]{2}):[0-9]{2}([+-][0-9]{2}:[0-9]{2})$/;

  const headline = document.querySelector("h1");
  const banner = document.getElementById("banner");
  const reasons = document.getElementById("reasons");  // null on the fallback page
  const built = { state: headline.dataset.state, text: headline.textContent };
  // A page saved from a browser holds the state of its last check.
  if (built.state === "none") built.state = "unchecked";
  const builtAt = readTime(document.body.dataset.builtAt || "");
  const interval = readInterval(document.body.dataset.intervalMinutes || "");
  const reasonItem = document.createElement("li");
  // Its own element, not live: the banner is read aloud when it appears, and not again each minute.
  const minutes = document.createElement("span");
  minutes.setAttribute("aria-live", "off");
  let shown = null;  // the kind of doubt the banner shows

  // {at, text}, or null for a time that cannot be read. Date.parse takes February 30 as March 2.
  function readTime(given) {
    const parts = BUILT.exec(given);
    if (parts === null) return null;
    const at = Date.parse(given), day = Date.parse(parts[1] + "T00:00:00Z");
    if (Number.isNaN(at) || Number.isNaN(day) || new Date(day).toISOString().slice(0, 10) !== parts[1]) return null;
    return { at, text: parts[1] + " " + parts[2] + " (UTC" + parts[3] + ")" };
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

  function showHeadline(state, text) {
    if (headline.dataset.state !== state) headline.dataset.state = state;
    write(headline, text);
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
    if (reasons === null) return;  // the fallback page's headline says why it is there
    if (built.state === "unchecked" || built.state === "cannot-confirm") {
      if (doubt !== null) showHeadline("cannot-confirm", "cannot confirm: " + doubt.reason);
      else if (built.state === "unchecked") showHeadline("none", "nothing on fire");
      else showHeadline(built.state, built.text);
    } else if (built.state === "fires") {
      if (doubt !== null) showHeadline("fires-unconfirmed", built.text + "; cannot confirm the list is complete");
      else showHeadline(built.state, built.text);
    } else if (built.state !== "fires-unconfirmed") {
      return;  // a state this script does not know is never improved
    }
    if (doubt === null) {
      reasonItem.remove();
    } else {
      write(reasonItem, doubt.reason);
      if (reasons.firstChild !== reasonItem) reasons.prepend(reasonItem);
    }
  }

  // A redirect is not followed: a sign-in page's answer is not this page's. After any other answer, or none, the
  // page stays as it is, so a wall screen never lands on an error page.
  function ask() {
    fetch(location.href, { method: "HEAD", cache: "no-store", redirect: "manual" }).then(
      (answer) => { if (answer.ok) location.reload(); }, () => {});
  }

  check();
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) check();
  });
  setInterval(check, MINUTE);
  setInterval(ask, (interval === null ? DEFAULT_INTERVAL : interval) * MINUTE);
})();
