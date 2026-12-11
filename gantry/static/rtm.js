"use strict";
// The traceability matrix's own script (#73): it only shows or hides. At load
// it shows the controls, which the page writes hidden, so a page with scripts
// off shows every row. It reads no data, creates no element, sets no
// innerHTML and sets no class from a record: it toggles "gone" on sections and
// rows, sets aria-pressed and rewrites each count's text. A site name is only
// ever compared with an attribute, never used as a key.
(function () {
  const all = (selector) => Array.from(document.querySelectorAll(selector));
  const chosen = { site: "", req: "all", leaf: "all" };
  const inSite = (el) => chosen.site === "" || el.getAttribute("data-site") === chosen.site;
  const reqMatch = (row, value) => {
    if (value === "all") return true;
    if (value === "unserved") return row.classList.contains("unserved");
    return row.getAttribute("data-state") === value;
  };
  const leafMatch = (row, value) => value === "all" || (value === "untraced" && row.classList.contains("untraced"));
  const groups = [
    { control: "req-filter", key: "req", rows: "section[data-site] tr[data-site]", match: reqMatch },
    { control: "leaf-filter", key: "leaf", rows: "table.leaf-table tr[data-site]", match: leafMatch },
  ];
  const update = () => {
    // A state filter never hides a section, its heading or its line: only the site does.
    all("section[data-site]").forEach((section) => section.classList.toggle("gone", !inSite(section)));
    groups.forEach((group) => {
      const groupRows = all(group.rows);
      groupRows.forEach((row) => {
        row.classList.toggle("gone", !(inSite(row) && group.match(row, chosen[group.key])));
      });
      const rows = groupRows.filter(inSite);
      all('button[data-control="' + group.control + '"]').forEach((button) => {
        const value = button.getAttribute("data-value");
        button.setAttribute("aria-pressed", String(value === chosen[group.key]));
        const count = button.querySelector("span.count");
        if (count !== null && !button.disabled) {
          count.textContent = String(rows.filter((row) => group.match(row, value)).length);
        }
      });
    });
  };
  // The site comes from the select itself, at load and on pageshow: a browser going Back
  // restores the select's choice, and no change event says so.
  const fromSelect = () => {
    const select = document.querySelector('select[data-control="site"]');
    chosen.site = select === null ? "" : select.value;
    update();
  };
  all("[data-control]").forEach((el) => el.classList.remove("gone"));
  fromSelect();
  window.addEventListener("pageshow", fromSelect);
  document.addEventListener("click", (event) => {
    const button = event.target instanceof Element ? event.target.closest("button[data-control]") : null;
    if (button === null || button.disabled) return;
    const group = groups.find((g) => g.control === button.getAttribute("data-control"));
    if (group === undefined) return;
    chosen[group.key] = button.getAttribute("data-value");
    update();
  });
  document.addEventListener("change", (event) => {
    const select = event.target;
    if (!(select instanceof HTMLSelectElement) || select.getAttribute("data-control") !== "site") return;
    fromSelect();
  });
})();
