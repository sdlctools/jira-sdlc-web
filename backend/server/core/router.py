from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .auth_views import LoginView, LogoutView, SessionView
from .views import (
    CommitViewSet,
    ConversationViewSet,
    EventViewSet,
    JiraIssueViewSet,
    OverviewView,
    ProjectViewSet,
)

router = DefaultRouter()
router.register("projects", ProjectViewSet, basename="project")
router.register("commits", CommitViewSet, basename="commit")
router.register("issues", JiraIssueViewSet, basename="issue")
router.register("conversations", ConversationViewSet, basename="conversation")
router.register("events", EventViewSet, basename="event")

urlpatterns = [
    path("overview/", OverviewView.as_view(), name="overview"),
    path("auth/session/", SessionView.as_view(), name="auth-session"),
    path("auth/login/", LoginView.as_view(), name="auth-login"),
    path("auth/logout/", LogoutView.as_view(), name="auth-logout"),
    path("", include(router.urls)),
]
