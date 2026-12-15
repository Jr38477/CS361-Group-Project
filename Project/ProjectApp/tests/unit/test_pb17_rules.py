"""PB-17 unit tests for the validation rules in services.py (LLD Part 2). No database."""

import string
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from ... import services


class MessageConstantTests(SimpleTestCase):
    def test_messages_match_the_design(self):
        expected = {
            "MSG_EMAIL_REQUIRED": "Email is required.",
            "MSG_EMAIL_INVALID": "Enter a valid email address.",
            "MSG_EMAIL_TAKEN": "Another account already uses this email.",
            "MSG_CONFIRM_RESET": "Check the box to confirm the password reset.",
            "MSG_NOT_YOUR_STUDENT": "You can only manage students in the courses you teach.",
            "MSG_STUDENT_UPDATED": "Student account updated.",
            "MSG_PASSWORD_SHOWN_ONCE": "Give this password to the student privately. It will not be shown again.",
        }
        for name, message in expected.items():
            with self.subTest(constant=name):
                self.assertEqual(getattr(services, name), message)


class NormalizeLegalNameTests(SimpleTestCase):
    """2.2 normalize_legal_name(value, label)"""

    def test_trims_ends_and_collapses_inner_spaces(self):
        self.assertEqual(services.normalize_legal_name("  Grace   Brewster \t", "First name"), "Grace Brewster")

    def test_keeps_a_normal_name_unchanged(self):
        self.assertEqual(services.normalize_legal_name("O'Neil-Smith", "Last name"), "O'Neil-Smith")

    def test_blank_name_uses_the_label_in_the_message(self):
        for value in ("", "   ", "\t\n", None):
            for label in ("First name", "Last name"):
                with self.subTest(value=value, label=label):
                    with self.assertRaises(ValidationError) as caught:
                        services.normalize_legal_name(value, label)
                    self.assertEqual(caught.exception.messages, [f"{label} is required."])

    def test_150_characters_is_allowed(self):
        self.assertEqual(services.normalize_legal_name("a" * 150, "First name"), "a" * 150)

    def test_151_characters_is_rejected(self):
        with self.assertRaises(ValidationError) as caught:
            services.normalize_legal_name("a" * 151, "Last name")
        self.assertEqual(caught.exception.messages, ["Last name can be at most 150 characters."])

    def test_length_is_checked_after_trimming(self):
        self.assertEqual(services.normalize_legal_name("  " + "a" * 150 + "  ", "First name"), "a" * 150)


class NormalizeEmailTests(SimpleTestCase):
    """2.3 normalize_email(value)"""

    def test_trims_and_lowercases(self):
        self.assertEqual(services.normalize_email("  Grace.Hopper@Example.TEST "), "grace.hopper@example.test")

    def test_blank_email_is_required(self):
        for value in ("", "   ", None):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError) as caught:
                    services.normalize_email(value)
                self.assertEqual(caught.exception.messages, [services.MSG_EMAIL_REQUIRED])

    def test_malformed_email_is_invalid(self):
        for value in ("not-an-email", "grace@", "@example.test", "grace hopper@example.test", "grace@@example.test"):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError) as caught:
                    services.normalize_email(value)
                self.assertEqual(caught.exception.messages, [services.MSG_EMAIL_INVALID])

    def test_email_over_254_characters_is_invalid(self):
        too_long = "a" * 64 + "@" + "b" * 63 + "." + "c" * 63 + "." + "d" * 63 + ".test"
        self.assertGreater(len(too_long), 254)
        with self.assertRaises(ValidationError) as caught:
            services.normalize_email(too_long)
        self.assertEqual(caught.exception.messages, [services.MSG_EMAIL_INVALID])


class ValidateResetConfirmedTests(SimpleTestCase):
    """2.4 validate_reset_confirmed(confirm)"""

    def test_ticked_box_passes(self):
        self.assertIsNone(services.validate_reset_confirmed(True))

    def test_unticked_box_is_rejected(self):
        for value in (False, None, ""):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError) as caught:
                    services.validate_reset_confirmed(value)
                self.assertEqual(caught.exception.messages, [services.MSG_CONFIRM_RESET])


class GeneratePasswordTests(SimpleTestCase):
    """2.5 generate_password(student)"""

    LOOK_ALIKES = set("0O1lI")
    ALLOWED = set(string.ascii_letters + string.digits) - LOOK_ALIKES

    def setUp(self):
        User = get_user_model()
        self.student = User(
            username="grace.hopper@example.test", email="grace.hopper@example.test",
            first_name="Grace", last_name="Hopper", role=User.Role.STUDENT,
        )

    def test_password_is_16_characters_without_look_alikes(self):
        password = services.generate_password(self.student)
        self.assertEqual(len(password), 16)
        self.assertTrue(set(password) <= self.ALLOWED, f"unexpected characters in {password!r}")

    def test_password_passes_the_project_password_rules(self):
        password = services.generate_password(self.student)
        validate_password(password, self.student)  # raises if it does not pass

    def test_passwords_are_random(self):
        passwords = {services.generate_password(self.student) for _ in range(20)}
        self.assertEqual(len(passwords), 20)

    def test_gives_up_after_five_failed_tries(self):
        with mock.patch.object(services, "validate_password", side_effect=ValidationError("too similar")) as check:
            with self.assertRaises(RuntimeError):
                services.generate_password(self.student)
        self.assertEqual(check.call_count, 5)

    def test_retries_until_a_password_passes(self):
        results = [ValidationError("too similar"), ValidationError("too common"), None]
        with mock.patch.object(services, "validate_password", side_effect=results) as check:
            password = services.generate_password(self.student)
        self.assertEqual(check.call_count, 3)
        self.assertEqual(len(password), 16)
