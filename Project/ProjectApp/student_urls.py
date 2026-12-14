from django.urls import path

from .student_views import EditStudentView, ResetStudentPasswordView, StudentListView

urlpatterns = [
    path("", StudentListView.as_view(), name="students"),
    path("<int:student_id>/edit/", EditStudentView.as_view(), name="edit_student"),
    path("<int:student_id>/password/", ResetStudentPasswordView.as_view(), name="reset_student_password"),
]
