// Show only the sections belonging to the selected course.
const courseSelect = document.querySelector('select[name="course"]');
const sectionsSelect = document.querySelector('select[name="sections"]');
const sectionCourses = JSON.parse(document.getElementById('section-course-map').textContent);

function applyCourseFilter() {
  const courseId = courseSelect.value;
  for (const option of sectionsSelect.options) {
    const matches = Boolean(courseId) && option.dataset.course === courseId;
    option.hidden = !matches;
    option.disabled = !matches;
    if (!matches) {
      option.selected = false;
    }
  }
}

for (const option of sectionsSelect.options) {
  option.dataset.course = String(sectionCourses[option.value] ?? '');
}
courseSelect.addEventListener('change', applyCourseFilter);
applyCourseFilter();