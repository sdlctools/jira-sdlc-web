from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .ask_views import RunAskView, RunAsksView
from .auth_views import LoginView, LogoutView, SessionView
from .profile_views import ProfilesView, ProfileView
from .views import (
    CommitViewSet,
    ConversationViewSet,
    EventViewSet,
    JiraIssueViewSet,
    OverviewView,
    ProjectViewSet,
    ResourcesView,
)

router = DefaultRouter()
router.register("projects", ProjectViewSet, basename="project")
router.register("commits", CommitViewSet, basename="commit")
router.register("issues", JiraIssueViewSet, basename="issue")
router.register("conversations", ConversationViewSet, basename="conversation")
router.register("events", EventViewSet, basename="event")

urlpatterns = [
    path("overview/", OverviewView.as_view(), name="overview"),
    path("resources/", ResourcesView.as_view(), name="resources"),
    path("profiles/", ProfilesView.as_view(), name="profiles"),
    path("profiles/<int:profile_id>/", ProfileView.as_view(), name="profile"),
    path("auth/session/", SessionView.as_view(), name="auth-session"),
    path("auth/login/", LoginView.as_view(), name="auth-login"),
    path("auth/logout/", LogoutView.as_view(), name="auth-logout"),
    path("setup-runs/<int:run_id>/asks/", RunAsksView.as_view(), name="run-asks"),
    path("setup-runs/<int:run_id>/asks/<int:ask_id>/", RunAskView.as_view(), name="run-ask"),
    path("", include(router.urls)),
]
