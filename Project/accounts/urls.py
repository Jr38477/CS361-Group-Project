from django.urls import path

from .views import (
    admin_dashboard,
    change_password,
    delete_account,
    edit_staff_account,
    home,
    lecturer_dashboard,
    login_view,
    logout_view,
    my_account,
    protected_view_example,
    student_dashboard,
    ta_dashboard,
)

urlpatterns = [
    path("", home, name="home"),
    path("login/", login_view, name="login"),
    path("logout/", logout_view, name="logout"),
    path("dashboard/admin/", admin_dashboard, name="admin_dashboard"),
    path("dashboard/lecturer/", lecturer_dashboard, name="lecturer_dashboard"),
    path("dashboard/ta/", ta_dashboard, name="ta_dashboard"),
    path("dashboard/student/", student_dashboard, name="student_dashboard"),
    path("protected/", protected_view_example, name="protected_view_example"),
    path("staff/delete/<int:user_id>/", delete_account, name="delete_account"),
    path("account/", my_account, name="my_account"),
    path("account/password/", change_password, name="change_password"),
    path("staff/<int:user_id>/edit/", edit_staff_account, name="edit_staff_account"),
]
