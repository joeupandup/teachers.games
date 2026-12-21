// The static form works without this enhancement. Never parse activity text as markup.
(() => {
  const form = document.querySelector('#paper-editor form');
  if (!form) return;
  const fields = form.elements;
  const preview = form.querySelector('.pw-preview');
  const readout = Object.fromEntries(Array.from(preview.querySelectorAll('[data-pw-value]'),
    node => [node.dataset.pwValue, node]));
  const fallback = readout.title.textContent;
  const licence = document.getElementById('pw-licence-summary');

  function update() {
    readout.title.textContent = fields.title.value.trim() || fallback;
    readout.activity_format.textContent = fields.activity_format.selectedOptions[0]?.textContent || '';
    readout.summary.textContent = fields.summary.value.trim() || fields.learning_objective.value.trim();
    readout.summary.hidden = !readout.summary.textContent;
    for (const name of ['duration_minutes', 'students']) {
      readout[name].textContent = fields[name].value.trim();
      readout[name].parentElement.hidden = !readout[name].textContent;
    }
    readout.students.parentElement.parentElement.hidden =
      !readout.students.textContent && !readout.duration_minutes.textContent;
    licence.textContent = fields.licence_id.selectedOptions[0]?.dataset.summary || '';
    licence.hidden = !licence.textContent;
  }
  form.addEventListener('input', update);
  window.addEventListener('pageshow', update);
  update();
  preview.hidden = false;
})();
