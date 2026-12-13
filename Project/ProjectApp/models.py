from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q

from .roles import INSTRUCTOR, TA, can_fill_staff_role, is_active_staff


class Course(models.Model):
    # Older courses used a single identifier such as CS361.
    course_type = models.CharField("subject code", max_length=20, blank=True, default="")
    course_number = models.CharField(max_length=20)
    course_name = models.CharField(max_length=120)

    class Meta:
        ordering = ["course_type", "course_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["course_type", "course_number"],
                name="unique_course_subject_number",
                violation_error_message="A course with this subject code and number already exists.",
            ),
        ]

    def clean(self):
        super().clean()
        self.course_type = self.course_type.strip().upper()
        self.course_number = self.course_number.strip()
        self.course_name = self.course_name.strip()
        errors = {}
        if not self.course_number:
            errors["course_number"] = "A course number is required."
        if not self.course_name:
            errors["course_name"] = "A course name is required."
        if errors:
            raise ValidationError(errors)

    @property
    def code(self):
        return f"{self.course_type} {self.course_number}".strip()

    def __str__(self):
        return f"{self.code} - {self.course_name}"


class Section(models.Model):
    class Type(models.TextChoices):
        LECTURE = "lecture", "Lecture"
        LAB = "lab", "Lab"
        DISCUSSION = "discussion", "Discussion"

    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="sections")
    section_number = models.CharField(max_length=20)
    section_type = models.CharField(max_length=12, choices=Type.choices)
    start_time = models.TimeField()
    end_time = models.TimeField()
    staff = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="course_sections",
        null=True,
        blank=True,
    )

    class Meta:
        ordering = ["section_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["course", "section_number"],
                name="unique_course_section_number",
                violation_error_message="This course already has a section with that number.",
            ),
            models.CheckConstraint(
                condition=Q(end_time__gt=F("start_time")), name="section_positive_time_range",
            ),
            models.CheckConstraint(
                condition=Q(section_type__in=["lecture", "lab", "discussion"]),
                name="valid_course_section_type",
            ),
        ]

    def clean(self):
        super().clean()
        self.section_number = self.section_number.strip()
        errors = {}
        if not self.section_number:
            errors["section_number"] = "A section number is required."
        if self.start_time and self.end_time and self.end_time <= self.start_time:
            errors["end_time"] = "End time must be later than start time."
        if self.staff_id and not is_active_staff(self.staff):
            errors["staff"] = "Select an active lecturer or TA."
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"{self.course.code} / {self.section_number}"


class StaffAssignment(models.Model):
    class Role(models.TextChoices):
        INSTRUCTOR = INSTRUCTOR, "Instructor"
        TA = TA, "TA"

    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="staff_assignments")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="course_staff_assignments")
    role = models.CharField(max_length=10, choices=Role.choices)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["course", "user"], name="unique_course_staff"),
            models.UniqueConstraint(fields=["course"], condition=Q(role=INSTRUCTOR), name="one_course_instructor"),
            models.CheckConstraint(condition=Q(role__in=[INSTRUCTOR, TA]), name="valid_staff_role"),
        ]

    def clean(self):
        super().clean()
        if self.user_id and not can_fill_staff_role(self.user, self.role):
            raise ValidationError({"user": f"Select an active {self.role} account."})

    def __str__(self):
        return f"{self.course.course_number}: {self.user} ({self.role})"


class TimeRange(models.Model):
    date = models.DateField()
    start_time = models.TimeField()
    end_time = models.TimeField()
    location = models.CharField(max_length=120)

    class Meta:
        abstract = True
        ordering = ["date", "start_time"]

    def clean(self):
        super().clean()
        if self.start_time and self.end_time and self.end_time <= self.start_time:
            raise ValidationError({"end_time": "End time must be later than start time."})


class Availability(TimeRange):
    assignment = models.ForeignKey(StaffAssignment, on_delete=models.CASCADE, related_name="availability")

    class Meta(TimeRange.Meta):
        abstract = False
        constraints = [models.CheckConstraint(condition=Q(end_time__gt=F("start_time")), name="availability_positive_range")]


class Enrollment(models.Model):
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="enrollments")
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="course_enrollments")
    sections = models.ManyToManyField(Section, blank=True, related_name="enrolled_students")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["course", "student"], name="unique_course_student")]


class OfficeHour(TimeRange):
    class Status(models.TextChoices):
        SCHEDULED = "scheduled", "Scheduled"
        CANCELED = "canceled", "Canceled"

    assignment = models.ForeignKey(StaffAssignment, on_delete=models.CASCADE, related_name="office_hours")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.SCHEDULED)

    class Meta(TimeRange.Meta):
        abstract = False
        constraints = [models.CheckConstraint(condition=Q(end_time__gt=F("start_time")), name="office_hour_positive_range")]


class Reservation(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        CANCELED = "canceled", "Canceled"

    office_hour = models.ForeignKey(OfficeHour, on_delete=models.CASCADE, related_name="reservations")
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="office_hour_reservations")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["office_hour", "student"], name="unique_office_hour_student")]
