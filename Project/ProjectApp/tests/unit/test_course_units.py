"""Direct tests of course validation and persistence without HTTP requests."""

from datetime import time

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase

from ... import services
from ...forms import SectionForm
from ...models import Availability, Course, Section, StaffAssignment
from ...roles import INSTRUCTOR, is_administrator


class CourseValidationTests(SimpleTestCase):
    def test_course_model_trims_number_and_name(self):
        course = Course(course_number="  CS361 ", course_name=" Software Engineering ")
        course.clean()
        self.assertEqual(course.course_number, "CS361")
        self.assertEqual(course.course_name, "Software Engineering")

    def test_course_model_reports_both_whitespace_only_fields(self):
        course = Course(course_number="  ", course_name="\t")
        with self.assertRaises(ValidationError) as caught:
            course.clean()
        self.assertEqual(set(caught.exception.message_dict), {"course_number", "course_name"})


class SectionValidationTests(TestCase):
    def test_form_coerces_times_and_trims_section_number(self):
        User = get_user_model()
        ta = User.objects.create_user(username="ta", email="ta@example.test", role=User.Role.TA)
        form = SectionForm({
            "section_number": " 801 ", "section_type": "lab",
            "start_time": "11:30", "end_time": "13:15", "staff": ta.pk,
        })
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["section_number"], "801")
        self.assertEqual(form.cleaned_data["start_time"], time(11, 30))
        self.assertEqual(form.cleaned_data["end_time"], time(13, 15))

    def test_section_model_rejects_invalid_time_range_without_the_form(self):
        section = Section(section_number="801", start_time=time(10), end_time=time(10))
        with self.assertRaises(ValidationError) as caught:
            section.clean()
        self.assertIn("end_time", caught.exception.message_dict)

    def test_model_keeps_section_when_staff_account_is_deleted(self):
        User = get_user_model()
        ta = User.objects.create_user(username="ta", email="ta@example.test", role=User.Role.TA)
        course = Course.objects.create(course_number="361", course_name="Software Engineering", course_type="COMPSCI")
        section = Section.objects.create(
            course=course, section_number="801", section_type=Section.Type.LAB,
            start_time=time(11, 30), end_time=time(13, 15), staff=ta,
        )
        ta.delete()
        section.refresh_from_db()
        self.assertIsNone(section.staff)
        self.assertEqual(section.course, course)


class CourseServiceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.lecturer = User.objects.create_user(username="lecturer", email="lecturer@example.test", role=User.Role.LECTURER)
        cls.ta = User.objects.create_user(username="ta", email="ta@example.test", role=User.Role.TA)

    def sections(self):
        return [{
            "section_number": "801", "section_type": Section.Type.LAB,
            "start_time": time(11, 30), "end_time": time(13, 15), "staff": self.ta,
        }]

    def create(self, sections):
        return services.create_course(
            course_type=" compsci ", course_number="361", course_name="Software Engineering",
            lecturer=self.lecturer, sections=sections,
        )

    def assert_no_course_records(self):
        for model in (Course, Section, StaffAssignment, Availability):
            self.assertFalse(model.objects.exists())

    def test_course_service_creates_course_with_lecturer_even_without_sections(self):
        course = self.create([])
        self.assertEqual(course.code, "COMPSCI 361")
        self.assertEqual(course.staff_assignments.get(role=INSTRUCTOR).user, self.lecturer)
        self.assertFalse(course.sections.exists())

    def test_course_service_rechecks_lecturer_role(self):
        get_user_model().objects.filter(pk=self.lecturer.pk).update(role=get_user_model().Role.TA)
        with self.assertRaisesMessage(ValidationError, "lecturer is no longer available"):
            self.create(self.sections())
        self.assert_no_course_records()

    def test_course_service_rolls_back_if_section_staff_becomes_inactive(self):
        get_user_model().objects.filter(pk=self.ta.pk).update(is_active=False)
        with self.assertRaisesMessage(ValidationError, "staff account is no longer available"):
            self.create(self.sections())
        self.assert_no_course_records()

    def test_course_service_rolls_back_if_a_later_section_fails(self):
        sections = self.sections()
        sections.append(sections[0] | {"section_number": "802", "end_time": time(10)})
        with self.assertRaisesMessage(ValidationError, "End time must be later"):
            self.create(sections)
        self.assert_no_course_records()

    def test_add_section_rechecks_that_its_staff_account_still_exists(self):
        course = self.create([])
        values = self.sections()[0]
        get_user_model().objects.filter(pk=self.ta.pk).delete()
        with self.assertRaisesMessage(ValidationError, "staff account is no longer available"):
            services.add_section(course_id=course.pk, values=values)
        self.assertFalse(course.sections.exists())

    def test_delete_service_reports_a_missing_course(self):
        with self.assertRaises(Course.DoesNotExist):
            services.delete_course(123)
        self.assert_no_course_records()


class AdministratorRuleTests(TestCase):
    def test_active_admin_role_allows_access_but_staff_flag_alone_does_not(self):
        User = get_user_model()
        user = User.objects.create_user(username="staff@example.test", is_staff=True)
        self.assertFalse(is_administrator(user))
        user.role = User.Role.ADMIN
        self.assertTrue(is_administrator(user))
        user.is_active = False
        self.assertFalse(is_administrator(user))

    def test_anonymous_user_is_not_an_administrator(self):
        self.assertFalse(is_administrator(AnonymousUser()))
