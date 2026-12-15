"""Acceptance tests for PB-23: a user edits their own account.

Each class below is one scenario from the PB-23 story:
  1. Change own password
  2. Wrong current password
  3. Invalid new password
  4. Set preferred name
  5. Legal name cannot be changed
  6. Clear preferred name
  7. Not logged in
"""

from urllib.parse import parse_qs, urlparse

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse


OLD_PASSWORD = "Old-pass-361!"
NEW_PASSWORD = "Fresh-Lighthouse-482"

MSG_PASSWORD_CHANGED = "Your password was changed."
MSG_PREFERRED_SAVED = "Your preferred name was saved."
MSG_PREFERRED_REMOVED = "Your preferred name was removed."
MSG_PREFERRED_TOO_LONG = "Preferred name can be at most 150 characters."
MSG_WRONG_OLD_PASSWORD = "Your old password was entered incorrectly. Please enter it again."
MSG_MISMATCH = "The two password fields didn’t match."

DASHBOARDS = {
    "admin": "admin_dashboard",
    "lecturer": "lecturer_dashboard",
    "ta": "ta_dashboard",
    "student": "student_dashboard",
}


class PB23TestData(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()

        def account(email, role, first, last):
            return User.objects.create_user(
                username=email, email=email, password=OLD_PASSWORD,
                first_name=first, last_name=last, role=role,
            )

        cls.student = account("grace.hopper@example.test", User.Role.STUDENT, "Grace", "Hopper")
        cls.ta = account("katherine.johnson@example.test", User.Role.TA, "Katherine", "Johnson")
        cls.lecturer = account("barbara.liskov@example.test", User.Role.LECTURER, "Barbara", "Liskov")
        cls.admin = account("dana.lee@example.test", User.Role.ADMIN, "Dana", "Lee")
        cls.everyone = (cls.admin, cls.lecturer, cls.ta, cls.student)

    # ---- helpers ----
    account_url = staticmethod(lambda: reverse("my_account"))
    password_url = staticmethod(lambda: reverse("change_password"))

    def dashboard_url(self, user):
        return reverse(DASHBOARDS[user.role])

    def reload(self, user):
        return get_user_model().objects.get(pk=user.pk)

    def change_password(self, old=OLD_PASSWORD, new1=NEW_PASSWORD, new2=None, **kwargs):
        data = {"old_password": old, "new_password1": new1, "new_password2": new1 if new2 is None else new2}
        return self.client.post(self.password_url(), data, **kwargs)

    def save_preferred_name(self, value, **extra):
        return self.client.post(self.account_url(), {"preferred_name": value, **extra}, follow=True)

    def log_in_through_login_page(self, client, email, password):
        return client.post(reverse("login"), {"email": email, "password": password})

    def assert_password_unchanged(self, user):
        fresh = self.reload(user)
        self.assertTrue(fresh.check_password(OLD_PASSWORD))
        self.assertFalse(fresh.check_password(NEW_PASSWORD))

    def assert_redirects_to_login(self, response):
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith(reverse("login")), response["Location"])


class MyAccountPageTests(PB23TestData):
    """P24 My account and P25 Change password are reachable by every role."""

    def test_every_role_can_open_both_pages(self):
        for user in self.everyone:
            self.client.force_login(user)
            for url in (self.account_url(), self.password_url()):
                with self.subTest(role=user.role, url=url):
                    self.assertEqual(self.client.get(url).status_code, 200)

    def test_dashboard_links_to_my_account(self):
        for user in self.everyone:
            self.client.force_login(user)
            with self.subTest(role=user.role):
                self.assertContains(self.client.get(self.dashboard_url(user)), self.account_url())

    def test_my_account_links_to_change_password(self):
        self.client.force_login(self.student)
        self.assertContains(self.client.get(self.account_url()), self.password_url())

    def test_my_account_shows_own_details_only(self):
        self.client.force_login(self.student)
        response = self.client.get(self.account_url())
        self.assertContains(response, "Grace")
        self.assertContains(response, "Hopper")
        self.assertContains(response, "grace.hopper@example.test")
        self.assertNotContains(response, "katherine.johnson@example.test")

    def test_pages_are_not_cached(self):
        self.client.force_login(self.student)
        for url in (self.account_url(), self.password_url()):
            with self.subTest(url=url):
                self.assertIn("no-store", self.client.get(url).get("Cache-Control", ""))


class ChangeOwnPasswordTests(PB23TestData):
    """Scenario 1: Change own password."""

    def setUp(self):
        self.client.force_login(self.student)

    def test_change_returns_to_my_account_with_a_message(self):
        response = self.change_password(follow=True)
        self.assertRedirects(response, self.account_url())
        self.assertContains(response, MSG_PASSWORD_CHANGED)

    def test_new_password_works_and_old_password_does_not(self):
        self.change_password()
        fresh = self.reload(self.student)
        self.assertTrue(fresh.check_password(NEW_PASSWORD))
        self.assertFalse(fresh.check_password(OLD_PASSWORD))

    def test_login_page_accepts_only_the_new_password(self):
        self.change_password()
        old_try = self.client_class()
        response = self.log_in_through_login_page(old_try, "grace.hopper@example.test", OLD_PASSWORD)
        self.assertNotEqual(response.status_code, 302)
        new_try = self.client_class()
        response = self.log_in_through_login_page(new_try, "grace.hopper@example.test", NEW_PASSWORD)
        self.assertRedirects(response, reverse("student_dashboard"), fetch_redirect_response=False)

    def test_user_stays_logged_in(self):
        self.change_password()
        self.assertEqual(self.client.get(self.account_url()).status_code, 200)
        self.assertEqual(self.client.get(reverse("student_dashboard")).status_code, 200)

    def test_other_sessions_are_logged_out(self):
        other_browser = self.client_class()
        other_browser.force_login(self.student)
        self.assertEqual(other_browser.get(self.account_url()).status_code, 200)

        self.change_password()

        self.assert_redirects_to_login(other_browser.get(self.account_url()))

    def test_every_role_can_change_their_password(self):
        for user in self.everyone:
            with self.subTest(role=user.role):
                self.client.force_login(user)
                self.change_password()
                self.assertTrue(self.reload(user).check_password(NEW_PASSWORD))

    def test_only_the_logged_in_users_password_changes(self):
        self.change_password()
        for user in (self.admin, self.lecturer, self.ta):
            self.assert_password_unchanged(user)


class WrongCurrentPasswordTests(PB23TestData):
    """Scenario 2: Wrong current password."""

    def setUp(self):
        self.client.force_login(self.student)

    def test_wrong_current_password_is_rejected(self):
        response = self.change_password(old="Not-my-password-9")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, MSG_WRONG_OLD_PASSWORD)
        self.assert_password_unchanged(self.student)

    def test_blank_current_password_is_rejected(self):
        response = self.change_password(old="")
        self.assertEqual(response.status_code, 200)
        self.assert_password_unchanged(self.student)

    def test_typed_passwords_are_not_shown_back(self):
        response = self.change_password(old="Not-my-password-9")
        self.assertNotContains(response, "Not-my-password-9")
        self.assertNotContains(response, NEW_PASSWORD)


class InvalidNewPasswordTests(PB23TestData):
    """Scenario 3: Invalid new password."""

    def setUp(self):
        self.client.force_login(self.student)

    def test_mismatched_passwords_are_rejected(self):
        response = self.change_password(new2="Different-Lighthouse-482")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, MSG_MISMATCH)
        self.assert_password_unchanged(self.student)

    def test_passwords_breaking_a_rule_are_rejected_with_the_reason(self):
        cases = {
            "abc12": "too short",
            "password1": "too common",
            "48213759362": "entirely numeric",
            "grace.hopper@example.test": "too similar",
        }
        for password, reason in cases.items():
            with self.subTest(password=password):
                response = self.change_password(new1=password)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, reason)
                self.assert_password_unchanged(self.student)

    def test_blank_new_password_is_rejected(self):
        response = self.change_password(new1="")
        self.assertEqual(response.status_code, 200)
        self.assert_password_unchanged(self.student)


class SetPreferredNameTests(PB23TestData):
    """Scenario 4: Set preferred name."""

    def setUp(self):
        self.client.force_login(self.student)

    def test_preferred_name_is_saved(self):
        response = self.save_preferred_name("Gigi")
        self.assertRedirects(response, self.account_url())
        self.assertContains(response, MSG_PREFERRED_SAVED)
        self.assertEqual(self.reload(self.student).preferred_name, "Gigi")

    def test_my_account_shows_the_current_preferred_name(self):
        self.save_preferred_name("Gigi")
        self.assertContains(self.client.get(self.account_url()), 'value="Gigi"')

    def test_dashboard_greets_with_preferred_name(self):
        self.save_preferred_name("Gigi")
        response = self.client.get(reverse("student_dashboard"))
        self.assertContains(response, "Gigi")
        self.assertNotContains(response, "Grace")

    def test_dashboard_greets_with_legal_first_name_when_none_is_set(self):
        self.assertContains(self.client.get(reverse("student_dashboard")), "Grace")

    def test_preferred_name_is_trimmed(self):
        self.save_preferred_name("   Amazing    Grace  ")
        self.assertEqual(self.reload(self.student).preferred_name, "Amazing Grace")

    def test_150_characters_is_allowed(self):
        self.save_preferred_name("G" * 150)
        self.assertEqual(self.reload(self.student).preferred_name, "G" * 150)

    def test_too_long_preferred_name_is_rejected(self):
        response = self.client.post(self.account_url(), {"preferred_name": "G" * 151})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, MSG_PREFERRED_TOO_LONG)
        self.assertEqual(self.reload(self.student).preferred_name, "")

    def test_every_role_can_set_a_preferred_name(self):
        for user in self.everyone:
            with self.subTest(role=user.role):
                self.client.force_login(user)
                self.save_preferred_name(f"Pref {user.role}")
                self.assertEqual(self.reload(user).preferred_name, f"Pref {user.role}")


class LegalNameCannotBeChangedTests(PB23TestData):
    """Scenario 5: Legal name cannot be changed."""

    def setUp(self):
        self.client.force_login(self.student)

    def test_legal_name_email_and_role_are_shown_read_only(self):
        response = self.client.get(self.account_url())
        self.assertContains(response, "Grace")
        self.assertContains(response, "Hopper")
        for field in ("first_name", "last_name", "email", "role"):
            with self.subTest(field=field):
                self.assertNotContains(response, f'name="{field}"')

    def test_posted_names_and_other_fields_are_ignored(self):
        self.save_preferred_name(
            "Gigi", first_name="Changed", last_name="Changed",
            email="changed@example.test", username="changed@example.test",
            role="admin", is_staff="on", is_superuser="on",
        )
        fresh = self.reload(self.student)
        self.assertEqual(fresh.preferred_name, "Gigi")
        self.assertEqual((fresh.first_name, fresh.last_name), ("Grace", "Hopper"))
        self.assertEqual((fresh.email, fresh.username), ("grace.hopper@example.test", "grace.hopper@example.test"))
        self.assertEqual(fresh.role, get_user_model().Role.STUDENT)
        self.assertFalse(fresh.is_staff or fresh.is_superuser)

    def test_preferred_name_does_not_replace_the_legal_name(self):
        self.save_preferred_name("Gigi")
        response = self.client.get(self.account_url())
        self.assertContains(response, "Grace")
        self.assertContains(response, "Hopper")


class ClearPreferredNameTests(PB23TestData):
    """Scenario 6: Clear preferred name."""

    def setUp(self):
        get_user_model().objects.filter(pk=self.student.pk).update(preferred_name="Gigi")
        self.client.force_login(self.student)

    def test_blank_preferred_name_clears_it(self):
        for blank in ("", "    "):
            with self.subTest(value=repr(blank)):
                get_user_model().objects.filter(pk=self.student.pk).update(preferred_name="Gigi")
                response = self.save_preferred_name(blank)
                self.assertContains(response, MSG_PREFERRED_REMOVED)
                self.assertEqual(self.reload(self.student).preferred_name, "")

    def test_legal_first_name_is_shown_again(self):
        self.save_preferred_name("")
        response = self.client.get(reverse("student_dashboard"))
        self.assertContains(response, "Grace")
        self.assertNotContains(response, "Gigi")


class NotLoggedInTests(PB23TestData):
    """Scenario 7: Not logged in."""

    def test_anonymous_user_goes_to_login(self):
        for url in (self.account_url(), self.password_url()):
            with self.subTest(url=url):
                self.assert_redirects_to_login(self.client.get(url))

    def test_anonymous_posts_change_nothing(self):
        self.assert_redirects_to_login(self.change_password())
        self.assert_redirects_to_login(self.client.post(self.account_url(), {"preferred_name": "Gigi"}))
        self.assert_password_unchanged(self.student)
        self.assertEqual(self.reload(self.student).preferred_name, "")

    def test_login_redirect_returns_to_the_page(self):
        response = self.client.get(self.account_url())
        query = parse_qs(urlparse(response["Location"]).query)
        self.assertEqual(query.get("next"), [self.account_url()])
