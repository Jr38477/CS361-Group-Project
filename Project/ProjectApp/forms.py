from django import forms
from django.contrib.auth import get_user_model
from django.forms import BaseFormSet, formset_factory

from .models import Course, Section
from .roles import INSTRUCTOR, STAFF_ACCOUNT_ROLES


MAX_SECTIONS_PER_SUBMISSION = 50


class StaffChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, user):
        name = user.get_full_name() or user.get_username()
        return f"{name} ({user.email or user.get_username()})"


def active_staff_accounts(*roles):
    return get_user_model().objects.filter(
        is_active=True, role__in=roles,
    ).order_by("first_name", "last_name", "pk")


class CourseForm(forms.ModelForm):
    lecturer = StaffChoiceField(
        queryset=None,
        error_messages={"invalid_choice": "Select an existing active lecturer."},
    )

    class Meta:
        model = Course
        fields = ["course_type", "course_name", "course_number"]
        help_texts = {"course_type": "For example, COMPSCI."}
        labels = {"course_type": "Subject code"}

    field_order = ["course_type", "course_name", "course_number", "lecturer"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["course_type"].required = True
        self.fields["lecturer"].queryset = active_staff_accounts(STAFF_ACCOUNT_ROLES[INSTRUCTOR])

    def clean_course_type(self):
        return self.cleaned_data["course_type"].upper()


class SectionForm(forms.ModelForm):
    staff = StaffChoiceField(
        queryset=None,
        label="Assigned staff",
        error_messages={"invalid_choice": "Select an existing active lecturer or TA."},
    )

    class Meta:
        model = Section
        fields = ["section_number", "section_type", "start_time", "end_time", "staff"]
        widgets = {
            "start_time": forms.TimeInput(attrs={"type": "time"}, format="%H:%M"),
            "end_time": forms.TimeInput(attrs={"type": "time"}, format="%H:%M"),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["staff"].queryset = active_staff_accounts(*STAFF_ACCOUNT_ROLES.values())


class BaseSectionFormSet(BaseFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        numbers = set()
        for form in self.forms:
            if not form.cleaned_data or form.cleaned_data.get("DELETE"):
                continue
            number = form.cleaned_data["section_number"]
            if number in numbers:
                form.add_error("section_number", "Use each section number only once per course.")
            numbers.add(number)


SectionFormSet = formset_factory(
    SectionForm,
    formset=BaseSectionFormSet,
    extra=1,
    max_num=MAX_SECTIONS_PER_SUBMISSION,
    validate_max=True,
    absolute_max=MAX_SECTIONS_PER_SUBMISSION,
    can_delete=True,
)
