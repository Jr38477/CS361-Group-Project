"""Unit tests for the PB-16 batch add/update student accounts design.

These tests codify the low-level design in PB-16-lld.md before the
implementation exists, covering the service helpers, the batch form, and
the Enrollment.sections model relation.
"""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import DatabaseError
from django.test import SimpleTestCase, TestCase

from ... import services
from ...forms import BatchStudentForm
from ...models import Course, Enrollment, Section, StaffAssignment
from ...roles import INSTRUCTOR


def make_course(number="361", code="COMPSCI"):
    return Course.objects.create(course_type=code, course_number=number, course_name=f"Course {number}")


def make_section(course, number="801"):
    return Section.objects.create(
        course=course,
        section_number=number,
        section_type=Section.Type.LAB,
        start_time="11:30",
        end_time="13:15",
    )


class VisibleCoursesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.admin = User.objects.create_user(username="admin", email="admin@example.test", role=User.Role.ADMIN)
        cls.lecturer = User.objects.create_user(
            username="lecturer", email="lecturer@example.test", role=User.Role.LECTURER,
        )
        cls.course1 = make_course("361")
        cls.course2 = make_course("101", "MATH")
        StaffAssignment.objects.create(course=cls.course1, user=cls.lecturer, role=INSTRUCTOR)

    def test_admin_sees_every_course_in_the_program(self):
        self.assertEqual(
            set(services.get_visible_courses(self.admin)),
            {self.course1, self.course2},
        )

    def test_superuser_is_treated_as_an_administrator(self):
        superuser = get_user_model().objects.create_superuser(username="root", email="root@example.test")
        self.assertEqual(
            set(services.get_visible_courses(superuser)),
            {self.course1, self.course2},
        )

    def test_lecturer_only_sees_courses_they_are_assigned_to(self):
        self.assertEqual(set(services.get_visible_courses(self.lecturer)), {self.course1})

    def test_lecturer_with_no_assignments_sees_no_courses(self):
        lecturer = get_user_model().objects.create_user(
            username="new-lecturer", email="new-lecturer@example.test", role=get_user_model().Role.LECTURER,
        )
        self.assertFalse(services.get_visible_courses(lecturer).exists())


class ParseStudentDataTests(SimpleTestCase):
    def test_returns_one_based_line_numbers_and_skips_blank_lines(self):
        records = services.parse_student_data("ada@example.com, Ada, Lovelace\n\n   \nalan@example.com, Alan, Turing\n")
        self.assertEqual(
            records,
            [
                (1, "ada@example.com, Ada, Lovelace"),
                (4, "alan@example.com, Alan, Turing"),
            ],
        )

    def test_empty_or_whitespace_only_text_produces_no_records(self):
        self.assertEqual(services.parse_student_data(""), [])
        self.assertEqual(services.parse_student_data("\n  \n\t\n"), [])


class ValidateStudentRecordTests(SimpleTestCase):
    def test_valid_record_is_trimmed_and_email_lowercased(self):
        email, first, last = services.validate_student_record(["  Ada@Example.COM ", " Ada ", " Lovelace "])
        self.assertEqual((email, first, last), ("ada@example.com", "Ada", "Lovelace"))

    def test_wrong_field_count_is_rejected(self):
        for fields in (["ada@example.com, Ada Lovelace"], ["a@example.com", "Ada"], ["a@example.com", "Ada", "L", "X"]):
            with self.subTest(fields=fields):
                with self.assertRaises(ValidationError):
                    services.validate_student_record(fields)

    def test_missing_or_malformed_email_is_rejected(self):
        for email in ("", "   ", "not-an-email", "ada@", "@example.com", "ada@example"):
            with self.subTest(email=email):
                with self.assertRaises(ValidationError) as caught:
                    services.validate_student_record([email, "Ada", "Lovelace"])
                self.assertIn("email", str(caught.exception).lower())

    def test_blank_first_or_last_name_is_rejected(self):
        for first, last in (("", "Lovelace"), ("   ", "Lovelace"), ("Ada", ""), ("Ada", "  ")):
            with self.subTest(first=first, last=last):
                with self.assertRaises(ValidationError):
                    services.validate_student_record(["ada@example.com", first, last])


class GetOrCreateStudentTests(TestCase):
    def test_new_account_is_created_with_default_password_and_student_role(self):
        user, created = services.get_or_create_student("new.student@example.com", "New", "Student")
        self.assertTrue(created)
        self.assertEqual(user.email, "new.student@example.com")
        self.assertEqual((user.first_name, user.last_name), ("New", "Student"))
        self.assertEqual(user.role, get_user_model().Role.STUDENT)
        self.assertTrue(user.check_password("ChangeMe"))

    def test_existing_account_is_returned_unchanged(self):
        existing = get_user_model().objects.create_user(
            username="old@example.com", email="old@example.com",
            first_name="Old", last_name="Name", password="original-password",
        )
        user, created = services.get_or_create_student("old@example.com", "Changed", "Different")
        self.assertFalse(created)
        self.assertEqual(user.pk, existing.pk)
        self.assertTrue(user.check_password("original-password"))
        self.assertEqual((user.first_name, user.last_name), ("Old", "Name"))

    def test_existing_account_lookup_is_case_insensitive(self):
        get_user_model().objects.create_user(
            username="old@example.com", email="old@example.com", password="original-password",
        )
        user, created = services.get_or_create_student("OLD@EXAMPLE.COM", "X", "Y")
        self.assertFalse(created)
        self.assertEqual(user.email, "old@example.com")


class EnrollStudentTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.student = User.objects.create_user(
            username="student@example.com", email="student@example.com", role=User.Role.STUDENT,
        )
        self.course = make_course()
        self.section1 = make_section(self.course, "801")
        self.section2 = make_section(self.course, "802")

    def test_enrollment_is_created_with_the_selected_sections(self):
        enrollment = services.enroll_student(self.student, self.course, [self.section1, self.section2])
        self.assertEqual(enrollment.course, self.course)
        self.assertEqual(enrollment.student, self.student)
        self.assertEqual(
            set(enrollment.sections.values_list("pk", flat=True)),
            {self.section1.pk, self.section2.pk},
        )

    def test_re_enrolling_does_not_duplicate_the_enrollment(self):
        first = services.enroll_student(self.student, self.course, [self.section1])
        second = services.enroll_student(self.student, self.course, [self.section1])
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(Enrollment.objects.filter(course=self.course, student=self.student).count(), 1)

    def test_existing_enrollment_gains_new_sections_without_losing_old_ones(self):
        services.enroll_student(self.student, self.course, [self.section1])
        enrollment = services.enroll_student(self.student, self.course, [self.section2])
        self.assertEqual(
            set(enrollment.sections.values_list("section_number", flat=True)),
            {"801", "802"},
        )


class BulkCreateOrUpdateStudentsTests(TestCase):
    def setUp(self):
        self.course = make_course()
        self.section = make_section(self.course, "801")
        self.records = [
            (1, "new1@example.com, New, One"),
            (2, "new2@example.com, New, Two"),
        ]

    def test_summary_counts_created_updated_and_enrolled(self):
        get_user_model().objects.create_user(
            username="existing@example.com", email="existing@example.com",
            password="original", role=get_user_model().Role.STUDENT,
        )
        records = self.records + [(3, "existing@example.com, Existing, Student")]
        summary = services.bulk_create_or_update_students(self.course, [self.section], records)
        self.assertEqual(summary["created"], 2)
        self.assertEqual(summary["updated"], 1)
        self.assertEqual(summary["enrollments"], 3)
        self.assertEqual(summary["errors"], [])
        self.assertEqual(get_user_model().objects.filter(role=get_user_model().Role.STUDENT).count(), 3)

    def test_invalid_lines_are_reported_by_line_number_without_blocking_valid_ones(self):
        records = [(1, "ada@example.com, Ada"), (2, "new@example.com, New, Student")]
        summary = services.bulk_create_or_update_students(self.course, [self.section], records)
        self.assertEqual(summary["created"], 1)
        self.assertEqual(summary["enrollments"], 1)
        self.assertEqual(len(summary["errors"]), 1)
        self.assertIn("Line 1", summary["errors"][0])
        self.assertFalse(get_user_model().objects.filter(email__iexact="ada@example.com").exists())

    def test_database_failure_rolls_back_everything(self):
        with patch.object(
            services, "enroll_student", side_effect=[None, DatabaseError("Simulated write failure")],
        ):
            with self.assertRaises(DatabaseError):
                services.bulk_create_or_update_students(self.course, [self.section], self.records)
        self.assertFalse(get_user_model().objects.filter(role=get_user_model().Role.STUDENT).exists())
        self.assertFalse(Enrollment.objects.exists())


class BatchStudentFormTests(TestCase):
    def setUp(self):
        self.course = make_course()
        self.other_course = make_course("101", "MATH")
        self.section1 = make_section(self.course, "801")
        self.section2 = make_section(self.course, "802")
        self.foreign_section = make_section(self.other_course, "801")

    def make_form(self, data):
        form = BatchStudentForm(data)
        form.fields["course"].queryset = Course.objects.all()
        form.fields["sections"].queryset = Section.objects.all()
        return form

    def valid_data(self, **overrides):
        return {
            "course": str(self.course.pk),
            "sections": [str(self.section1.pk), str(self.section2.pk)],
            "student_data": "ada@example.com, Ada, Lovelace\n",
            **overrides,
        }

    def test_valid_submission_is_cleaned(self):
        form = self.make_form(self.valid_data())
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["course"], self.course)
        self.assertEqual(
            {section.pk for section in form.cleaned_data["sections"]},
            {self.section1.pk, self.section2.pk},
        )

    def test_missing_course_is_rejected(self):
        form = self.make_form(self.valid_data(course=""))
        self.assertFalse(form.is_valid())
        self.assertIn("course", form.errors)

    def test_no_selected_sections_is_rejected(self):
        form = self.make_form(self.valid_data(sections=[]))
        self.assertFalse(form.is_valid())
        self.assertIn("sections", form.errors)

    def test_sections_from_a_different_course_are_rejected(self):
        form = self.make_form(self.valid_data(sections=[str(self.section1.pk), str(self.foreign_section.pk)]))
        self.assertFalse(form.is_valid())
        self.assertIn("sections", form.errors)


class EnrollmentSectionsFieldTests(SimpleTestCase):
    def test_enrollment_has_a_sections_relation_to_section(self):
        field = Enrollment._meta.get_field("sections")
        self.assertEqual(field.related_model, Section)
        self.assertEqual(field.remote_field.related_name, "enrolled_students")
        self.assertTrue(field.blank)