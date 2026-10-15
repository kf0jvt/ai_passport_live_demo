// Client-side filtering for list pages: a text box and an optional status dropdown.
// Rows opt in with data-search (all searchable text) and data-status.
document.addEventListener("DOMContentLoaded", function () {
  var box = document.getElementById("filter-text");
  var status = document.getElementById("filter-status");
  var rows = document.querySelectorAll("table.filterable tbody tr");
  if (!rows.length) { return; }

  function apply() {
    var text = box ? box.value.toLowerCase() : "";
    var want = status ? status.value : "";
    rows.forEach(function (row) {
      var okText = row.dataset.search.indexOf(text) !== -1;
      var okStatus = !want || row.dataset.status === want;
      row.hidden = !(okText && okStatus);
    });
  }
  if (box) { box.addEventListener("input", apply); }
  if (status) { status.addEventListener("change", apply); }
});
