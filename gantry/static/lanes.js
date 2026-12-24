/* The lane board's clock (#288). It writes the age of each snapshot, and shows the words for a lane whose
   snapshot got old while the page is open. Those words are in the page already: gantry/views/lanes.py wrote
   them, hidden. The sample has a fixed time, so nothing runs there. */
(function () {
  "use strict";
  var data = JSON.parse(document.getElementById("gantry-data").textContent);
  if (data.sample) { return; }

  // As age_words in gantry/views/lanes.py.
  function ageWords(seconds) {
    var units = [[86400, "days"], [3600, "hours"], [60, "minutes"]];
    for (var i = 0; i < units.length; i += 1) {
      if (seconds >= 2 * units[i][0]) { return Math.floor(seconds / units[i][0]) + " " + units[i][1]; }
    }
    return seconds + (seconds === 1 ? " second" : " seconds");
  }

  function show(root, selector, on) {
    root.querySelectorAll(selector).forEach(function (el) { el.classList.toggle("gone", !on); });
  }

  // Whether the machine's snapshot was current when the page was drawn and is not now; its line gets the age.
  function readMachine(machine, n) {
    if (machine.taken_at === null) { return false; }
    var age = (Date.now() - Date.parse(machine.taken_at)) / 1000;
    var late = (machine.kind === "current" || machine.kind === "in_part") && Math.abs(age) > data.limit;
    var text = ", just now";
    if (age < -data.limit) {
      text = ", after this device's time: check the clocks";
    } else if (age >= 1) {
      text = ", " + ageWords(Math.floor(age)) + " ago" + (late ? ", now old" : "");
    }
    var el = document.querySelector("#machine-" + n + " .age");
    if (el.textContent !== text) { el.textContent = text; }
    return late;
  }

  function update() {
    var late = new Set();
    data.machines.forEach(function (machine, n) { if (readMachine(machine, n)) { late.add(machine.name); } });
    data.lanes.forEach(function (lane, n) {
      var root = document.getElementById("lane-" + n), own = late.has(lane.machine);
      var gone = lane.rests_on.some(function (name) { return late.has(name); });
      show(root, ".now", !gone);
      show(root, ".late", gone);
      show(root, ".own-late", own);
      show(root, ".next", !gone && !own);
    });
  }

  update();
  setInterval(update, 1000);
  // A phone stops the timers of a page it does not show.
  document.addEventListener("visibilitychange", update);
  window.addEventListener("pageshow", update);
}());
