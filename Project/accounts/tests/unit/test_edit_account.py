from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import DatabaseError
from django.test import TestCase
from django.urls import reverse

from accounts.forms import EditStaffAccountForm


User = get_user_model()
PASSWORD = "A-strong-test-password-42!"


class EditStaffAccountFormTests(TestCase):
    def setUp(self):
        self.target = User.objects.create_user(
            username="ada@example.test",
            email="ada@example.test",
            first_name="Ada Lovelace",
            role=User.Role.LECTURER,
            is_staff=True,
        )

    def form(self, **overrides):
        data = {"name": "Ada Byron", "email": "ada@example.test", "role": "instructor"}
        data.update(overrides)
        return EditStaffAccountForm(data, target_user=self.target)

    def test_valid_data_and_current_email_are_accepted(self):
        form = self.form()

        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["name"], "Ada Byron")
        self.assertEqual(form.cleaned_data["email"], "ada@example.test")

    def test_all_fields_are_required(self):
        form = EditStaffAccountForm({}, target_user=self.target)

        self.assertFalse(form.is_valid())
        self.assertEqual(set(form.errors), {"name", "email", "role"})

    def test_name_is_trimmed_and_whitespace_only_is_rejected(self):
        form = self.form(name="  Ada Byron  ")
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["name"], "Ada Byron")

        self.assertFalse(self.form(name="   ").is_valid())

    def test_malformed_and_duplicate_emails_are_rejected(self):
        User.objects.create_user(
            username="grace@example.test",
            email="grace@example.test",
        )
        User.objects.create_user(
            username="claimed@example.test",
            email="different@example.test",
        )

        for email in (
            "not-an-email",
            "grace@example.test",
            "claimed@example.test",
        ):
            with self.subTest(email=email):
                form = self.form(email=email)
                self.assertFalse(form.is_valid())
                self.assertIn("email", form.errors)

    def test_only_instructor_and_ta_roles_are_accepted(self):
        for role in ("", "student", "admin"):
            with self.subTest(role=role):
                form = self.form(role=role)
                self.assertFalse(form.is_valid())
                self.assertIn("role", form.errors)

    def test_form_validation_does_not_modify_the_account(self):
        before = (self.target.first_name, self.target.email, self.target.role)
        self.form(name="Changed Name").is_valid()
        self.target.refresh_from_db()

        self.assertEqual(
            (self.target.first_name, self.target.email, self.target.role), before
        )


class EditStaffAccountViewTests(TestCase):
    def setUp(self):
        Group.objects.get_or_create(name="Instructor")
        Group.objects.get_or_create(name="TA")
        self.admin = User.objects.create_superuser(
            username="admin@example.test",
            email="admin@example.test",
            role=User.Role.ADMIN,
        )
        self.target = User.objects.create_user(
            username="ada@example.test",
            email="ada@example.test",
            first_name="Ada Lovelace",
            role=User.Role.LECTURER,
            is_staff=True,
        )
        self.target.groups.add(Group.objects.get(name="Instructor"))
        self.client.force_login(self.admin)
        self.url = reverse("edit_staff_account", args=[self.target.pk])

    def valid_changes(self, **overrides):
        data = {"name": "Ada Byron", "email": "ada.byron@example.test", "role": "ta"}
        data.update(overrides)
        return data

    def target_state(self):
        self.target.refresh_from_db()
        return (
            self.target.first_name,
            self.target.email,
            self.target.username,
            self.target.role,
            set(self.target.groups.values_list("name", flat=True)),
        )

    def test_get_displays_the_existing_account_information(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "accounts/staff/edit_staff_account.html")
        self.assertEqual(response.context["form"]["name"].value(), "Ada Lovelace")
        self.assertEqual(response.context["form"]["email"].value(), "ada@example.test")
        self.assertEqual(response.context["form"]["role"].value(), "instructor")

    def test_valid_changes_are_saved_and_displayed(self):
        response = self.client.post(self.url, self.valid_changes(), follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            self.target_state(),
            (
                "Ada Byron",
                "ada.byron@example.test",
                "ada.byron@example.test",
                User.Role.TA,
                {"TA"},
            ),
        )
        self.assertContains(response, "Ada Byron")
        self.assertContains(response, "ada.byron@example.test")
        self.assertContains(response, "Account updated.")

    def test_each_blank_field_preserves_account_and_reports_missing_field(self):
        before = self.target_state()

        for field in ("name", "email", "role"):
            with self.subTest(field=field):
                response = self.client.post(
                    self.url, self.valid_changes(**{field: ""})
                )

                self.assertEqual(response.status_code, 200)
                self.assertEqual(self.target_state(), before)
                self.assertContains(response, f"Missing field: {field}.")

    def test_invalid_email_and_role_preserve_account(self):
        before = self.target_state()

        for changes in (
            {"email": "invalid-email"},
            {"role": "student"},
        ):
            with self.subTest(changes=changes):
                response = self.client.post(self.url, self.valid_changes(**changes))

                self.assertEqual(response.status_code, 200)
                self.assertEqual(self.target_state(), before)

    def test_missing_account_is_not_changed_and_admin_is_informed(self):
        before = self.target_state()
        url = reverse("edit_staff_account", args=[999999])

        response = self.client.post(url, self.valid_changes(), follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Account could not be found.")
        self.assertEqual(self.target_state(), before)

    def test_database_failure_rolls_back_changes_and_shows_retry_message(self):
        before = self.target_state()
        with patch.object(User, "save", side_effect=DatabaseError("database unavailable")):
            response = self.client.post(self.url, self.valid_changes())

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Your edits were unsuccessful, please try again later.")
        self.assertEqual(self.target_state(), before)

    def test_only_superusers_can_edit_staff_accounts(self):
        non_admin = User.objects.create_user(
            username="ta@example.test",
            email="ta@example.test",
            role=User.Role.TA,
        )
        self.client.force_login(non_admin)
        before = self.target_state()

        get_response = self.client.get(self.url)
        post_response = self.client.post(self.url, self.valid_changes())

        self.assertEqual(get_response.status_code, 403)
        self.assertEqual(post_response.status_code, 403)
        self.assertEqual(self.target_state(), before)

    def test_anonymous_user_is_redirected_to_login(self):
        self.client.logout()

        response = self.client.get(self.url)

        self.assertRedirects(
            response, f"{reverse('login')}?next={self.url}", fetch_redirect_response=False
        )

    def test_admin_dashboard_links_to_staff_account_editor(self):
        response = self.client.get(reverse("admin_dashboard"))

        self.assertContains(response, self.url)
        self.assertContains(response, reverse("delete_account", args=[self.target.pk]))
        self.assertContains(response, "Delete")

    def test_edit_page_offers_superuser_a_delete_confirmation_link(self):
        response = self.client.get(self.url)

        self.assertContains(response, reverse("delete_account", args=[self.target.pk]))
        self.assertContains(response, "Danger zone")
