"""PB-23 unit tests that use the database: set_preferred_name(), finish_password_change()
and Django's PasswordChangeForm with this project's password rules (LLD 3.1, 3.2, 4.2-4.4)."""

from django.contrib.auth import HASH_SESSION_KEY, get_user_model, login
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.sessions.backends.db import SessionStore
from django.core.exceptions import ValidationError
from django.test import RequestFactory, TestCase

from ... import services


OLD_PASSWORD = "Old-pass-361!"
NEW_PASSWORD = "Fresh-Lighthouse-482"


class PB23ServiceData(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.user = User.objects.create_user(
            username="grace.hopper@example.test", email="grace.hopper@example.test",
            password=OLD_PASSWORD, first_name="Grace", last_name="Hopper", role=User.Role.STUDENT,
        )
        cls.other = User.objects.create_user(
            username="ada.lovelace@example.test", email="ada.lovelace@example.test",
            password=OLD_PASSWORD, first_name="Ada", last_name="Lovelace", role=User.Role.STUDENT,
        )

    def reload(self, user):
        return get_user_model().objects.get(pk=user.pk)


class SetPreferredNameTests(PB23ServiceData):
    """3.1 set_preferred_name(user, value)"""

    def test_saves_and_returns_the_cleaned_name(self):
        self.assertEqual(services.set_preferred_name(self.user, "  Amazing   Grace "), "Amazing Grace")
        self.assertEqual(self.reload(self.user).preferred_name, "Amazing Grace")

    def test_blank_clears_the_preferred_name(self):
        get_user_model().objects.filter(pk=self.user.pk).update(preferred_name="Gigi")
        user = self.reload(self.user)
        self.assertEqual(services.set_preferred_name(user, "   "), "")
        self.assertEqual(self.reload(user).preferred_name, "")

    def test_too_long_name_saves_nothing(self):
        with self.assertRaises(ValidationError) as caught:
            services.set_preferred_name(self.user, "G" * 151)
        self.assertEqual(caught.exception.messages, [services.MSG_PREFERRED_NAME_TOO_LONG])
        self.assertEqual(self.reload(self.user).preferred_name, "")

    def test_only_the_preferred_name_is_written(self):
        user = self.reload(self.user)
        user.first_name, user.last_name, user.email, user.role = "Changed", "Changed", "x@example.test", "admin"
        services.set_preferred_name(user, "Gigi")
        fresh = self.reload(user)
        self.assertEqual(fresh.preferred_name, "Gigi")
        self.assertEqual((fresh.first_name, fresh.last_name), ("Grace", "Hopper"))
        self.assertEqual(fresh.email, "grace.hopper@example.test")
        self.assertEqual(fresh.role, get_user_model().Role.STUDENT)

    def test_other_users_are_not_touched(self):
        services.set_preferred_name(self.user, "Gigi")
        self.assertEqual(self.reload(self.other).preferred_name, "")


class FinishPasswordChangeTests(PB23ServiceData):
    """3.2 finish_password_change(request, form)"""

    def logged_in_request(self, user):
        request = RequestFactory().post("/account/password/")
        request.session = SessionStore()
        request.user = user
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        return request

    def valid_form(self, user, new=NEW_PASSWORD):
        form = PasswordChangeForm(user, {"old_password": OLD_PASSWORD, "new_password1": new, "new_password2": new})
        self.assertTrue(form.is_valid(), form.errors)
        return form

    def test_saves_the_new_password(self):
        user = self.reload(self.user)
        request = self.logged_in_request(user)
        returned = services.finish_password_change(request, self.valid_form(user))
        self.assertEqual(returned.pk, user.pk)
        fresh = self.reload(user)
        self.assertTrue(fresh.check_password(NEW_PASSWORD))
        self.assertFalse(fresh.check_password(OLD_PASSWORD))

    def test_keeps_the_current_session_valid(self):
        user = self.reload(self.user)
        request = self.logged_in_request(user)
        hash_before = request.session[HASH_SESSION_KEY]
        services.finish_password_change(request, self.valid_form(user))
        self.assertNotEqual(request.session[HASH_SESSION_KEY], hash_before)
        self.assertEqual(request.session[HASH_SESSION_KEY], self.reload(user).get_session_auth_hash())

    def test_other_sessions_no_longer_match(self):
        user = self.reload(self.user)
        other_session_hash = self.logged_in_request(user).session[HASH_SESSION_KEY]
        services.finish_password_change(self.logged_in_request(user), self.valid_form(user))
        self.assertNotEqual(other_session_hash, self.reload(user).get_session_auth_hash())

    def test_plain_password_is_not_stored(self):
        user = self.reload(self.user)
        services.finish_password_change(self.logged_in_request(user), self.valid_form(user))
        self.assertNotIn(NEW_PASSWORD, self.reload(user).password)


class PasswordChangeFormRulesTests(PB23ServiceData):
    """4.2-4.4 Django's PasswordChangeForm with the project's AUTH_PASSWORD_VALIDATORS."""

    def form(self, old=OLD_PASSWORD, new1=NEW_PASSWORD, new2=None):
        return PasswordChangeForm(self.reload(self.user), {
            "old_password": old, "new_password1": new1, "new_password2": new1 if new2 is None else new2,
        })

    def test_valid_change_passes(self):
        self.assertTrue(self.form().is_valid())

    def test_wrong_current_password_is_rejected(self):
        form = self.form(old="Not-my-password-9")
        self.assertFalse(form.is_valid())
        self.assertIn("old_password", form.errors)

    def test_mismatched_new_passwords_are_rejected(self):
        form = self.form(new2="Different-Lighthouse-482")
        self.assertFalse(form.is_valid())
        self.assertIn("new_password2", form.errors)

    def test_each_project_password_rule_is_applied(self):
        cases = {
            "abc12": "too short",
            "password1": "too common",
            "48213759362": "entirely numeric",
            "grace.hopper@example.test": "too similar",
        }
        for password, reason in cases.items():
            with self.subTest(password=password):
                form = self.form(new1=password)
                self.assertFalse(form.is_valid())
                self.assertIn(reason, " ".join(form.errors["new_password2"]))

    def test_invalid_form_changes_nothing(self):
        form = self.form(old="Not-my-password-9")
        form.is_valid()
        self.assertTrue(self.reload(self.user).check_password(OLD_PASSWORD))
