"""
Acceptance tests for PB-05: Edit account information.

    As an administrator, I want to edit account information so that
    user records can be kept accurate.

Scope of PB-05: an administrator edits THEIR OWN account.  The system-wide
permission rule is: administrators may edit any account, instructors may edit
student accounts, everyone else only their own.  Other backlog items test those
other editing cases; here we only prove the rule PROTECTS the administrator's
account from users who may not edit it.

Conventions
  * tests/acceptance/ (not tests/unit/): these exercise whole pages.
  * One file per user story; one TestCase class for the story; one test method
    per scenario (several where a scenario has several cases).
  * Every request is made with self.client.get() or self.client.post().
  * Message text is the exact text from the High Level Design, page "Edit Account".

Adapt the CONFIG block if your names differ:
  model accounts.models.Account (name, email, role); URL names below.
"""
from unittest import mock

from django.db import DatabaseError
from django.test import TestCase
from django.urls import reverse

from accounts.models import Account

# ----------------------------------------------------------------- CONFIG
URL_EDIT = "edit_account"      # takes the account pk
URL_LIST = "account_list"
URL_HOME = "home"
URL_LOGIN = "login"

MSG_UPDATED = "Account updated."
MSG_NOT_FOUND = "Account could not be found."
MSG_SAVE_FAILED = "unsuccessful edits try again later"
MSG_BAD_EMAIL = "Enter a valid email address."
MSG_DUPLICATE_EMAIL = "Email already in use."
MSG_BAD_ROLE = "Select a valid role."
MSG_NOT_ALLOWED = "You are not allowed to edit that account."

ORIGINAL = ("Dana Lee", "admin@uni.edu", "administrator")


def missing(*fields):
    return "Missing field: " + ", ".join(fields) + "."


def make_account(email, name, role):
    """Create an account; change this one helper if your model differs."""
    return Account.objects.create_user(
        username=email, email=email, password="pw-12345", name=name, role=role
    )


def edit_url(pk):
    return reverse(URL_EDIT, args=[pk])


def snapshot():
    """Every stored account as plain tuples, to prove 'nothing changed'."""
    return list(Account.objects.order_by("pk").values_list("pk", "name", "email", "role"))


class EditAccountAcceptanceTests(TestCase):
    """PB-05 acceptance criteria: an administrator edits their own account."""

    NO_SUCH_ID = 987654

    @classmethod
    def setUpTestData(cls):
        cls.admin = make_account("admin@uni.edu", "Dana Lee", "administrator")   # logged in, edits self
        cls.other_admin = make_account("pat@uni.edu", "Pat Kim", "administrator")
        cls.instructor = make_account("pat.i@uni.edu", "Ira Pell", "instructor")
        cls.ta = make_account("lee@uni.edu", "Lee Wu", "ta")
        cls.student = make_account("stu@uni.edu", "Stu Dent", "student")

    def setUp(self):
        # Given the administrator is logged in
        self.client.force_login(self.admin)
        self.url = edit_url(self.admin.pk)

    # ---------------------------------------------------------- helpers
    def valid_changes(self, **override):
        data = {"name": "Dana Q. Lee", "email": "dana@uni.edu", "role": "administrator"}
        data.update(override)
        return data

    def assertOwnAccountUnchanged(self):
        self.admin.refresh_from_db()
        self.assertEqual((self.admin.name, self.admin.email, self.admin.role), ORIGINAL)

    # ======================================================== GET requests
    def test_get_edit_page_shows_form_with_the_administrators_current_information(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        for current in ORIGINAL:
            self.assertContains(response, current)

    # ============================ Scenario: successfully edit an account
    def test_successful_edit_is_stored_and_account_displays_updated_information(self):
        # When the administrator changes valid information and saves
        response = self.client.post(self.url, self.valid_changes())

        # Then the updated information is stored
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.name, "Dana Q. Lee")
        self.assertEqual(self.admin.email, "dana@uni.edu")
        self.assertEqual(self.admin.role, "administrator")

        # And the account displays the updated information, with the success message
        self.assertRedirects(response, reverse(URL_LIST), fetch_redirect_response=False)
        listing = self.client.get(reverse(URL_LIST))
        self.assertContains(listing, "Dana Q. Lee")
        self.assertContains(listing, "dana@uni.edu")
        self.assertNotContains(listing, "admin@uni.edu")
        self.assertContains(listing, MSG_UPDATED)

        edit_page = self.client.get(self.url)
        self.assertContains(edit_page, "Dana Q. Lee")
        self.assertContains(edit_page, "dana@uni.edu")

    def test_successful_edit_leaves_every_other_account_untouched(self):
        before = [row for row in snapshot() if row[0] != self.admin.pk]
        self.client.post(self.url, self.valid_changes())
        after = [row for row in snapshot() if row[0] != self.admin.pk]
        self.assertEqual(before, after)

    # ========================== Scenario: unsuccessfully edit an account
    def test_failed_save_stores_nothing_and_shows_try_again_later_popup(self):
        # When valid changes are submitted but the save fails
        with mock.patch.object(Account, "save", side_effect=DatabaseError("down")):
            response = self.client.post(self.url, self.valid_changes())

        # Then the information is not stored
        self.assertOwnAccountUnchanged()
        # And a pop-up says "unsuccessful edits try again later" (no redirect)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, MSG_SAVE_FAILED)
        self.assertNotContains(response, MSG_UPDATED)

    # ============================== Scenario: account does not exist
    def test_get_of_nonexistent_account_redirects_to_list_with_not_found_message(self):
        before = snapshot()
        response = self.client.get(edit_url(self.NO_SUCH_ID))
        self.assertRedirects(response, reverse(URL_LIST), fetch_redirect_response=False)
        self.assertContains(self.client.get(reverse(URL_LIST)), MSG_NOT_FOUND)
        self.assertEqual(snapshot(), before)

    def test_post_to_nonexistent_account_changes_nothing_and_reports_not_found(self):
        before = snapshot()
        response = self.client.post(edit_url(self.NO_SUCH_ID), self.valid_changes())
        # Then no account information is changed
        self.assertEqual(snapshot(), before)
        # And the administrator is informed the account could not be found
        self.assertRedirects(response, reverse(URL_LIST), fetch_redirect_response=False)
        self.assertContains(self.client.get(reverse(URL_LIST)), MSG_NOT_FOUND)

    # ========================== Scenario: fields are left blank (invalid data)
    def test_each_blank_field_is_rejected_with_exact_missing_field_message(self):
        for field in ("name", "email", "role"):
            for blank in ("", "   "):
                with self.subTest(field=field, value=repr(blank)):
                    response = self.client.post(self.url, self.valid_changes(**{field: blank}))
                    # Then the account is unsuccessfully edited (page re-shown, no redirect)
                    self.assertEqual(response.status_code, 200)
                    self.assertOwnAccountUnchanged()
                    # And a "missing field" pop-up is given
                    self.assertContains(response, missing(field))
                    self.assertNotContains(response, MSG_UPDATED)

    def test_several_blank_fields_are_all_named_in_order(self):
        response = self.client.post(self.url, {"name": "", "email": "dana@uni.edu", "role": ""})
        self.assertOwnAccountUnchanged()
        self.assertContains(response, missing("name", "role"))

    def test_all_fields_blank_names_every_field(self):
        response = self.client.post(self.url, {"name": "", "email": "", "role": ""})
        self.assertOwnAccountUnchanged()
        self.assertContains(response, missing("name", "email", "role"))

    # ------------------ other invalid data ("valid account information")
    def test_malformed_email_is_rejected_with_message_and_not_stored(self):
        response = self.client.post(self.url, self.valid_changes(email="not-an-email"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, MSG_BAD_EMAIL)
        self.assertOwnAccountUnchanged()

    def test_email_used_by_another_account_is_rejected_with_message_and_not_stored(self):
        response = self.client.post(self.url, self.valid_changes(email=self.other_admin.email))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, MSG_DUPLICATE_EMAIL)
        self.assertOwnAccountUnchanged()
        self.other_admin.refresh_from_db()
        self.assertEqual(self.other_admin.email, "pat@uni.edu")

    def test_role_other_than_administrator_is_rejected_so_admin_cannot_demote_self(self):
        response = self.client.post(self.url, self.valid_changes(role="ta"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, MSG_BAD_ROLE)
        self.assertOwnAccountUnchanged()

    def test_account_list_links_to_the_administrators_own_edit_page(self):
        listing = self.client.get(reverse(URL_LIST))
        self.assertEqual(listing.status_code, 200)
        self.assertContains(listing, self.url)

    # ================== Given the administrator is logged in: login restrictions
    def test_users_who_may_not_edit_the_administrator_are_refused_on_get_and_post(self):
        # instructors may edit students only; ta and student may edit only themselves
        for user in (self.instructor, self.ta, self.student):
            for method in ("get", "post"):
                with self.subTest(role=user.role, method=method):
                    self.client.force_login(user)
                    if method == "get":
                        response = self.client.get(self.url)
                    else:
                        response = self.client.post(self.url, self.valid_changes(name="Hacked"))
                    self.assertRedirects(response, reverse(URL_HOME), fetch_redirect_response=False)
                    self.assertContains(self.client.get(reverse(URL_HOME)), MSG_NOT_ALLOWED)
                    self.assertOwnAccountUnchanged()

    def test_anonymous_user_is_redirected_to_login_on_get_and_post(self):
        self.client.logout()
        expected = f"{reverse(URL_LOGIN)}?next={self.url}"
        for method in ("get", "post"):
            with self.subTest(method=method):
                if method == "get":
                    response = self.client.get(self.url)
                else:
                    response = self.client.post(self.url, self.valid_changes())
                self.assertRedirects(response, expected, fetch_redirect_response=False)
                self.assertOwnAccountUnchanged()
