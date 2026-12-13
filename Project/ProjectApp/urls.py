from django.urls import path

from .views import CourseCreateView, CourseDeleteView, CourseDetailView, CourseListView, SectionCreateView


app_name = "courses"
urlpatterns = [
    path("", CourseListView.as_view(), name="list"),
    path("create/", CourseCreateView.as_view(), name="create"),
    path("<int:pk>/", CourseDetailView.as_view(), name="detail"),
    path("<int:pk>/sections/add/", SectionCreateView.as_view(), name="add_section"),
    path("<int:pk>/delete/", CourseDeleteView.as_view(), name="delete"),
]
