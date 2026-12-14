from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """Project account with the role used for login routing."""

    class Role(models.TextChoices):
        ADMIN = "admin", "Admin"
        LECTURER = "lecturer", "Lecturer"
        TA = "ta", "TA"
        STUDENT = "student", "Student"

    email = models.EmailField(unique=True)
    role = models.CharField(max_length=16, choices=Role.choices, blank=True)
    # Optional name the user chooses for themselves (PB-23). The legal first and
    # last name stay in first_name / last_name and only staff can change them.
    preferred_name = models.CharField(max_length=150, blank=True, default="")

    def display_name(self):
        """The name to greet the user by: preferred name, else legal first name, else email."""
        return self.preferred_name or self.first_name or self.email

    def has_valid_role(self):
        """Return whether this account has a supported login role."""
        return bool(self.role) and self.role in self.Role.values
