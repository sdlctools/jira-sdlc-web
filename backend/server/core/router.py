from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .agent_views import (AgentExchangeView, AgentMeView, AgentRenewView, AgentRunsView, AgentSessionRevokeView, AgentSessionsView, LeadAwayView,
                          LeadBriefView, LeadDetailView, LeadHandoverRunView, LeadHandoverView, LeadInstructionsView, LeadThreadCloseView,
                          LeadThreadReopenView, LeadThreadsSeenView, LeadThreadsView, LeadThreadView, LeadView, RecapView)
from .ask_views import RunAskView, RunAsksView
from .auth_views import LoginView, LogoutView, SessionView
from .backlog_views import IdeaQuestionsView
from .credential_views import CredentialProfilesView, CredentialProfileView
from .epic_views import EpicJiraView, EpicLinksView, EpicView, ProjectEpicsView
from .entry_views import EntryConfirmView
from .job_views import (JobAgentsView, JobCancelView, JobKindCheckView, JobKindsView, JobKindView, JobProposeView,
                        JobReportView, JobRetryView, JobReviseView, JobRunPlanView, JobsView, JobTakeOverView,
                        JobResumeView, JobView, JobWipeEnvironmentView, ProjectJobsView)
from .login_request_views import (LoginRequestAnswerView, LoginRequestCollectView, LoginRequestStateView,
                                  LoginRequestsView, LoginRequestView)
from .machine_job_views import (MachineCardAnswerView, MachineJobCancelView, MachineJobRetryView, MachineJobsView,
                                MachineJobView, MachinesView, ProjectMachineJobsView)
from .price_views import PricesView
from .qa_views import QaSettingView, RunEvidence, RunEvidenceFile
from .profile_views import ProfilesView, ProfileView, TeamsView, TeamView
from .station_views import StationCheckView, StationRepairView, StationsView, StationView, ThisStationView
from .stream_views import EventsStream, RunDetail, RunStream
from .story_views import StoryCommandView, StoryCutView, StoryEdgesView, StoryReadView, StoryStartView, StoryView
from .views import (
    ActiveView,
    CommitViewSet,
    ConversationViewSet,
    EventViewSet,
    IssueMergeView,
    IssueTimelineView,
    IssueWorkView,
    PlaygroundAgentsView,
    PlaygroundAgentView,
    PlaygroundChatFile,
    PlaygroundChatView,
    JiraIssueViewSet,
    LandingDetailView,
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
    path("active/", ActiveView.as_view(), name="active"),
    # Before the router's issues/<key>/: an issue the Jira sync hasn't seen yet still has its work read.
    path("issues/<str:key>/work/", IssueWorkView.as_view(), name="issue-work"),
    path("issues/<str:key>/merge/", IssueMergeView.as_view(), name="issue-merge"),
    path("landings/<int:landing_id>/", LandingDetailView.as_view(), name="landing-detail"),  # JSW-116: jsw wait --landing
    path("issues/<str:key>/timeline/", IssueTimelineView.as_view(), name="issue-timeline"),
    path("playgrounds/<int:instance_id>/chat/", PlaygroundChatView.as_view(), name="playground-chat"),  # JSW-124
    path("playgrounds/<int:instance_id>/chat/files/<int:file_id>/", PlaygroundChatFile.as_view(),
         name="playground-chat-file"),
    path("playgrounds/<int:instance_id>/agents/", PlaygroundAgentsView.as_view(), name="playground-agents"),
    path("playgrounds/<int:instance_id>/agents/<str:agent_id>/", PlaygroundAgentView.as_view(), name="playground-agent"),
    path("entries/<int:entry_id>/confirm/", EntryConfirmView.as_view(), name="entry-confirm"),  # JSW-92
    path("stories/<str:key>/", StoryView.as_view(), name="story"),  # JSW-73
    path("stories/<str:key>/read/", StoryReadView.as_view(), name="story-read"),
    path("stories/<str:key>/edges/", StoryEdgesView.as_view(), name="story-edges"),
    path("stories/<str:key>/commands/", StoryCommandView.as_view(), name="story-commands"),  # JSW-92
    path("stories/<str:key>/cut/", StoryCutView.as_view(), name="story-cut"),
    path("stories/<str:key>/features/<str:feature>/start/", StoryStartView.as_view(), name="story-start"),
    path("projects/<str:slug>/epics/", ProjectEpicsView.as_view(), name="project-epics"),  # JSW-76
    path("epics/<str:key>/", EpicView.as_view(), name="epic"),
    path("epics/<str:key>/jira/", EpicJiraView.as_view(), name="epic-jira"),
    path("epics/<str:key>/links/", EpicLinksView.as_view(), name="epic-links"),
    path("resources/", ResourcesView.as_view(), name="resources"),
    path("ideas/questions/", IdeaQuestionsView.as_view(), name="idea-questions"),  # JSW-52
    path("profiles/", ProfilesView.as_view(), name="profiles"),
    path("profiles/<int:profile_id>/", ProfileView.as_view(), name="profile"),
    path("teams/", TeamsView.as_view(), name="teams"),  # JSW-61
    path("teams/<int:team_id>/", TeamView.as_view(), name="team"),
    path("credential-profiles/", CredentialProfilesView.as_view(), name="credential-profiles"),
    path("credential-profiles/<str:name>/", CredentialProfileView.as_view(), name="credential-profile"),
    path("prices/", PricesView.as_view(), name="prices"),
    path("qa-setting/", QaSettingView.as_view(), name="qa-setting"),  # JSW-51
    path("auth/session/", SessionView.as_view(), name="auth-session"),
    path("auth/login/", LoginView.as_view(), name="auth-login"),
    path("auth/logout/", LogoutView.as_view(), name="auth-logout"),
    path("agent/sessions/", AgentSessionsView.as_view(), name="agent-sessions"),
    path("agent/sessions/<int:session_id>/revoke/", AgentSessionRevokeView.as_view(), name="agent-session-revoke"),
    path("agent/exchange/", AgentExchangeView.as_view(), name="agent-exchange"),
    path("agent/renew/", AgentRenewView.as_view(), name="agent-renew"),
    # Signing in by a link the user approves (backlog item 49); a request's id is hex, so never "state" or "collect".
    path("agent/requests/", LoginRequestsView.as_view(), name="agent-requests"),
    path("agent/requests/state/", LoginRequestStateView.as_view(), name="agent-request-state"),
    path("agent/requests/collect/", LoginRequestCollectView.as_view(), name="agent-request-collect"),
    path("agent/requests/<str:public_id>/", LoginRequestView.as_view(), name="agent-request"),
    path("agent/requests/<str:public_id>/allow/", LoginRequestAnswerView.as_view(), name="agent-request-allow"),
    path("agent/requests/<str:public_id>/deny/", LoginRequestAnswerView.as_view(allow=False), name="agent-request-deny"),
    path("agent/me/", AgentMeView.as_view(), name="agent-me"),
    path("agent/runs/", AgentRunsView.as_view(), name="agent-runs"),  # JSW-111: jsw wait --mine
    path("agent/lead/", LeadView.as_view(), name="agent-lead"),  # JSW-55
    path("agent/lead/away/", LeadAwayView.as_view(), name="agent-lead-away"),
    # JSW-56: the standing instructions, the handover brief, a lead's detail and its late handover, the recap.
    path("agent/lead/instructions/", LeadInstructionsView.as_view(), name="agent-lead-instructions"),
    path("agent/lead/handover/", LeadHandoverView.as_view(), name="agent-lead-handover"),
    # Backlog 992: the lead's open threads (core.lead_threads).
    path("agent/lead/threads/", LeadThreadsView.as_view(), name="agent-lead-threads"),
    path("agent/lead/threads/seen/", LeadThreadsSeenView.as_view(), name="agent-lead-threads-seen"),
    path("agent/lead/threads/<int:thread_id>/", LeadThreadView.as_view(), name="agent-lead-thread"),
    path("agent/lead/threads/<int:thread_id>/close/", LeadThreadCloseView.as_view(), name="agent-lead-thread-close"),
    path("agent/lead/threads/<int:thread_id>/reopen/", LeadThreadReopenView.as_view(), name="agent-lead-thread-reopen"),
    path("agent/lead/<int:session_id>/", LeadDetailView.as_view(), name="agent-lead-detail"),
    path("agent/lead/<int:session_id>/brief/", LeadBriefView.as_view(), name="agent-lead-brief"),
    path("agent/lead/<int:session_id>/handover-run/", LeadHandoverRunView.as_view(), name="agent-lead-handover-run"),
    path("recap/", RecapView.as_view(), name="recap"),
    # JSW-62: a project's jobs, and a job's verbs (core.jobs).
    path("projects/<str:slug>/jobs/", ProjectJobsView.as_view(), name="project-jobs"),
    path("jobs/", JobsView.as_view(), name="jobs"),
    # JSW-63: the job kinds (core.job_kinds).
    path("jobs/kinds/", JobKindsView.as_view(), name="job-kinds"),
    path("jobs/kinds/check/", JobKindCheckView.as_view(), name="job-kind-check"),
    path("jobs/kinds/<int:kind_id>/", JobKindView.as_view(), name="job-kind"),
    path("jobs/<int:job_id>/", JobView.as_view(), name="job"),
    path("jobs/<int:job_id>/plan/", JobProposeView.as_view(), name="job-propose"),
    path("jobs/<int:job_id>/plan/run/", JobRunPlanView.as_view(), name="job-plan-run"),
    path("jobs/<int:job_id>/plan/revise/", JobReviseView.as_view(), name="job-plan-revise"),
    path("jobs/<int:job_id>/agents/", JobAgentsView.as_view(), name="job-agents"),
    path("jobs/<int:job_id>/report/", JobReportView.as_view(), name="job-report"),
    path("jobs/<int:job_id>/cancel/", JobCancelView.as_view(), name="job-cancel"),
    path("jobs/<int:job_id>/retry/", JobRetryView.as_view(), name="job-retry"),
    path("jobs/<int:job_id>/take-over/", JobTakeOverView.as_view(), name="job-take-over"),
    path("jobs/<int:job_id>/resume/", JobResumeView.as_view(), name="job-resume"),
    path("jobs/<int:job_id>/environment/wipe/", JobWipeEnvironmentView.as_view(), name="job-environment-wipe"),
    # Jobs version 2 (core.machine_jobs).
    path("machines/", MachinesView.as_view(), name="machines"),
    path("projects/<str:slug>/machine-jobs/", ProjectMachineJobsView.as_view(), name="project-machine-jobs"),
    path("machine-jobs/", MachineJobsView.as_view(), name="machine-jobs"),
    path("machine-jobs/<int:job_id>/", MachineJobView.as_view(), name="machine-job"),
    path("machine-jobs/<int:job_id>/cancel/", MachineJobCancelView.as_view(), name="machine-job-cancel"),
    path("machine-jobs/<int:job_id>/retry/", MachineJobRetryView.as_view(), name="machine-job-retry"),
    path("machine-jobs/cards/<int:block_id>/answer/", MachineCardAnswerView.as_view(), name="machine-card-answer"),
    # The hub's stations (JSW-45).
    path("station/", ThisStationView.as_view(), name="this-station"),
    path("stations/", StationsView.as_view(), name="stations"),
    path("stations/<int:station_id>/", StationView.as_view(), name="station"),
    path("stations/<int:station_id>/repair/", StationRepairView.as_view(), name="station-repair"),
    path("stations/<int:station_id>/check/", StationCheckView.as_view(), name="station-check"),
    path("setup-runs/<int:run_id>/asks/", RunAsksView.as_view(), name="run-asks"),
    path("setup-runs/<int:run_id>/asks/<int:ask_id>/", RunAskView.as_view(), name="run-ask"),
    # The live reads (JSW-42), before the router's events/<pk>/.
    path("events/stream/", EventsStream.as_view(), name="events-stream"),
    path("runs/<int:run_id>/", RunDetail.as_view(), name="run-detail"),
    path("runs/<int:run_id>/stream/", RunStream.as_view(), name="run-stream"),
    path("runs/<int:run_id>/qa/", RunEvidence.as_view(), name="run-evidence"),  # JSW-51
    path("runs/<int:run_id>/qa/files/<path:name>", RunEvidenceFile.as_view(), name="run-evidence-file"),
    path("", include(router.urls)),
]
