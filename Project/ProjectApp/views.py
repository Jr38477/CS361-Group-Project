import logging

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.db import DatabaseError, IntegrityError, transaction
from django.db.models import Prefetch, Q, Value
from django.db.models.functions import Concat
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.views import View

from . import services
from .forms import (
    MAX_SECTIONS_PER_SUBMISSION,
    BatchStudentForm,
    CourseForm,
    CreateStaffAccountForm,
    SectionForm,
    SectionFormSet,
)
from .models import Course, Section, StaffAssignment
from .roles import INSTRUCTOR, is_administrator


logger = logging.getLogger(__name__)


class AdministratorRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    login_url = reverse_lazy("login")

    def test_func(self):
        return is_administrator(self.request.user)


class BatchStudentRequiredMixin(LoginRequiredMixin, View):
    """Allow administrators and lecturers; everyone else gets the 403 page."""

    login_url = reverse_lazy("login")

    def can_manage_students(self, user):
        return is_administrator(user) or (
            user.is_active and user.role == get_user_model().Role.LECTURER
        )

    def dispatch(self, request, *args, **kwargs):
        # Anonymous visitors fall through to LoginRequiredMixin, which
        # redirects them to the login page; signed-in users without access
        # get the 403 page.
        if request.user.is_authenticated and not self.can_manage_students(request.user):
            return render(
                request,
                "403.html",
                {"permission_message": "You are not authorized to manage student accounts in bulk."},
                status=403,
            )
        return super().dispatch(request, *args, **kwargs)


class BatchStudentView(BatchStudentRequiredMixin):
    """Batch create/update student accounts and enroll them in a course."""

    def build_form(self, data=None):
        form = BatchStudentForm(data)
        courses = services.get_visible_courses(self.request.user)
        form.fields["course"].queryset = courses
        form.fields["sections"].queryset = Section.objects.filter(course__in=courses)
        return form

    def render_page(self, form):
        section_course_map = {
            str(pk): course_id
            for pk, course_id in form.fields["sections"].queryset.values_list("pk", "course_id")
        }
        return render(request=self.request, template_name="courses/batch_students.html", context={
            "form": form,
            "section_course_map": section_course_map,
        })

    def get(self, request):
        return self.render_page(self.build_form())

    def post(self, request):
        form = self.build_form(request.POST)
        if not form.is_valid():
            messages.error(request, "Please fix the errors below.")
            return self.render_page(form)

        course = form.cleaned_data["course"]
        sections = list(form.cleaned_data["sections"])
        records = services.parse_student_data(form.cleaned_data["student_data"])
        if not records:
            messages.error(
                request,
                "No student data was pasted. Paste records as 'email, first name, last name'.",
            )
            return self.render_page(form)

        try:
            summary = services.bulk_create_or_update_students(course, sections, records)
        except DatabaseError:
            logger.exception("Batch student processing failed")
            messages.error(request, "The student batch could not be processed. Please try again.")
            return self.render_page(form)

        if summary["errors"]:
            messages.error(
                request,
                "Some records could not be processed: " + "; ".join(summary["errors"]),
            )
        else:
            messages.success(
                request,
                f"Done. {summary['created']} accounts created, "
                f"{summary['updated']} existing accounts updated, "
                f"{summary['enrollments']} enrollments processed.",
            )
        return self.render_page(form)


class CourseListView(AdministratorRequiredMixin, View):
    def get(self, request):
        query = request.GET.get("q", "").strip()
        courses = Course.objects.all()
        if query:
            courses = courses.alias(course_code=Concat("course_type", Value(" "), "course_number")).filter(
                Q(course_code__icontains=query) | Q(course_name__icontains=query)
            )
        return render(request, "courses/list.html", {"courses": courses, "query": query})


class CourseDetailView(AdministratorRequiredMixin, View):
    def get(self, request, pk):
        course = get_object_or_404(
            Course.objects.prefetch_related(
                Prefetch("sections", queryset=Section.objects.select_related("staff")),
                Prefetch(
                    "staff_assignments",
                    queryset=StaffAssignment.objects.select_related("user").prefetch_related("availability"),
                ),
            ),
            pk=pk,
        )
        assignments = course.staff_assignments.all()
        lecturer = next((assignment.user for assignment in assignments if assignment.role == INSTRUCTOR), None)
        return render(request, "courses/detail.html", {
            "course": course, "lecturer": lecturer, "assignments": assignments,
        })


class CourseCreateView(AdministratorRequiredMixin, View):
    def render_form(self, request, form, sections):
        return render(request, "courses/create.html", {"form": form, "sections": sections})

    def get(self, request):
        return self.render_form(request, CourseForm(), SectionFormSet(prefix="sections"))

    def post(self, request):
        if request.POST.get("action") == "cancel":
            return redirect("courses:list")
        form = CourseForm(request.POST)
        sections = SectionFormSet(request.POST, prefix="sections")
        if "add_section" in request.POST:
            if sections.management_form.is_valid() and 0 <= sections.total_form_count() < MAX_SECTIONS_PER_SUBMISSION:
                data = request.POST.copy()
                data["sections-TOTAL_FORMS"] = str(sections.total_form_count() + 1)
                sections = SectionFormSet(data, prefix="sections")
            return self.render_form(request, form, sections)

        course_valid = form.is_valid()
        sections_valid = sections.is_valid()
        if course_valid and sections_valid:
            section_values = [
                {key: row.cleaned_data[key] for key in SectionForm.Meta.fields}
                for row in sections.forms if row.cleaned_data and not row.cleaned_data.get("DELETE")
            ]
            try:
                course = services.create_course(**form.cleaned_data, sections=section_values)
            except ValidationError as error:
                form.add_error(None, ValidationError(error.messages))
            except IntegrityError:
                if Course.objects.filter(
                    course_type=form.cleaned_data["course_type"], course_number=form.cleaned_data["course_number"],
                ).exists():
                    form.add_error("course_number", "A course with this subject code and number already exists.")
                else:
                    logger.exception("Course creation failed")
                    form.add_error(None, "The course could not be created. Please try again.")
            except DatabaseError:
                logger.exception("Course creation failed")
                form.add_error(None, "The course could not be created. Please try again.")
            else:
                messages.success(request, f"Course {course.code} was created successfully.")
                return redirect("courses:detail", pk=course.pk)
        return self.render_form(request, form, sections)


class SectionCreateView(AdministratorRequiredMixin, View):
    def get(self, request, pk):
        course = get_object_or_404(Course, pk=pk)
        return render(request, "courses/add_section.html", {"course": course, "form": SectionForm()})

    def post(self, request, pk):
        course = get_object_or_404(Course, pk=pk)
        form = SectionForm(request.POST)
        if form.is_valid():
            try:
                section = services.add_section(course_id=pk, values=form.cleaned_data)
            except Course.DoesNotExist:
                messages.error(request, "The course no longer exists.")
                return redirect("courses:list")
            except ValidationError as error:
                form.add_error(None, error)
            except IntegrityError:
                if course.sections.filter(section_number=form.cleaned_data["section_number"]).exists():
                    form.add_error("section_number", "This course already has a section with that number.")
                else:
                    logger.exception("Section creation failed")
                    form.add_error(None, "The section could not be added. Please try again.")
            except DatabaseError:
                logger.exception("Section creation failed")
                form.add_error(None, "The section could not be added. Please try again.")
            else:
                messages.success(request, f"Section {section.section_number} was added successfully.")
                return redirect("courses:detail", pk=pk)
        return render(request, "courses/add_section.html", {"course": course, "form": form})


class CourseDeleteView(AdministratorRequiredMixin, View):
    def missing_course(self, request):
        messages.error(request, "The course no longer exists.")
        return redirect("courses:list")

    def get(self, request, pk):
        course = Course.objects.filter(pk=pk).first()
        if course is None:
            return self.missing_course(request)
        return render(request, "courses/delete.html", {"course": course})

    def post(self, request, pk):
        course = Course.objects.filter(pk=pk).first()
        if course is None:
            return self.missing_course(request)
        if request.POST.get("action") == "cancel":
            return redirect("courses:detail", pk=pk)
        if request.POST.get("confirm") != "yes":
            return render(request, "courses/delete.html", {"course": course, "error": "Please confirm deletion before continuing."})
        try:
            services.delete_course(pk)
        except Course.DoesNotExist:
            return self.missing_course(request)
        except DatabaseError:
            logger.exception("Course deletion failed")
            return render(request, "courses/delete.html", {"course": course, "error": "The course could not be deleted. Please try again."})
        messages.success(request, f"Course {course.code} was deleted successfully.")
        return redirect("courses:list")


@login_required
def create_staff_account(request):
    """Allow administrators to create Instructor and TA accounts."""
    User = get_user_model()
    # Only superusers can create staff accounts.
    if not request.user.is_superuser:
        return render(
            request,
            "403.html",
            {"permission_message": "You are not authorized to create staff accounts."},
            status=403,
        )

    if request.method == "POST":
        form = CreateStaffAccountForm(request.POST)

        if form.is_valid():
            first_name = form.cleaned_data["first_name"]
            last_name = form.cleaned_data["last_name"]
            email = form.cleaned_data["email"]
            role = form.cleaned_data["role"]
            password = form.cleaned_data["password"]

            if role == "instructor":
                group_name = "Instructor"
                user_role = User.Role.LECTURER
            else:
                group_name = "TA"
                user_role = User.Role.TA

            try:
                with transaction.atomic():
                    group, _ = Group.objects.get_or_create(name=group_name)

                    user = User.objects.create_user(
                        username=email,
                        email=email,
                        first_name=first_name,
                        last_name=last_name,
                        role=user_role,
                        is_staff=True,
                        password=password,
                    )

                    user.groups.add(group)

                messages.success(request, f"{group_name} account created successfully.")
                return redirect("admin_dashboard")
            except Exception:
                logger.exception("Staff account creation failed")
                messages.error(request, "Account creation failed. Please try again.")
        else:
            messages.error(request, "Please correct the errors below.")
    else:
        form = CreateStaffAccountForm()

    return render(request, "accounts/staff/create_staff_account.html", {"form": form})
