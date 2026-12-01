// Espace gérant : petits ajustements de formulaires (fonctionne aussi sans JavaScript).
(function () {
  "use strict";

  // Grille des horaires : grise les heures des jours fermés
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

  // Coiffeur : la grille n'apparaît que pour des horaires personnalisés
  const custom = document.querySelector('[data-custom-hours] input[name="custom_hours"]');
  const grid = document.querySelector("[data-hours-grid]");
  if (custom && grid) {
    const sync = function () { grid.hidden = !custom.checked; };
    custom.addEventListener("change", sync);
    sync();
  }

  // Absence : heures masquées si « toute la journée » ; une ouverture exceptionnelle a toujours des heures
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
