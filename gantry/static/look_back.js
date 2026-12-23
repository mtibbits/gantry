"use strict";
// The look-back page's own script (#299): pointing at a bar, or reaching it with the keyboard, shows a
// copy of its row of the table in a box. It reads no data, builds no markup and sets no class from a
// record, and the page is whole without it. Every listener is on document.
(function () {
  const time = document.getElementById("time");
  const table = document.getElementById("issues");
  const box = document.getElementById("detail");
  if (time === null || table === null || box === null) return;
  const [head, body] = ["thead", "tbody"].map((part) => box.querySelector(part));
  let marked = null;

  const hide = () => {
    box.classList.add("gone");
    if (marked !== null) marked.classList.remove("marked");
    marked = null;
  };
  const show = (bar) => {
    const item = bar.getAttribute("data-item");
    const row = Array.from(table.querySelectorAll("tbody tr")).find((one) => one.getAttribute("data-item") === item);
    if (row === undefined) return;
    if (row !== marked) {
      hide();
      body.replaceChildren(row.cloneNode(true));
      row.classList.add("marked");
      marked = row;
      box.classList.remove("gone");
    }
    // In the half of the window that the bar is not in, so the box never covers it.
    const at = bar.getBoundingClientRect();
    box.classList.toggle("top", at.top + at.height / 2 > window.innerHeight / 2);
  };
  const reach = (event) => {
    const target = event.target instanceof Element ? event.target : null;
    const bar = target === null ? null : target.closest("a.bar");
    if (bar !== null) show(bar);
    // Elsewhere in the timeline, or in the box, the row stays: nothing flickers between two bars.
    else if (target === null || !(time.contains(target) || box.contains(target))) hide();
  };

  head.replaceChildren(table.querySelector("thead tr").cloneNode(true));
  document.getElementById("hint").classList.remove("gone");
  document.addEventListener("pointerover", reach);
  document.addEventListener("focusin", reach);
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") hide();
  });
})();
