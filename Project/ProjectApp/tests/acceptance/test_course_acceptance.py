"""Acceptance scenarios for administrator course creation and deletion."""

from datetime import date, time
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import DatabaseError, IntegrityError
from django.db.models.signals import post_delete
from django.test import Client, TestCase
from django.urls import reverse

from ... import services
from ...models import Availability, Course, Enrollment, OfficeHour, Reservation, Section, StaffAssignment


class CourseWorkflowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.admin = User.objects.create_user(
            username="admin@example.test", email="admin@example.test",
            password="test-admin-password", role=User.Role.ADMIN,
        )
        cls.instructor = User.objects.create_user(
            username="instructor@example.test", email="instructor@example.test",
            first_name="Ada", role=User.Role.LECTURER,
        )
        cls.ta1 = User.objects.create_user(
            username="ta1@example.test", email="ta1@example.test", first_name="Grace", role=User.Role.TA,
        )
        cls.ta2 = User.objects.create_user(
            username="ta2@example.test", email="ta2@example.test", first_name="Alan", role=User.Role.TA,
        )
        cls.student = User.objects.create_user(
            username="student@example.test", email="student@example.test", role=User.Role.STUDENT,
        )
        cls.create_url = reverse("courses:create")
        cls.list_url = reverse("courses:list")

    def setUp(self):
        self.client.force_login(self.admin)

    def payload(self, number="361"):
        return {
            "course_type": "COMPSCI",
            "course_number": number,
            "course_name": "Software Engineering",
            "lecturer": str(self.instructor.pk),
            "sections-TOTAL_FORMS": "1",
            "sections-INITIAL_FORMS": "0",
            **{f"sections-0-{field}": value for field, value in self.section_data().items()},
        }

    def section_data(self, **overrides):
        return {
            "section_number": "801", "section_type": "lab",
            "start_time": "11:30", "end_time": "13:15", "staff": str(self.ta1.pk),
            **overrides,
        }

    def create(self, number="361"):
        response = self.client.post(self.create_url, self.payload(number))
        self.assertEqual(response.status_code, 302)
        return Course.objects.get(course_type="COMPSCI", course_number=number)

    def related_fixture(self, course):
        assignment = course.staff_assignments.get(role="Instructor")
        Availability.objects.create(
            assignment=assignment, date=date(2026, 11, 23),
            start_time=time(10), end_time=time(11), location="EMS",
        )
        enrollment = Enrollment.objects.create(course=course, student=self.student)
        office_hour = OfficeHour.objects.create(assignment=assignment, date=date(2026, 11, 23), start_time=time(12), end_time=time(13), location="EMS")
        reservation = Reservation.objects.create(office_hour=office_hour, student=self.student)
        return enrollment, office_hour, reservation

    def record_snapshot(self):
        return {model.__name__: list(model.objects.order_by("pk").values()) for model in (Course, Section, StaffAssignment, Availability, Enrollment, OfficeHour, Reservation, get_user_model())}

    def assert_rejected(self, data):
        before = self.record_snapshot()
        response = self.client.post(self.create_url, data)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(before, self.record_snapshot())
        return response

    def test_create_form_lists_only_accounts_with_required_roles(self):
        User = get_user_model()
        User.objects.create_user(username="inactive", role=User.Role.LECTURER, is_active=False)
        response = self.client.get(self.create_url)
        self.assertEqual(response.status_code, 200)
        self.assertQuerySetEqual(response.context["form"].fields["lecturer"].queryset, [self.instructor])
        staff = response.context["sections"].forms[0].fields["staff"].queryset
        self.assertEqual(set(staff), {self.instructor, self.ta1, self.ta2})
        self.assertContains(response, 'name="sections-TOTAL_FORMS"')

    def test_success_stores_lecturer_and_sections_separately(self):
        data = self.payload()
        data["sections-TOTAL_FORMS"] = "2"
        second = self.section_data(section_number="802", section_type="discussion", staff=str(self.instructor.pk))
        data.update({f"sections-1-{field}": value for field, value in second.items()})
        response = self.client.post(self.create_url, data, follow=True)
        course = Course.objects.get(course_number="361")
        self.assertRedirects(response, reverse("courses:detail", args=[course.pk]))
        self.assertEqual(course.code, "COMPSCI 361")
        self.assertEqual(course.staff_assignments.get(role="Instructor").user, self.instructor)
        self.assertEqual(
            list(course.sections.values_list("section_number", "section_type", "staff_id")),
            [("801", "lab", self.ta1.pk), ("802", "discussion", self.instructor.pk)],
        )
        section = course.sections.get(section_number="801")
        self.assertEqual((section.start_time, section.end_time), (time(11, 30), time(13, 15)))
        self.assertContains(response, "was created successfully")
        self.assertContains(response, "11:30 AM to 1:15 PM")
        self.assertContains(response, "COMPSCI 361")
        self.assertFalse(Availability.objects.exists())

    def test_blank_section_can_be_added_after_course_creation(self):
        data = {key: value for key, value in self.payload().items() if not key.startswith("sections-0-")}
        response = self.client.post(self.create_url, data, follow=True)
        course = Course.objects.get()
        self.assertContains(response, "No sections have been added yet.")
        self.assertFalse(course.sections.exists())
        url = reverse("courses:add_section", args=[course.pk])
        response = self.client.post(url, self.section_data(), follow=True)
        self.assertContains(response, "Section 801 was added successfully.")
        self.assertEqual(course.sections.get().staff, self.ta1)
        response = self.client.post(url, self.section_data())
        self.assertContains(response, "already has a section with that number")
        self.assertEqual(course.sections.count(), 1)

    def test_duplicate_subject_and_number_are_rejected_but_other_subjects_can_reuse_number(self):
        self.related_fixture(self.create())
        data = self.payload(" 361 ") | {"course_type": " compsci "}
        self.assertContains(self.assert_rejected(data), "already exists")
        response = self.client.post(self.create_url, self.payload() | {"course_type": "math"})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Course.objects.filter(course_type="MATH", course_number="361").exists())

    def test_missing_and_overlength_course_fields_retain_sections(self):
        for field, limit in (("course_type", 20), ("course_number", 20), ("course_name", 120)):
            for value in ("", "   ", "x" * (limit + 1)):
                with self.subTest(field=field, value=value):
                    response = self.assert_rejected(self.payload() | {field: value})
                    self.assertIn(field, response.context["form"].errors)
                    self.assertEqual(response.context["sections"].forms[0]["section_number"].value(), "801")

    def test_lecturer_is_required_and_cannot_be_a_ta(self):
        for value in ("", str(self.ta1.pk)):
            response = self.assert_rejected(self.payload() | {"lecturer": value})
            self.assertIn("lecturer", response.context["form"].errors)

    def test_partial_or_invalid_section_rows_are_rejected(self):
        cases = (
            ("section_number", " "), ("section_type", "seminar"), ("start_time", "25:00"),
            ("end_time", ""), ("end_time", "11:30"), ("end_time", "09:00"),
            ("staff", ""), ("staff", str(self.student.pk)), ("staff", "999999"),
        )
        for field, value in cases:
            with self.subTest(field=field, value=value):
                response = self.assert_rejected(self.payload() | {f"sections-0-{field}": value})
                self.assertIn(field, response.context["sections"].forms[0].errors)

    def test_duplicate_section_numbers_are_rejected_and_deleted_rows_are_ignored(self):
        data = self.payload() | {"sections-TOTAL_FORMS": "2"}
        data.update({f"sections-1-{field}": value for field, value in self.section_data(section_number=" 801 ").items()})
        self.assertContains(self.assert_rejected(data), "Use each section number only once per course.")
        response = self.client.post(self.create_url, data | {"sections-1-DELETE": "on"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Section.objects.count(), 1)

    def test_missing_or_invalid_management_form_and_excess_sections_do_not_save(self):
        for value in (None, "not-a-number", "51", "999999"):
            with self.subTest(value=value):
                data = self.payload()
                if value is None:
                    del data["sections-TOTAL_FORMS"]
                else:
                    data["sections-TOTAL_FORMS"] = value
                response = self.assert_rejected(data)
                self.assertTrue(response.context["sections"].non_form_errors())

    def test_add_section_without_javascript_keeps_data_and_does_not_save(self):
        response = self.assert_rejected(self.payload() | {"add_section": "yes"})
        self.assertEqual(len(response.context["sections"].forms), 2)
        self.assertEqual(response.context["form"]["course_name"].value(), "Software Engineering")
        self.assertEqual(response.context["sections"].forms[0]["section_number"].value(), "801")

    def test_cancel_creation_writes_nothing(self):
        data = self.payload()
        data["action"] = "cancel"
        before = self.record_snapshot()
        self.assertRedirects(self.client.post(self.create_url, data), self.list_url)
        self.assertEqual(self.record_snapshot(), before)
        self.assertContains(self.client.get(self.create_url), f'href="{self.list_url}">Cancel')

    def test_creation_database_failure_rolls_back_partial_writes_and_preserves_form(self):
        data = self.payload() | {"sections-TOTAL_FORMS": "2"}
        data.update({f"sections-1-{key}": value for key, value in self.section_data(section_number="802").items()})
        original_save = Section.save

        def fail_second_save(instance, *args, **kwargs):
            if instance.section_number == "802":
                raise DatabaseError("Simulated write failure")
            return original_save(instance, *args, **kwargs)

        with patch.object(Section, "save", fail_second_save), self.assertLogs("ProjectApp.views", level="ERROR"):
            response = self.assert_rejected(data)
        self.assertContains(response, "could not be created")
        self.assertEqual(response.context["form"]["course_number"].value(), "361")
        self.assertEqual(response.context["sections"].forms[1]["section_number"].value(), "802")

    def test_creation_integrity_failure_is_handled_without_partial_writes(self):
        with patch.object(Section, "save", side_effect=IntegrityError("Simulated constraint failure")), self.assertLogs("ProjectApp.views", level="ERROR"):
            self.assertContains(self.assert_rejected(self.payload()), "could not be created")

    def test_delete_get_shows_confirmation_without_deleting(self):
        course = self.create()
        self.related_fixture(course)
        before = self.record_snapshot()
        response = self.client.get(reverse("courses:delete", args=[course.pk]))
        for text in ("COMPSCI 361", "Software Engineering", "permanently deleted", "accounts will remain", 'name="confirm"'):
            self.assertContains(response, text)
        self.assertEqual(self.record_snapshot(), before)

    def test_post_without_explicit_confirmation_preserves_everything(self):
        course = self.create()
        self.related_fixture(course)
        before = self.record_snapshot()
        response = self.client.post(reverse("courses:delete", args=[course.pk]))
        self.assertContains(response, "Please confirm deletion")
        self.assertEqual(self.record_snapshot(), before)

    def test_delete_removes_dependencies_preserves_accounts_and_other_course_and_search(self):
        target = self.create()
        other = self.create("362")
        enrollment, office_hour, reservation = self.related_fixture(target)
        self.related_fixture(other)
        removed_ids = {
            "Course": {target.pk},
            "Section": set(target.sections.values_list("pk", flat=True)),
            "StaffAssignment": set(target.staff_assignments.values_list("pk", flat=True)),
            "Availability": set(
                Availability.objects.filter(assignment__course=target).values_list("pk", flat=True)
            ),
            "Enrollment": {enrollment.pk},
            "OfficeHour": {office_hour.pk},
            "Reservation": {reservation.pk},
        }
        before = self.record_snapshot()
        response = self.client.post(reverse("courses:delete", args=[target.pk]), {"confirm": "yes"}, follow=True)
        self.assertRedirects(response, self.list_url)
        self.assertContains(response, "was deleted successfully")
        expected = {
            model: [row for row in rows if row["id"] not in removed_ids.get(model, ())]
            for model, rows in before.items()
        }
        self.assertEqual(self.record_snapshot(), expected)
        self.assertContains(response, "COMPSCI 362")
        self.assertNotContains(self.client.get(self.list_url, {"q": "COMPSCI 361"}), "Software Engineering")

    def test_cancel_deletion_returns_to_course_with_all_records_intact(self):
        course = self.create()
        self.related_fixture(course)
        before = self.record_snapshot()
        url = reverse("courses:delete", args=[course.pk])
        response = self.client.post(url, {"action": "cancel", "confirm": "yes"})
        self.assertRedirects(response, reverse("courses:detail", args=[course.pk]))
        self.assertContains(self.client.get(url), f'href="{reverse("courses:detail", args=[course.pk])}">Cancel')
        self.assertEqual(self.record_snapshot(), before)

    def test_missing_course_on_get_and_post_redirects_with_message(self):
        other = self.create()
        self.related_fixture(other)
        missing = self.create("DELETED")
        missing_id = missing.pk
        services.delete_course(missing_id)
        before = self.record_snapshot()
        url = reverse("courses:delete", args=[missing_id])
        for method in (self.client.get, self.client.post):
            with self.subTest(method=method.__name__):
                response = method(url, {"confirm": "yes"}, follow=True)
                self.assertRedirects(response, self.list_url)
                self.assertContains(response, "course no longer exists")
                self.assertEqual(self.record_snapshot(), before)

    def test_delete_race_reports_missing_course(self):
        course = self.create()
        with patch.object(services, "delete_course", side_effect=Course.DoesNotExist):
            response = self.client.post(reverse("courses:delete", args=[course.pk]), {"confirm": "yes"}, follow=True)
        self.assertRedirects(response, self.list_url)
        self.assertContains(response, "course no longer exists")

    def test_delete_failure_after_cascade_rolls_back_and_allows_retry(self):
        course = self.create()
        self.related_fixture(course)
        self.related_fixture(self.create("362"))
        before = self.record_snapshot()

        def fail_after_delete(sender, instance, **kwargs):
            if instance.pk == course.pk:
                raise DatabaseError("Simulated failure after cascade")

        post_delete.connect(fail_after_delete, sender=Course, weak=False)
        try:
            with self.assertLogs("ProjectApp.views", level="ERROR"):
                response = self.client.post(reverse("courses:delete", args=[course.pk]), {"confirm": "yes"})
        finally:
            post_delete.disconnect(fail_after_delete, sender=Course)
        self.assertContains(response, "could not be deleted")
        self.assertEqual(self.record_snapshot(), before)
        retry = self.client.post(reverse("courses:delete", args=[course.pk]), {"confirm": "yes"})
        self.assertRedirects(retry, self.list_url)

    def test_anonymous_get_and_post_redirect_to_login_without_changes(self):
        course = self.create()
        self.related_fixture(course)
        self.client.logout()
        before = self.record_snapshot()
        for url in (self.create_url, self.list_url, reverse("courses:detail", args=[course.pk]), reverse("courses:delete", args=[course.pk]), reverse("courses:add_section", args=[course.pk])):
            for method in (self.client.get, self.client.post):
                with self.subTest(url=url, method=method.__name__):
                    data = {} if method.__name__ == "get" else self.payload() | {"confirm": "yes"}
                    self.assertRedirects(method(url, data), f"{reverse('login')}?next={url}")
        self.assertEqual(self.record_snapshot(), before)

    def test_non_admin_roles_and_staff_flag_alone_cannot_get_or_post(self):
        course = self.create()
        self.related_fixture(course)
        plain_staff = get_user_model().objects.create_user(
            username="plain-staff@example.test", email="plain-staff@example.test", is_staff=True,
        )
        for user in (self.instructor, self.ta1, self.student, plain_staff):
            self.client.force_login(user)
            before = self.record_snapshot()
            for url in (self.create_url, self.list_url, reverse("courses:detail", args=[course.pk]), reverse("courses:delete", args=[course.pk]), reverse("courses:add_section", args=[course.pk])):
                for method in (self.client.get, self.client.post):
                    with self.subTest(user=user.email, url=url, method=method.__name__):
                        self.assertEqual(method(url, self.payload() | {"confirm": "yes"}).status_code, 403)
            self.assertEqual(self.record_snapshot(), before)

    def test_active_superuser_can_create_and_delete_when_already_signed_in(self):
        admin = get_user_model().objects.create_superuser(
            username="superuser@example.test", email="superuser@example.test",
        )
        self.client.force_login(admin)
        course = self.create()
        self.assertRedirects(self.client.post(reverse("courses:delete", args=[course.pk]), {"confirm": "yes"}), self.list_url)

    def test_csrf_required_for_create_and_delete(self):
        course = self.create()
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.admin)
        before = self.record_snapshot()
        self.assertEqual(csrf_client.post(self.create_url, self.payload("362")).status_code, 403)
        self.assertEqual(csrf_client.post(reverse("courses:add_section", args=[course.pk]), self.section_data()).status_code, 403)
        self.assertEqual(csrf_client.post(reverse("courses:delete", args=[course.pk]), {"confirm": "yes"}).status_code, 403)
        self.assertEqual(self.record_snapshot(), before)

    def test_search_matches_number_or_name_and_clears(self):
        self.create()
        Course.objects.create(course_number="MATH101", course_name="Calculus")
        for query in ("COMPSCI 361", "Software"):
            response = self.client.get(self.list_url, {"q": query})
            self.assertContains(response, "Software Engineering")
            self.assertNotContains(response, "Calculus")
        self.assertContains(self.client.get(self.list_url), "Calculus")

    def test_admin_can_sign_in_and_confirm_deletion_with_csrf(self):
        course = self.create()
        browser = Client(enforce_csrf_checks=True)
        delete_url = reverse("courses:delete", args=[course.pk])
        login_url = reverse("login")
        browser.get(login_url, {"next": delete_url})
        response = browser.post(login_url, {
            "email": self.admin.email,
            "password": "test-admin-password",
            "next": delete_url,
            "csrfmiddlewaretoken": browser.cookies["csrftoken"].value,
        })
        dashboard_url = reverse("admin_dashboard")
        self.assertRedirects(response, dashboard_url)
        dashboard = browser.get(dashboard_url)
        self.assertContains(dashboard, f'href="{self.list_url}">Manage courses')
        self.assertContains(browser.get(self.list_url), course.course_number)
        self.assertTrue(Course.objects.filter(pk=course.pk).exists())
        response = browser.get(delete_url)
        self.assertContains(response, "Delete course permanently")
        response = browser.post(delete_url, {
            "confirm": "yes",
            "csrfmiddlewaretoken": browser.cookies["csrftoken"].value,
        })
        self.assertRedirects(response, self.list_url)
        self.assertFalse(Course.objects.filter(pk=course.pk).exists())

    def test_unsupported_delete_methods_cannot_mutate(self):
        course = self.create()
        before = self.record_snapshot()
        self.assertEqual(self.client.delete(reverse("courses:delete", args=[course.pk])).status_code, 405)
        self.assertEqual(self.record_snapshot(), before)
