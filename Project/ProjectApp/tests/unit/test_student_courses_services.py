"""Unit tests for services.student_courses (student dashboard: enrolled courses)."""

from datetime import time

from django.contrib.auth.models import AnonymousUser
from django.test import TestCase

from accounts.models import User

from ... import services
from ...models import Course, Enrollment, Section, StaffAssignment


def make_user(email, role, first="", last="", **extra):
    return User.objects.create_user(
        username=email, email=email, password="Safe-password-123",
        role=role, first_name=first, last_name=last, **extra,
    )


class StudentCoursesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.student = make_user("ada@uni.edu", User.Role.STUDENT, "Ada", "Lovelace")
        cls.other_student = make_user("grace@uni.edu", User.Role.STUDENT, "Grace", "Hopper")
        cls.lecturer = make_user("turing@uni.edu", User.Role.LECTURER, "Alan", "Turing")
        cls.ta_b = make_user("bea@uni.edu", User.Role.TA, "Bea", "Baker")
        cls.ta_a = make_user("al@uni.edu", User.Role.TA, "Al", "Adams")

        cls.math = Course.objects.create(course_type="MATH", course_number="240", course_name="Discrete Math")
        cls.cs361 = Course.objects.create(course_type="CS", course_number="361", course_name="Software Engineering")
        cls.cs251 = Course.objects.create(course_type="CS", course_number="251", course_name="Programming")
        cls.not_enrolled = Course.objects.create(course_type="CS", course_number="999", course_name="Elsewhere")

        StaffAssignment.objects.create(course=cls.cs361, user=cls.ta_b, role=StaffAssignment.Role.TA)
        StaffAssignment.objects.create(course=cls.cs361, user=cls.lecturer, role=StaffAssignment.Role.INSTRUCTOR)
        StaffAssignment.objects.create(course=cls.cs361, user=cls.ta_a, role=StaffAssignment.Role.TA)

        cls.lab_802 = Section.objects.create(
            course=cls.cs361, section_number="802", section_type=Section.Type.LAB,
            start_time=time(14), end_time=time(15), staff=cls.ta_a,
        )
        cls.lec_401 = Section.objects.create(
            course=cls.cs361, section_number="401", section_type=Section.Type.LECTURE,
            start_time=time(9), end_time=time(10), staff=cls.lecturer,
        )
        cls.lab_801 = Section.objects.create(
            course=cls.cs361, section_number="801", section_type=Section.Type.LAB,
            start_time=time(11), end_time=time(12), staff=cls.ta_b,
        )

        cls.cs361_enrollment = Enrollment.objects.create(course=cls.cs361, student=cls.student)
        cls.cs361_enrollment.sections.set([cls.lab_802, cls.lec_401])
        Enrollment.objects.create(course=cls.math, student=cls.student)
        Enrollment.objects.create(course=cls.cs251, student=cls.student)
        Enrollment.objects.create(course=cls.not_enrolled, student=cls.other_student)
        Enrollment.objects.create(course=cls.cs361, student=cls.other_student).sections.set([cls.lab_801])

    def test_returns_only_the_students_own_enrollments_ordered_by_course_code(self):
        codes = [e.course.code for e in services.student_courses(self.student)]
        self.assertEqual(codes, ["CS 251", "CS 361", "MATH 240"])

    def test_sections_are_only_the_students_own_ordered_by_number(self):
        cs361 = next(e for e in services.student_courses(self.student) if e.course == self.cs361)
        self.assertEqual(list(cs361.sections.all()), [self.lec_401, self.lab_802])

    def test_enrollment_without_sections_has_no_sections(self):
        math = next(e for e in services.student_courses(self.student) if e.course == self.math)
        self.assertEqual(list(math.sections.all()), [])

    def test_staff_list_has_instructor_first_then_tas_by_name(self):
        cs361 = next(e for e in services.student_courses(self.student) if e.course == self.cs361)
        self.assertEqual([a.user for a in cs361.course.staff_list], [self.lecturer, self.ta_a, self.ta_b])

    def test_course_without_staff_has_empty_staff_list(self):
        math = next(e for e in services.student_courses(self.student) if e.course == self.math)
        self.assertEqual(math.course.staff_list, [])

    def test_student_with_no_enrollments_gets_none(self):
        newcomer = make_user("new@uni.edu", User.Role.STUDENT)
        self.assertEqual(list(services.student_courses(newcomer)), [])

    def test_query_count_does_not_grow_with_number_of_courses(self):
        with self.assertNumQueries(3):
            for enrollment in services.student_courses(self.student):
                list(enrollment.sections.all())
                [section.staff for section in enrollment.sections.all()]
                [a.user for a in enrollment.course.staff_list]

    def test_non_students_get_no_enrollments(self):
        Enrollment.objects.create(course=self.math, student=self.lecturer)
        for user in (self.lecturer, self.ta_a, AnonymousUser(), None):
            with self.subTest(user=user):
                self.assertEqual(list(services.student_courses(user)), [])

    def test_inactive_student_gets_no_enrollments(self):
        self.student.is_active = False
        self.student.save(update_fields=["is_active"])
        self.assertEqual(list(services.student_courses(self.student)), [])

    def test_empty_message_text(self):
        self.assertEqual(services.MSG_NO_ENROLLMENTS, "You are not enrolled in any courses yet.")
