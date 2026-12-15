"""Acceptance tests: a student sees the courses they are enrolled in on their dashboard."""

from datetime import time

from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from ProjectApp.models import Course, Enrollment, Section, StaffAssignment


def make_user(email, role, first="", last="", **extra):
    return User.objects.create_user(
        username=email, email=email, password="Safe-password-123",
        role=role, first_name=first, last_name=last, **extra,
    )


class StudentDashboardCoursesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.student = make_user("ada@uni.edu", User.Role.STUDENT, "Ada", "Lovelace")
        cls.other_student = make_user("grace@uni.edu", User.Role.STUDENT, "Grace", "Hopper")
        cls.lecturer = make_user("turing@uni.edu", User.Role.LECTURER, "Alan", "Turing")
        cls.ta = make_user("bea@uni.edu", User.Role.TA, "Bea", "Baker", preferred_name="Bee")

        cls.cs361 = Course.objects.create(course_type="CS", course_number="361", course_name="Software Engineering")
        cls.math = Course.objects.create(course_type="MATH", course_number="240", course_name="Discrete Math")
        cls.secret = Course.objects.create(course_type="CS", course_number="999", course_name="Secret Course")

        StaffAssignment.objects.create(course=cls.cs361, user=cls.lecturer, role=StaffAssignment.Role.INSTRUCTOR)
        StaffAssignment.objects.create(course=cls.cs361, user=cls.ta, role=StaffAssignment.Role.TA)

        cls.lecture = Section.objects.create(
            course=cls.cs361, section_number="401", section_type=Section.Type.LECTURE,
            start_time=time(9, 30), end_time=time(10, 45), staff=cls.lecturer,
        )
        cls.my_lab = Section.objects.create(
            course=cls.cs361, section_number="801", section_type=Section.Type.LAB,
            start_time=time(14), end_time=time(15, 50), staff=cls.ta,
        )
        cls.other_lab = Section.objects.create(
            course=cls.cs361, section_number="802", section_type=Section.Type.LAB,
            start_time=time(16), end_time=time(17, 50),
        )

        Enrollment.objects.create(course=cls.cs361, student=cls.student).sections.set([cls.lecture, cls.my_lab])
        Enrollment.objects.create(course=cls.math, student=cls.student)
        Enrollment.objects.create(course=cls.secret, student=cls.other_student)

    def setUp(self):
        self.url = reverse("student_dashboard")

    def get_dashboard(self, user):
        self.client.force_login(user)
        return self.client.get(self.url)

    # Scenario: a student sees their enrolled courses
    def test_student_sees_each_enrolled_course_code_and_name(self):
        response = self.get_dashboard(self.student)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "My courses")
        for text in ("CS 361", "Software Engineering", "MATH 240", "Discrete Math"):
            self.assertContains(response, text)

    def test_courses_are_listed_in_course_code_order(self):
        content = self.get_dashboard(self.student).content.decode()
        self.assertLess(content.index("CS 361"), content.index("MATH 240"))

    # Scenario: a student sees their own sections and times
    def test_student_sees_their_sections_with_times_and_staff(self):
        response = self.get_dashboard(self.student)
        self.assertContains(response, "Lecture 401")
        self.assertContains(response, "9:30 AM–10:45 AM")
        self.assertContains(response, "Lab 801")
        self.assertContains(response, "2:00 PM–3:50 PM")
        self.assertContains(response, "(Bee)")

    def test_student_does_not_see_sections_they_are_not_in(self):
        response = self.get_dashboard(self.student)
        self.assertNotContains(response, "Lab 802")
        self.assertNotContains(response, "4:00 PM")

    def test_course_without_sections_says_so(self):
        self.assertContains(self.get_dashboard(self.student), "No sections assigned")

    # Scenario: a student sees who teaches the course
    def test_student_sees_course_staff_with_roles_and_preferred_names(self):
        response = self.get_dashboard(self.student)
        self.assertContains(response, "Alan (Instructor)")
        self.assertContains(response, "Bee (TA)")

    def test_course_without_staff_says_not_assigned(self):
        self.assertContains(self.get_dashboard(self.student), "Not assigned yet")

    # Scenario: a student only sees their own courses
    def test_student_does_not_see_other_students_courses(self):
        response = self.get_dashboard(self.student)
        self.assertNotContains(response, "CS 999")
        self.assertNotContains(response, "Secret Course")

    def test_other_student_sees_only_their_own_course(self):
        response = self.get_dashboard(self.other_student)
        self.assertContains(response, "Secret Course")
        self.assertNotContains(response, "Software Engineering")

    # Scenario: a student with no enrollments
    def test_student_with_no_courses_sees_empty_message(self):
        newcomer = make_user("new@uni.edu", User.Role.STUDENT)
        response = self.get_dashboard(newcomer)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "You are not enrolled in any courses yet.")
        self.assertNotContains(response, "<table")

    # Scenario: only students can open the student dashboard
    def test_other_roles_are_sent_to_login(self):
        for user in (self.lecturer, self.ta):
            with self.subTest(role=user.role):
                response = self.get_dashboard(user)
                self.assertRedirects(response, f"/login/?next={self.url}", fetch_redirect_response=False)

    def test_anonymous_user_is_sent_to_login(self):
        response = self.client.get(self.url)
        self.assertRedirects(response, f"/login/?next={self.url}", fetch_redirect_response=False)

    def test_dashboard_is_not_cached(self):
        response = self.get_dashboard(self.student)
        self.assertIn("no-cache", response.get("Cache-Control", ""))
