from django import forms
from django.core.exceptions import ValidationError

from .services import PREFERRED_NAME_MAX_LENGTH, normalize_preferred_name


class EmailLoginForm(forms.Form):
    email = forms.EmailField()
    password = forms.CharField(widget=forms.PasswordInput)

    def clean_email(self):
        """Normalize and validate email format and presence."""
        raw_email = self.cleaned_data.get("email", "")
        normalized_email = raw_email.strip().lower()

        if not normalized_email:
            raise ValidationError("Email is required.")
        if "@" not in normalized_email:
            raise ValidationError("Enter a valid email address.")

        self.cleaned_data["email"] = normalized_email
        return normalized_email

    def clean_password(self):
        """Ensure the password is not blank."""
        password = self.cleaned_data.get("password", "")
        if not password:
            raise ValidationError("Password is required.")
        return password

    def clean(self):
        """Coordinate form-wide validation checks."""
        return super().clean()


class PreferredNameForm(forms.Form):
    """PB-23: the only field a user can change about their own name.

    No max_length on the field itself: the shared rule checks the length after
    cleaning and gives the design's message.
    """

    preferred_name = forms.CharField(
        label="Preferred name",
        required=False,
        help_text="Shown instead of your first name. Leave blank to use your legal first name.",
        widget=forms.TextInput(attrs={"maxlength": PREFERRED_NAME_MAX_LENGTH, "autocomplete": "nickname"}),
    )

    def clean_preferred_name(self):
        return normalize_preferred_name(self.cleaned_data.get("preferred_name"))
