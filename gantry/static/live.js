"use strict";
// The lane board that `gantry serve` sends (#290). While the page is visible and no text is selected, it asks its own
// address every 30 seconds and loads itself again when that answers. A page saved to a file does nothing.
(function () {
  const EVERY = 30 * 1000;
  if (document.querySelector("#live[data-live]") === null || !/^https?:$/.test(location.protocol)) return;

  const details = Array.from(document.querySelectorAll("details[id]"));
  const frame = document.querySelector(".frame");  // a board with no lane has none

  // What the reader opened, and how far the board is scrolled sideways. The browser itself keeps the page's own
  // scroll position over a reload.
  function save() {
    const open = details.filter((one) => one.open).map((one) => one.id);
    history.replaceState({ open: open, left: frame === null ? 0 : frame.scrollLeft }, "");
  }

  function restore(kept) {
    if (kept === null || !Array.isArray(kept.open) || !Number.isFinite(kept.left)) return;
    details.forEach((one) => { one.open = kept.open.includes(one.id); });
    if (frame !== null) frame.scrollLeft = kept.left;
  }

  function unattended() {
    const selection = getSelection();
    return !document.hidden && (selection === null || selection.isCollapsed);
  }

  let timer = null;
  let asked = Date.now();  // the page is as new as an answer
  let waiting = false;

  // A redirect is not followed: a sign-in page's answer is not this page's. After any other answer, or none, the
  // page stays as it is and asks again next time.
  function ask() {
    clearTimeout(timer);
    timer = setTimeout(ask, EVERY);
    if (waiting || !unattended()) return;
    waiting = true;
    asked = Date.now();
    fetch(location.href, { method: "HEAD", cache: "no-store", redirect: "manual" }).then((answer) => {
      waiting = false;
      if (answer.ok && unattended()) {
        save();
        location.reload();
      }
    }, () => { waiting = false; });
  }

  restore(history.state);
  document.addEventListener("toggle", save, true);  // it does not bubble
  document.addEventListener("visibilitychange", () => {
    // Either way: a device's clock can be set back.
    if (!document.hidden && Math.abs(Date.now() - asked) >= EVERY) ask();
  });
  timer = setTimeout(ask, EVERY);
}());
