const sectionFormset = document.querySelector('#section-formset');
const addSection = sectionFormset.querySelector('[name="add_section"]');
const totalForms = sectionFormset.querySelector('[name="sections-TOTAL_FORMS"]');
const maxForms = sectionFormset.querySelector('[name="sections-MAX_NUM_FORMS"]');
const sectionRows = sectionFormset.querySelector('.section-rows');
const sectionTemplate = sectionFormset.querySelector('template');

addSection.type = 'button';
addSection.disabled = Number(totalForms.value) >= Number(maxForms.value);
addSection.addEventListener('click', () => {
  const index = Number(totalForms.value);
  const row = sectionTemplate.content.cloneNode(true);
  row.querySelector('legend').textContent = `Section ${index + 1}`;
  row.querySelectorAll('[name], [id], [for], [aria-describedby]').forEach((element) => {
    for (const attribute of ['name', 'id', 'for', 'aria-describedby']) {
      if (element.hasAttribute(attribute)) {
        element.setAttribute(attribute, element.getAttribute(attribute).replaceAll('__prefix__', index));
      }
    }
  });
  sectionRows.appendChild(row);
  totalForms.value = index + 1;
  addSection.disabled = Number(totalForms.value) >= Number(maxForms.value);
  sectionRows.lastElementChild.querySelector('input').focus();
});
