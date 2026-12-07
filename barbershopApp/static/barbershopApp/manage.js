(function () {
  "use strict";

  document.querySelectorAll(".hours-row").forEach(function (row) {
    const box = row.querySelector('input[type="checkbox"]');
    const times = row.querySelectorAll('input[type="time"]');
    function sync() {
      times.forEach(function (t) { t.disabled = !box.checked; });
      row.classList.toggle("is-closed", !box.checked);
    }
    box.addEventListener("change", sync);
    sync();
  });

  const custom = document.querySelector('[data-custom-hours] input[name="custom_hours"]');
  const grid = document.querySelector("[data-hours-grid]");
  if (custom && grid) {
    const sync = function () { grid.hidden = !custom.checked; };
    custom.addEventListener("change", sync);
    sync();
  }

  const absence = document.querySelector("[data-absence-form]");
  if (absence) {
    const kind = absence.querySelector('[name="kind"]');
    const allDay = absence.querySelector('[name="all_day"]');
    const allDayRow = absence.querySelector("[data-all-day]");
    const times = absence.querySelector("[data-times]");
    const sync = function () {
      const open = kind.value === "open";
      allDayRow.hidden = open;
      times.hidden = !open && allDay.checked;
    };
    kind.addEventListener("change", sync);
    allDay.addEventListener("change", sync);
    sync();
  }
})();
