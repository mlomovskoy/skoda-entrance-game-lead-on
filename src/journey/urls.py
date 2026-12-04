from django.urls import path

from . import views


app_name = "journey"

urlpatterns = [
    path("", views.home, name="home"),
    path("missions/<int:mission_id>/toggle/", views.toggle_mission, name="toggle_mission"),
    path("levels/create/", views.create_personalized_level, name="create_level"),
    path("library/", views.library, name="library"),
    path("library/documents/<str:document_id>/", views.document_detail, name="document_detail"),
    path("library/documents/<str:document_id>/download/", views.document_download, name="document_download"),
    path("library/<slug:slug>/", views.resource_detail, name="resource_detail"),
    path("competition/", views.competition, name="competition"),
    path("competition/learners/<int:user_id>/", views.competitor_profile, name="competitor_profile"),
    path("ask/", views.ask_lea, name="ask_lea"),
]
