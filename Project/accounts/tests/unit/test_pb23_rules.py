"""PB-23 unit tests that need no database: the new field, display_name(), the preferred-name
rule and PreferredNameForm (LLD 1.2, 1.3, 2.1, 2.2, 4.1)."""

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from ... import forms as account_forms
from ... import services


def make_user(**fields):
    User = get_user_model()
    values = {"username": "grace.hopper@example.test", "email": "grace.hopper@example.test",
              "first_name": "Grace", "last_name": "Hopper", "role": User.Role.STUDENT}
    return User(**(values | fields))


class MessageConstantTests(SimpleTestCase):
    def test_messages_match_the_design(self):
        expected = {
            "MSG_PREFERRED_NAME_TOO_LONG": "Preferred name can be at most 150 characters.",
            "MSG_PREFERRED_NAME_SAVED": "Your preferred name was saved.",
            "MSG_PREFERRED_NAME_REMOVED": "Your preferred name was removed.",
            "MSG_PASSWORD_CHANGED": "Your password was changed.",
        }
        for name, message in expected.items():
            with self.subTest(constant=name):
                self.assertEqual(getattr(services, name), message)


class PreferredNameFieldTests(SimpleTestCase):
    """1.2 User.preferred_name"""

    def test_field_is_an_optional_150_character_text_field(self):
        field = get_user_model()._meta.get_field("preferred_name")
        self.assertEqual(field.get_internal_type(), "CharField")
        self.assertEqual(field.max_length, 150)
        self.assertTrue(field.blank)
        self.assertFalse(field.null)
        self.assertEqual(field.default, "")

    def test_new_user_has_no_preferred_name(self):
        self.assertEqual(make_user().preferred_name, "")


class DisplayNameTests(SimpleTestCase):
    """1.3 User.display_name()"""

    def test_uses_the_preferred_name_when_set(self):
        self.assertEqual(make_user(preferred_name="Gigi").display_name(), "Gigi")

    def test_falls_back_to_the_legal_first_name(self):
        self.assertEqual(make_user(preferred_name="").display_name(), "Grace")

    def test_falls_back_to_the_email_when_there_is_no_first_name(self):
        self.assertEqual(make_user(first_name="").display_name(), "grace.hopper@example.test")

    def test_never_uses_the_last_name_alone(self):
        self.assertNotEqual(make_user(first_name="").display_name(), "Hopper")


class NormalizePreferredNameTests(SimpleTestCase):
    """2.2 normalize_preferred_name(value)"""

    def test_trims_ends_and_collapses_inner_spaces(self):
        self.assertEqual(services.normalize_preferred_name("  Amazing \t  Grace  "), "Amazing Grace")

    def test_keeps_a_normal_name_unchanged(self):
        self.assertEqual(services.normalize_preferred_name("Gigi O'Neil-Smith"), "Gigi O'Neil-Smith")

    def test_blank_means_no_preferred_name(self):
        for value in ("", "   ", "\t\n", None):
            with self.subTest(value=value):
                self.assertEqual(services.normalize_preferred_name(value), "")

    def test_150_characters_is_allowed(self):
        self.assertEqual(services.normalize_preferred_name("G" * 150), "G" * 150)

    def test_151_characters_is_rejected(self):
        with self.assertRaises(ValidationError) as caught:
            services.normalize_preferred_name("G" * 151)
        self.assertEqual(caught.exception.messages, [services.MSG_PREFERRED_NAME_TOO_LONG])

    def test_length_is_checked_after_cleaning(self):
        self.assertEqual(services.normalize_preferred_name("   " + "G" * 150 + "   "), "G" * 150)


class PreferredNameFormTests(SimpleTestCase):
    """4.1 PreferredNameForm"""

    def test_has_only_the_preferred_name_field(self):
        self.assertEqual(list(account_forms.PreferredNameForm().fields), ["preferred_name"])

    def test_preferred_name_is_optional(self):
        form = account_forms.PreferredNameForm({"preferred_name": ""})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["preferred_name"], "")

    def test_cleans_the_name_with_the_shared_rule(self):
        form = account_forms.PreferredNameForm({"preferred_name": "  Amazing   Grace "})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["preferred_name"], "Amazing Grace")

    def test_too_long_name_gets_the_design_message(self):
        form = account_forms.PreferredNameForm({"preferred_name": "G" * 151})
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["preferred_name"], [services.MSG_PREFERRED_NAME_TOO_LONG])

    def test_name_that_is_short_enough_after_cleaning_is_accepted(self):
        form = account_forms.PreferredNameForm({"preferred_name": "  " + "G" * 150 + "    "})
        self.assertTrue(form.is_valid(), form.errors)

    def test_other_posted_fields_are_ignored(self):
        form = account_forms.PreferredNameForm({
            "preferred_name": "Gigi", "first_name": "Changed", "last_name": "Changed",
            "email": "changed@example.test", "role": "admin", "is_superuser": "on",
        })
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data, {"preferred_name": "Gigi"})
