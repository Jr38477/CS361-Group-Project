from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse


class HomeAcceptanceTests(TestCase):
    """Client-facing home page scenarios."""

    def test_anonymous_home_offers_a_login_button(self):
        response = self.client.get(reverse("home"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "accounts/home.html")
        self.assertContains(response, "Log in")
        self.assertContains(response, reverse("login"))

    def test_logged_in_users_get_a_link_to_their_own_dashboard(self):
        for role, dashboard in (("student", "student_dashboard"), ("admin", "admin_dashboard")):
            with self.subTest(role=role):
                user = get_user_model().objects.create_user(
                    username=f"{role}@example.com",
                    email=f"{role}@example.com",
                    password="Safe-password-123",
                    role=role,
                )
                self.client.force_login(user)

                response = self.client.get(reverse("home"))

                self.assertContains(response, reverse(dashboard))
                self.assertNotContains(response, "Log in")

    def test_a_user_without_a_valid_role_gets_no_dashboard_link(self):
        user = get_user_model().objects.create_user(
            username="roleless@example.com",
            email="roleless@example.com",
            password="Safe-password-123",
        )
        self.client.force_login(user)

        response = self.client.get(reverse("home"))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "dashboard/")
        self.assertContains(response, reverse("login"))

    def test_the_brand_on_other_pages_links_home(self):
        response = self.client.get(reverse("login"))

        self.assertContains(response, f'href="{reverse("home")}"')

    def test_create_staff_account_page_links_to_the_dashboard(self):
        user = get_user_model().objects.create_superuser(
            username="admin@example.com",
            email="admin@example.com",
            password="Safe-password-123",
        )
        self.client.force_login(user)

        response = self.client.get(reverse("create_staff_account"))

        self.assertContains(response, ">Dashboard</a>")