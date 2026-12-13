import logging

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import ValidationError
from django.db import DatabaseError, IntegrityError
from django.db.models import Prefetch, Q, Value
from django.db.models.functions import Concat
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.views import View

from . import services
from .forms import MAX_SECTIONS_PER_SUBMISSION, CourseForm, SectionForm, SectionFormSet
from .models import Course, Section, StaffAssignment
from .roles import INSTRUCTOR, is_administrator


logger = logging.getLogger(__name__)


class AdministratorRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    login_url = reverse_lazy("login")

    def test_func(self):
        return is_administrator(self.request.user)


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
