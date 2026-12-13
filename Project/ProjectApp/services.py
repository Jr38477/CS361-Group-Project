from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction

from .models import Course, Enrollment, Section, StaffAssignment
from .roles import INSTRUCTOR, can_fill_staff_role, is_administrator, is_active_staff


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


DEFAULT_STUDENT_PASSWORD = "ChangeMe"


def get_visible_courses(user):
    """Return the courses a user may enroll students into.

    Administrators and superusers see every course; lecturers only see the
    courses they are assigned to as instructor.
    """
    if is_administrator(user):
        return Course.objects.all()
    return Course.objects.filter(
        pk__in=StaffAssignment.objects.filter(user=user).values("course"),
    )


def parse_student_data(raw_text):
    """Split pasted text into (line_number, raw_line) records.

    Blank and whitespace-only lines are ignored. Line numbers are 1-based so
    validation errors can point the instructor back at the exact paste line.
    """
    records = []
    for index, line in enumerate(raw_text.splitlines(), start=1):
        if not line.strip():
            continue
        records.append((index, line))
    return records


def validate_student_record(fields):
    """Validate one parsed student record.

    Expects exactly three comma-separated values and returns the trimmed,
    normalized (email, first_name, last_name) tuple or raises ValidationError.
    """
    if len(fields) != 3:
        raise ValidationError("Expected 3 comma-separated values: email, first name, last name.")
    email = fields[0].strip().lower()
    first_name = fields[1].strip()
    last_name = fields[2].strip()

    local, separator, domain = email.partition("@")
    if not separator or not local or not domain or "." not in domain:
        raise ValidationError("Email is missing or malformed.")
    if not first_name:
        raise ValidationError("First name is blank.")
    if not last_name:
        raise ValidationError("Last name is blank.")
    return email, first_name, last_name


def get_or_create_student(email, first_name, last_name):
    """Find an existing account by email or create a new student account.

    Returns (user, created). Existing accounts are returned untouched; new
    accounts are created with the student role and a default password.
    """
    User = get_user_model()
    user = User.objects.filter(email__iexact=email).first()
    if user is not None:
        return user, False
    user = User.objects.create_user(
        username=email,
        email=email,
        first_name=first_name,
        last_name=last_name,
        role=User.Role.STUDENT,
        password=DEFAULT_STUDENT_PASSWORD,
    )
    return user, True


def enroll_student(user, course, sections):
    """Link a student to a course and its sections without duplication.

    Re-running this for the same student/course updates the section list
    instead of creating a second enrollment or dropping existing sections.
    """
    enrollment, _ = Enrollment.objects.get_or_create(course=course, student=user)
    if sections:
        enrollment.sections.add(*sections)
    return enrollment


@transaction.atomic
def bulk_create_or_update_students(course, sections, records):
    """Process every valid record as a single transaction.

    Validation failures are collected per line so one bad record does not
    block the rest, but an unexpected database error rolls back the whole
    batch. Returns a summary dict with created/updated/enrollments/errors.
    """
    summary = {"created": 0, "updated": 0, "enrollments": 0, "errors": []}
    for line_number, raw_line in records:
        try:
            email, first_name, last_name = validate_student_record(raw_line.split(","))
            user, was_created = get_or_create_student(email, first_name, last_name)
            enroll_student(user, course, sections)
        except ValidationError as error:
            summary["errors"].append(f"Line {line_number}: {error.messages[0]}")
            continue
        summary["enrollments"] += 1
        if was_created:
            summary["created"] += 1
        else:
            summary["updated"] += 1
    return summary
