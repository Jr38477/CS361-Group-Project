from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction

from .models import Course, Section, StaffAssignment
from .roles import INSTRUCTOR, can_fill_staff_role, is_active_staff


def _save_section(course, values, staff):
    if staff is None or not is_active_staff(staff):
        raise ValidationError({"staff": "The selected staff account is no longer available."})
    section = Section(course=course, **(values | {"staff": staff}))
    section.full_clean()
    section.save()
    return section


@transaction.atomic
def create_course(*, course_type, course_number, course_name, lecturer, sections):
    """Create the course, lecturer assignment, and any sections as one transaction."""
    if not course_type.strip():
        raise ValidationError({"course_type": "A subject code is required."})
    staff_ids = {lecturer.pk, *(values["staff"].pk for values in sections)}
    current_users = {
        user.pk: user for user in
        get_user_model().objects.select_for_update().filter(pk__in=staff_ids).order_by("pk")
    }
    current_lecturer = current_users.get(lecturer.pk)
    if current_lecturer is None or not can_fill_staff_role(current_lecturer, INSTRUCTOR):
        raise ValidationError({"lecturer": "The selected lecturer is no longer available."})

    course = Course(course_type=course_type, course_number=course_number, course_name=course_name)
    course.full_clean()
    course.save()
    StaffAssignment.objects.create(course=course, user=current_lecturer, role=INSTRUCTOR)
    for values in sections:
        _save_section(course, values, current_users.get(values["staff"].pk))
    return course


@transaction.atomic
def add_section(*, course_id, values):
    """Add a section to an existing course, rechecking the selected staff account."""
    course = Course.objects.select_for_update().get(pk=course_id)
    staff = get_user_model().objects.select_for_update().filter(pk=values["staff"].pk).first()
    return _save_section(course, values, staff)


@transaction.atomic
def delete_course(course_id):
    """Cascade only from the selected course, preserving all user accounts."""
    course = Course.objects.select_for_update().get(pk=course_id)
    course.delete()
