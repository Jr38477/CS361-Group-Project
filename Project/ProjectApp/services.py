import secrets

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.db.models import Prefetch, Q

from .access import taught_courses
from .models import Course, Enrollment, Section, StaffAssignment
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


# ---------------------------------------------------------------------------
# PB-17: instructor edits students
# ---------------------------------------------------------------------------

MSG_NAME_REQUIRED = "{label} is required."
MSG_NAME_TOO_LONG = "{label} can be at most 150 characters."
MSG_EMAIL_REQUIRED = "Email is required."
MSG_EMAIL_INVALID = "Enter a valid email address."
MSG_EMAIL_TAKEN = "Another account already uses this email."
MSG_CONFIRM_RESET = "Check the box to confirm the password reset."
MSG_NOT_YOUR_STUDENT = "You can only manage students in the courses you teach."
MSG_STUDENT_UPDATED = "Student account updated."
MSG_PASSWORD_SHOWN_ONCE = "Give this password to the student privately. It will not be shown again."

NAME_MAX_LENGTH = 150
EMAIL_MAX_LENGTH = 254
PASSWORD_LENGTH = 16
PASSWORD_TRIES = 5
# Letters and digits without look-alikes (0/O, 1/l/I), so the student can type it.
PASSWORD_ALPHABET = "".join(
    c for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789" if c not in "0O1lI"
)


def normalize_legal_name(value, label):
    """Trim a first or last name and collapse inner spaces; it must not be blank or too long."""
    name = " ".join((value or "").split())
    if not name:
        raise ValidationError(MSG_NAME_REQUIRED.format(label=label))
    if len(name) > NAME_MAX_LENGTH:
        raise ValidationError(MSG_NAME_TOO_LONG.format(label=label))
    return name


def normalize_email(value):
    """Trim and lowercase an email and check its format."""
    email = (value or "").strip().lower()
    if not email:
        raise ValidationError(MSG_EMAIL_REQUIRED)
    if len(email) > EMAIL_MAX_LENGTH:
        raise ValidationError(MSG_EMAIL_INVALID)
    try:
        validate_email(email)
    except ValidationError:
        raise ValidationError(MSG_EMAIL_INVALID) from None
    return email


def validate_reset_confirmed(confirm):
    if not confirm:
        raise ValidationError(MSG_CONFIRM_RESET)


def generate_password(student):
    """A random password that passes the project's password validators for this student."""
    for _ in range(PASSWORD_TRIES):
        password = "".join(secrets.choice(PASSWORD_ALPHABET) for _ in range(PASSWORD_LENGTH))
        try:
            validate_password(password, student)
        except ValidationError:
            continue
        return password
    raise RuntimeError("Could not generate a valid password.")


def _student_ids_in(courses):
    return Enrollment.objects.filter(course__in=courses).values("student")


def own_course_students(instructor, course=None):
    """Students enrolled in the instructor's courses (or one of them), each once.

    Each student gets `taught_enrollments`: their enrollments in those courses, with the course.
    """
    courses = taught_courses(instructor)
    if course is not None:
        courses = courses.filter(pk=course.pk)
    User = get_user_model()
    return (
        User.objects.filter(role=User.Role.STUDENT, pk__in=_student_ids_in(courses))
        .order_by("last_name", "first_name", "email")
        .prefetch_related(
            Prefetch(
                "course_enrollments",
                queryset=Enrollment.objects.filter(course__in=taught_courses(instructor))
                .select_related("course")
                .order_by("course__course_type", "course__course_number"),
                to_attr="taught_enrollments",
            )
        )
    )


def get_own_course_student(instructor, student_id, lock=False):
    """The student, only if enrolled in a course the instructor teaches.

    A missing student is refused the same way, so the page does not reveal which accounts exist.
    """
    User = get_user_model()
    rows = User.objects.filter(
        pk=student_id, role=User.Role.STUDENT, pk__in=_student_ids_in(taught_courses(instructor)),
    )
    if lock:
        rows = rows.select_for_update()
    student = rows.first()
    if student is None:
        raise PermissionDenied(MSG_NOT_YOUR_STUDENT)
    return student


def email_in_use(email, exclude):
    """True if another account uses this email as its email or username (ignoring case)."""
    return (
        get_user_model().objects.exclude(pk=exclude.pk)
        .filter(Q(email__iexact=email) | Q(username__iexact=email))
        .exists()
    )


def update_student(*, instructor, student_id, first_name, last_name, email):
    """Save a student's names and email (the username always follows the email)."""
    cleaned, errors = {}, {}
    for field, value, check in (
        ("first_name", first_name, lambda v: normalize_legal_name(v, "First name")),
        ("last_name", last_name, lambda v: normalize_legal_name(v, "Last name")),
        ("email", email, normalize_email),
    ):
        try:
            cleaned[field] = check(value)
        except ValidationError as error:
            errors[field] = error.messages
    if errors:
        raise ValidationError(errors)

    with transaction.atomic():
        student = get_own_course_student(instructor, student_id, lock=True)
        if email_in_use(cleaned["email"], exclude=student):
            raise ValidationError({"email": MSG_EMAIL_TAKEN})
        student.first_name = cleaned["first_name"]
        student.last_name = cleaned["last_name"]
        student.email = student.username = cleaned["email"]
        try:
            with transaction.atomic():
                student.save(update_fields=["first_name", "last_name", "email", "username"])
        except IntegrityError:
            raise ValidationError({"email": MSG_EMAIL_TAKEN}) from None
    return student


def reset_student_password(*, instructor, student_id, confirm):
    """Give the student a new generated password and return it so it can be shown once.

    Changing the hash also logs the student out of any open session.
    """
    validate_reset_confirmed(confirm)
    with transaction.atomic():
        student = get_own_course_student(instructor, student_id, lock=True)
        password = generate_password(student)
        student.set_password(password)
        student.save(update_fields=["password"])
    return password
