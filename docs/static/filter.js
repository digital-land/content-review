document.querySelectorAll('[data-filter]').forEach(function (box) {
  var table = document.querySelector(box.dataset.filter);
  var only = document.querySelector(box.dataset.only || 'none');
  function run() {
    var q = box.value.toLowerCase();
    table.querySelectorAll('tbody tr').forEach(function (tr) {
      var hit = tr.textContent.toLowerCase().indexOf(q) > -1;
      if (only && only.checked && !tr.hasAttribute('data-flag')) hit = false;
      tr.hidden = !hit;
    });
  }
  box.addEventListener('input', run);
  if (only) only.addEventListener('change', run);
});
