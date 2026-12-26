"""The backlog's API (JSW-35, ``core.backlog``), as actions on ``/projects/``.

| endpoint | who | what |
| -- | -- | -- |
| ``GET projects/<slug>/backlog/items/`` ``?status=&urgency=&impact=&source=&tag=&q=`` | anyone | the items, newest first, and the counts per status; ``tag`` repeated, or with commas: the items that have all of them |
| ``POST projects/<slug>/backlog/items/`` ``{title, what?, why?, urgency?, impact?, source?, refs?, run?, tags?}`` | ``backlog`` (below) | add an item: 201, ``added_by`` who added it as the app knows it |
| ``GET/PATCH projects/<slug>/backlog/items/<id>/`` ``{title?, what?, why?, urgency?, impact?, source?, refs?, add_refs?, run?, tags?, add_tags?, remove_tags?}`` | anyone / ``backlog``, then staff (the lead too) unless it changes only tags | an item in full (its history, what merged into it, its requests); edit its fields: ``refs`` replaces its refs, ``add_refs`` adds to them (after ``refs``, JSW-127); ``tags``, ``add_tags`` and ``remove_tags`` alike, names from the project's list, on an item in any state |
| ``GET/POST projects/<slug>/backlog/tags/`` ``{name}`` | anyone / staff | the project's tags (backlog 1020, ``core.backlog_tags``), ``{tags: [{name, open, total}]}``, by name; make one: 201. Every write on the list answers with the list |
| ``PATCH/DELETE projects/<slug>/backlog/tags/<name>/`` ``{name}``, ``POST …/merge/`` ``{into}`` | staff | rename a tag, take it out of the list, merge it into another: on every item that has it. 404 no such tag, 409 a name another has |
| ``POST projects/<slug>/backlog/items/<id>/triage/``, ``…/merge/`` ``{into}``, ``…/reject/`` ``{reason}``, ``…/reopen/`` | staff | triage it, merge it into another, reject it, reopen it |
| ``POST projects/<slug>/backlog/items/<id>/done/`` ``{issue}`` | staff | done by an issue's work (JSW-127, ``backlog.done_by_issue``): planned with the key in its ``issue_keys``; 409 in a request, merged or rejected; 400 a malformed key |
| ``GET projects/<slug>/backlog/requests/`` | anyone | the requests, newest first |
| ``POST projects/<slug>/backlog/requests/`` ``{items: [id…], title, triage?}`` | staff | combine triaged items into a draft, its text prefilled: 201; ``triage: true``: new items too, triaged on the way (backlog 1020) |
| ``POST projects/<slug>/backlog/requests/prompt/`` ``{text, epic?, team?, profile?}`` | staff | the page's New issue (JSW-145): a request holding only ``text`` (no items), titled by its first line, on ``epic`` (an epic's key of the project), planned at once as ``…/plan/`` plans: 201, the request planning; a refusal leaves no request |
| ``GET/PATCH projects/<slug>/backlog/requests/<id>/`` ``{title?, text?, items?}`` | anyone / staff | a request in full (its run, its history); edit a draft |
| ``POST projects/<slug>/backlog/requests/<id>/plan/`` ``{team?, profile?}`` | staff | queue the assigner with its text: the request, planning; a refusal leaves it a draft. ``team`` a team's id (JSW-61; none: the station's default team), ``profile`` the assigner run's own |
| ``POST projects/<slug>/backlog/requests/<id>/team/`` ``{team}`` | staff | switch a planning or planned request's team (JSW-61): the runs not yet queued take it |
| ``POST projects/<slug>/backlog/requests/<id>/discard/``, ``…/stop/`` | staff | discard a draft; stop a request whose assigner waits for a reply |
| ``GET projects/<slug>/ideas/`` ``?status=&q=`` | anyone | the ideas (JSW-52, ``core.ideas``), newest first, and the counts per status |
| ``POST projects/<slug>/ideas/`` ``{title, words?, body?, source?, refs?, conversation?, moment?}`` | plan | add an idea: 201; ``conversation`` a conversation's id or a session id of the project's |
| ``GET/PATCH projects/<slug>/ideas/<id>/`` ``{title?, words?, body?, refs?, links?}`` | anyone / plan | an idea in full (its links both ways, its questions, its items); edit it (``links``: ``{depends_on, alternative_to, part_of: [id…]}``, each kind given replaces that kind) |
| ``POST projects/<slug>/ideas/<id>/status/`` ``{status, reason?}`` | plan | seed, exploring, shaped, parked, dropped (with a reason); never promoted, nor a promoted idea's |
| ``POST projects/<slug>/ideas/<id>/promote/`` ``{items: [{title, what?, why?, urgency?, impact?}…]}`` | plan | make backlog items from it (each with ``idea``), the idea promoted: 201 |
| ``POST projects/<slug>/ideas/<id>/questions/`` ``{text, suggestion?}`` | plan | ask an open question, numbered after the idea's last: 201 |
| ``POST projects/<slug>/ideas/<id>/questions/<n>/answer/`` ``{answer, relayed?}`` | staff, or an agent with ``answer`` relaying the user's words (``relayed: true``) | answer an open question |
| ``POST projects/<slug>/ideas/<id>/questions/<n>/withdraw/`` ``{reason?}`` | plan | withdraw an open question |
| ``GET ideas/questions/`` ``?status=`` | anyone | every project's questions waiting on the user (default ``open``), the newest idea first, then by number |

A refusal is ``{"error": reason}``: 400 a bad value, 403 not yours to do (staff only, an instance), 409 not in this
state (another run live for the project included). ``by`` is the actor's name (``core.actors``): the staff user, or
``lead-3 for admin``. "staff" and "plan" above are the same rule (``plan``, JSW-55): a staff session, always, or the
live lead conversation, which shares the seat with the user; a manager is refused. **Adding an item, and tagging one**
(JSW-100), is the ``backlog`` scope (``core.actors``): a staff session, the lead, a manager whose start code ticked
it, and a job's manager run by its own token, on its job's project; never a station, nor a signed-in user who isn't
staff (every write needs a right: a non-staff role would get its rights on purpose). An agent's item's ``source`` is its role, a run's ``run``, unless it says one; who added it is
recorded from the token (``core.backlog.adder``), never from the body. An idea's answer is a staff session's
(``relayed`` false, ``answered_by`` its user) or an agent's with ``answer`` that sends ``relayed: true``
(``answered_by`` its name); a station is refused every write.
"""

from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from . import backlog, backlog_tags, ideas, profiles, teams
from .actors import AUTH, actor_allows, actor_name, actor_of, agent_session_of, refusal
from .models import BacklogItem, BacklogRequest, Idea

FILTERS = [OpenApiParameter(name, str, description=what) for name, what in (
    ("status", "new, triaged, in_request, planned, merged, rejected (comma-separated for several)"),
    ("urgency", "now, soon, later"), ("impact", "high, medium, low"),
    ("source", "human, session, run, review, lead, manager"),
    ("tag", "a tag of the project's; several (repeated, or comma-separated): the items that have all of them"), ("q", "text in the title, what, why or by"))]
IDEA_FILTERS = [OpenApiParameter(name, str, description=what) for name, what in (
    ("status", "seed, exploring, shaped, promoted, parked, dropped (comma-separated for several)"),
    ("q", "text in the title, words, body or by"))]
RELAY_NEEDED = "an agent records the user's own answer: send relayed: true"
JSON = {"request": OpenApiTypes.OBJECT, "responses": OpenApiTypes.OBJECT}


def _refused(exc: backlog.BacklogRefused) -> Response:
    return Response({"error": str(exc)}, status=exc.status)


def _staff(request, what: str):
    """The lead's work (``core.actors``: ``plan``): a staff session, or the live lead conversation. Nobody else signed
    in: "only staff …", as before agents."""
    if actor_of(request).kind == "none":
        return Response({"error": f"only staff {what}"}, status=403)
    return actor_allows(request, "plan")


def _may_triage(request) -> bool:
    actor = actor_of(request)
    return actor.kind != "none" and not refusal(actor, "plan")


def _user(request):
    """The user row an item records as its adder: the signed-in user's, none for an agent or a job's run (its ``by``
    names it)."""
    actor = actor_of(request)
    return None if actor.agent or actor.kind == "run" else request.user


def _backlog_refused(request, project) -> Response | None:
    """An item's add, edit or tagging (JSW-100): the ``backlog`` scope (``core.actors``), as every write: nobody, and a signed-in
    user who isn't staff, are refused."""
    return actor_allows(request, "backlog", project=project)


def _body(request) -> dict:
    return request.data if isinstance(request.data, dict) else {}


def _source(request) -> str:
    """Whose an idea or a promoted item is: an agent's its role, a staff session's ``human``."""
    actor = actor_of(request)
    return actor.session.role if actor.agent else "human"


def _plans_ideas(request):
    """An idea's writes: ``plan`` (``core.actors``), as an item's triage."""
    return actor_allows(request, "plan")


def _answerer(request) -> tuple[Response | None, bool]:
    """``(the refusal, relayed)``: a staff session answers as itself; an agent with ``answer`` only relays the user's
    own words, and says so (``relayed: true``); a station, a manager without ``answer``, nobody: refused."""
    if not actor_of(request).agent:
        return actor_allows(request, "answer"), False
    if (refused := actor_allows(request, "relay")) is not None:
        return refused, False
    if _body(request).get("relayed") is not True:
        return Response({"error": RELAY_NEEDED}, status=400), False
    return None, True


class ProjectBacklogActions:
    """Mixed into ``ProjectViewSet`` (``lookup_field = "slug"``)."""

    def _item(self, item_id) -> BacklogItem:
        return get_object_or_404(BacklogItem.objects.select_related("project", "user"), project=self.get_object(),
                                 pk=item_id)

    def _request(self, request_id) -> BacklogRequest:
        return get_object_or_404(BacklogRequest.objects.select_related("project"), project=self.get_object(),
                                 pk=request_id)

    @extend_schema(parameters=FILTERS, **JSON)
    @action(detail=True, methods=["get", "post"], url_path="backlog/items", authentication_classes=AUTH)
    def backlog_items(self, request, slug=None):
        project = self.get_object()
        try:
            if request.method == "GET":
                params = request.query_params
                return Response(backlog.list_items(project, {**params.dict(), "tag": params.getlist("tag")}))
            if (refused := _backlog_refused(request, project)) is not None:
                return refused
            data = request.data if isinstance(request.data, dict) else None
            actor = actor_of(request)
            if data is not None and "source" not in data and actor.kind in ("agent", "run"):
                # an agent's item is the lead's or a manager's; a job's run's, the run's
                data = {**data, "source": actor.session.role if actor.agent else "run"}
            item = backlog.add(project, data, by=actor_name(request), user=_user(request),
                               added=backlog.adder(actor))
        except backlog.BacklogRefused as exc:
            return _refused(exc)
        return Response(backlog.item_payload(item, detail=True), status=201)

    @extend_schema(**JSON)
    @action(detail=True, methods=["get", "patch"], url_path=r"backlog/items/(?P<item_id>[0-9]+)",
            authentication_classes=AUTH)
    def backlog_item(self, request, slug=None, item_id=None):
        item = self._item(item_id)
        if request.method == "PATCH":
            if (refused := _backlog_refused(request, item.project)) is not None:
                return refused
            # Whoever adds items tags them (backlog 1020); any other edit is staff's and the lead's.
            if not backlog.only_tags(request.data) and not _may_triage(request):
                return Response({"error": f"{actor_name(request)} adds and tags items; editing one is staff's or the lead's"},
                                status=403)
            try:
                item = backlog.edit(item, request.data if isinstance(request.data, dict) else None,
                                    by=actor_name(request))
            except backlog.BacklogRefused as exc:
                return _refused(exc)
        return Response(backlog.item_payload(item, detail=True))

    def _item_action(self, request, item_id, what: str, call):
        if (refused := _staff(request, what)) is not None:
            return refused
        item = self._item(item_id)
        try:
            item = call(item, _body(request), actor_name(request))
        except backlog.BacklogRefused as exc:
            return _refused(exc)
        return Response(backlog.item_payload(item, detail=True))

    @extend_schema(**JSON)
    @action(detail=True, methods=["post"], url_path=r"backlog/items/(?P<item_id>[0-9]+)/triage",
            authentication_classes=AUTH)
    def backlog_item_triage(self, request, slug=None, item_id=None):
        return self._item_action(request, item_id, "triage items", lambda item, _b, by: backlog.triage(item, by=by))

    @extend_schema(**JSON)
    @action(detail=True, methods=["post"], url_path=r"backlog/items/(?P<item_id>[0-9]+)/merge",
            authentication_classes=AUTH)
    def backlog_item_merge(self, request, slug=None, item_id=None):
        def call(item, body, by):
            into = body.get("into")
            if not isinstance(into, int) and not (isinstance(into, str) and into.isdigit()):
                raise backlog.BacklogRefused("say which item it merges into (into: its id)", 400)
            return backlog.merge(item, int(into), by=by)
        return self._item_action(request, item_id, "merge items", call)

    @extend_schema(**JSON)
    @action(detail=True, methods=["post"], url_path=r"backlog/items/(?P<item_id>[0-9]+)/reject",
            authentication_classes=AUTH)
    def backlog_item_reject(self, request, slug=None, item_id=None):
        return self._item_action(request, item_id, "reject items",
                                 lambda item, body, by: backlog.reject(item, reason=body.get("reason"), by=by))

    @extend_schema(**JSON)
    @action(detail=True, methods=["post"], url_path=r"backlog/items/(?P<item_id>[0-9]+)/reopen",
            authentication_classes=AUTH)
    def backlog_item_reopen(self, request, slug=None, item_id=None):
        return self._item_action(request, item_id, "reopen items", lambda item, _b, by: backlog.reopen(item, by=by))

    @extend_schema(**JSON)
    @action(detail=True, methods=["post"], url_path=r"backlog/items/(?P<item_id>[0-9]+)/done",
            authentication_classes=AUTH)
    def backlog_item_done(self, request, slug=None, item_id=None):
        """Done by an issue's work (JSW-127): planned with the key; ``via`` jsw for an agent (its only route here), else
        the app."""
        via = "jsw" if actor_of(request).agent else "app"
        return self._item_action(request, item_id, "close items",
                                 lambda item, body, by: backlog.done_by_issue(item, body.get("issue"), by=by, via=via))

    def _tag_write(self, request, call, *, status: int = 200):
        """A change of the project's list of tags (staff's and the lead's), answered with the list."""
        if (refused := _staff(request, "change the tags")) is not None:
            return refused
        project = self.get_object()
        try:
            call(project, _body(request), actor_name(request))
        except backlog.BacklogRefused as exc:
            return _refused(exc)
        return Response(backlog_tags.list_tags(project), status=status)

    @extend_schema(**JSON)
    @action(detail=True, methods=["get", "post"], url_path="backlog/tags", authentication_classes=AUTH)
    def backlog_tags(self, request, slug=None):
        if request.method == "GET":
            return Response(backlog_tags.list_tags(self.get_object()))
        return self._tag_write(request, lambda project, body, by: backlog_tags.make(project, body.get("name"), by=by),
                               status=201)

    @extend_schema(**JSON)
    @action(detail=True, methods=["patch", "delete"], url_path=r"backlog/tags/(?P<name>[^/]+)",
            authentication_classes=AUTH)
    def backlog_tag(self, request, slug=None, name=None):
        if request.method == "DELETE":
            return self._tag_write(request, lambda project, _b, by: backlog_tags.remove(project, name, by=by))
        return self._tag_write(request, lambda project, body, by: backlog_tags.rename(project, name, body.get("name"),
                                                                                      by=by))

    @extend_schema(**JSON)
    @action(detail=True, methods=["post"], url_path=r"backlog/tags/(?P<name>[^/]+)/merge", authentication_classes=AUTH)
    def backlog_tag_merge(self, request, slug=None, name=None):
        return self._tag_write(request, lambda project, body, by: backlog_tags.merge(project, name, body.get("into"),
                                                                                     by=by))

    @extend_schema(**JSON)
    @action(detail=True, methods=["get", "post"], url_path="backlog/requests",
            authentication_classes=AUTH)
    def backlog_requests(self, request, slug=None):
        project = self.get_object()
        if request.method == "GET":
            return Response(backlog.list_requests(project))
        if (refused := _staff(request, "make a request")) is not None:
            return refused
        body = _body(request)
        try:
            req = backlog.make_request(project, body.get("items"), title=body.get("title"),
                                       by=actor_name(request), triage=body.get("triage") is True)
        except backlog.BacklogRefused as exc:
            return _refused(exc)
        return Response(backlog.request_payload(req, detail=True), status=201)

    @extend_schema(**JSON)
    @action(detail=True, methods=["post"], url_path="backlog/requests/prompt", authentication_classes=AUTH)
    def backlog_request_prompt(self, request, slug=None):
        """The project page's New issue (JSW-145): a request holding only the prompt, made and planned at once; a refusal
        leaves none."""
        if (refused := _staff(request, "plan a request")) is not None:
            return refused
        project = self.get_object()
        body = _body(request)
        try:
            req = backlog.plan_prompt(project, body.get("text"), by=actor_name(request), epic=body.get("epic"),
                                      profile=profiles.pick(body.get("profile")), team=teams.pick(body.get("team")),
                                      agent=agent_session_of(request))
        except backlog.BacklogRefused as exc:
            return _refused(exc)
        except profiles.ProfileRefused as exc:
            return Response({"error": str(exc)}, status=400)
        except teams.TeamRefused as exc:
            return Response({"error": str(exc), **({"fields": exc.fields} if exc.fields else {})}, status=exc.status)
        return Response(backlog.request_payload(req, detail=True), status=201)

    @extend_schema(**JSON)
    @action(detail=True, methods=["get", "patch"], url_path=r"backlog/requests/(?P<request_id>[0-9]+)",
            authentication_classes=AUTH)
    def backlog_request(self, request, slug=None, request_id=None):
        req = self._request(request_id)
        if request.method == "GET":
            return Response(backlog.read_request(req))
        if (refused := _staff(request, "edit a request")) is not None:
            return refused
        try:
            req = backlog.edit_request(req, request.data if isinstance(request.data, dict) else None,
                                       by=actor_name(request))
        except backlog.BacklogRefused as exc:
            return _refused(exc)
        return Response(backlog.request_payload(req, detail=True))

    def _request_action(self, request, request_id, what: str, call):
        if (refused := _staff(request, what)) is not None:
            return refused
        req = self._request(request_id)
        try:
            req = call(req, _body(request), actor_name(request))
        except backlog.BacklogRefused as exc:
            return Response({"error": str(exc), "request": backlog.read_request(req)}, status=exc.status)
        except profiles.ProfileRefused as exc:
            return Response({"error": str(exc)}, status=400)
        except teams.TeamRefused as exc:
            return Response({"error": str(exc), **({"fields": exc.fields} if exc.fields else {})}, status=exc.status)
        return Response(backlog.request_payload(req, detail=True))

    @extend_schema(**JSON)
    @action(detail=True, methods=["post"], url_path=r"backlog/requests/(?P<request_id>[0-9]+)/plan",
            authentication_classes=AUTH)
    def backlog_request_plan(self, request, slug=None, request_id=None):
        return self._request_action(
            request, request_id, "plan a request",
            lambda req, body, by: backlog.plan(req, by=by, profile=profiles.pick(body.get("profile")),
                                               team=teams.pick(body.get("team")), agent=agent_session_of(request)))

    @extend_schema(**JSON)
    @action(detail=True, methods=["post"], url_path=r"backlog/requests/(?P<request_id>[0-9]+)/team",
            authentication_classes=AUTH)
    def backlog_request_team(self, request, slug=None, request_id=None):
        """Switch a planned request's team (JSW-61): its runs not yet queued take their profiles from it."""
        return self._request_action(
            request, request_id, "change a request's team",
            lambda req, body, by: teams.change_request_team(req, teams.pick(body.get("team")), by=by))

    @extend_schema(**JSON)
    @action(detail=True, methods=["post"], url_path=r"backlog/requests/(?P<request_id>[0-9]+)/discard",
            authentication_classes=AUTH)
    def backlog_request_discard(self, request, slug=None, request_id=None):
        return self._request_action(request, request_id, "discard a request",
                                    lambda req, _b, by: backlog.discard_request(req, by=by))

    @extend_schema(**JSON)
    @action(detail=True, methods=["post"], url_path=r"backlog/requests/(?P<request_id>[0-9]+)/stop",
            authentication_classes=AUTH)
    def backlog_request_stop(self, request, slug=None, request_id=None):
        return self._request_action(request, request_id, "stop a request",
                                    lambda req, _b, by: backlog.stop(req, by=by))


class ProjectIdeaActions:
    """The ideas (JSW-52, ``core.ideas``), mixed into ``ProjectViewSet`` (``lookup_field = "slug"``)."""

    def _idea(self, idea_id) -> Idea:
        return get_object_or_404(Idea.objects.select_related("project"), project=self.get_object(), pk=idea_id)

    @extend_schema(parameters=IDEA_FILTERS, **JSON)
    @action(detail=True, methods=["get", "post"], url_path="ideas", authentication_classes=AUTH)
    def ideas(self, request, slug=None):
        project = self.get_object()
        try:
            if request.method == "GET":
                return Response(ideas.list_ideas(project, request.query_params))
            if (refused := _plans_ideas(request)) is not None:
                return refused
            data = request.data if isinstance(request.data, dict) else None
            if data is not None and "source" not in data:
                data = {**data, "source": _source(request)}
            idea = ideas.add(project, data, by=actor_name(request), user=_user(request))
        except backlog.BacklogRefused as exc:
            return _refused(exc)
        return Response(ideas.idea_payload(idea), status=201)

    @extend_schema(**JSON)
    @action(detail=True, methods=["get", "patch"], url_path=r"ideas/(?P<idea_id>[0-9]+)",
            authentication_classes=AUTH)
    def idea(self, request, slug=None, idea_id=None):
        if request.method == "PATCH" and (refused := _plans_ideas(request)) is not None:
            return refused
        idea = self._idea(idea_id)
        if request.method == "PATCH":
            try:
                idea = ideas.edit(idea, request.data if isinstance(request.data, dict) else None,
                                  by=actor_name(request))
            except backlog.BacklogRefused as exc:
                return _refused(exc)
        return Response(ideas.idea_payload(idea))

    def _idea_write(self, request, idea_id, call, *, status: int = 200):
        if (refused := _plans_ideas(request)) is not None:
            return refused
        idea = self._idea(idea_id)
        try:
            out = call(idea, _body(request), actor_name(request))
        except backlog.BacklogRefused as exc:
            return _refused(exc)
        return Response(out, status=status)

    @extend_schema(**JSON)
    @action(detail=True, methods=["post"], url_path=r"ideas/(?P<idea_id>[0-9]+)/status", authentication_classes=AUTH)
    def idea_status(self, request, slug=None, idea_id=None):
        return self._idea_write(request, idea_id, lambda idea, body, by: ideas.idea_payload(
            ideas.set_status(idea, body.get("status"), reason=body.get("reason"), by=by)))

    @extend_schema(**JSON)
    @action(detail=True, methods=["post"], url_path=r"ideas/(?P<idea_id>[0-9]+)/promote",
            authentication_classes=AUTH)
    def idea_promote(self, request, slug=None, idea_id=None):
        def call(idea, body, by):
            idea, _made = ideas.promote(idea, body.get("items"), by=by, source=_source(request), user=_user(request),
                                        added=backlog.adder(actor_of(request)))
            return ideas.idea_payload(idea)
        return self._idea_write(request, idea_id, call, status=201)

    @extend_schema(**JSON)
    @action(detail=True, methods=["post"], url_path=r"ideas/(?P<idea_id>[0-9]+)/questions",
            authentication_classes=AUTH)
    def idea_questions(self, request, slug=None, idea_id=None):
        return self._idea_write(request, idea_id, lambda idea, body, by: ideas.question_payload(
            ideas.add_question(idea, text=body.get("text"), suggestion=body.get("suggestion"), by=by)), status=201)

    @extend_schema(**JSON)
    @action(detail=True, methods=["post"], url_path=r"ideas/(?P<idea_id>[0-9]+)/questions/(?P<number>[0-9]+)/answer",
            authentication_classes=AUTH)
    def idea_question_answer(self, request, slug=None, idea_id=None, number=None):
        refused, relayed = _answerer(request)
        if refused is not None:
            return refused
        idea = self._idea(idea_id)
        try:
            question = ideas.answer(ideas.question_of(idea, number), answer=_body(request).get("answer"),
                                    by=actor_name(request), relayed=relayed)
        except backlog.BacklogRefused as exc:
            return _refused(exc)
        return Response(ideas.question_payload(question))

    @extend_schema(**JSON)
    @action(detail=True, methods=["post"],
            url_path=r"ideas/(?P<idea_id>[0-9]+)/questions/(?P<number>[0-9]+)/withdraw", authentication_classes=AUTH)
    def idea_question_withdraw(self, request, slug=None, idea_id=None, number=None):
        return self._idea_write(request, idea_id, lambda idea, body, by: ideas.question_payload(
            ideas.withdraw(ideas.question_of(idea, number), reason=body.get("reason"), by=by)))


class IdeaQuestionsView(APIView):
    """``GET ideas/questions/?status=``: every project's idea questions waiting on the user (JSW-52)."""

    @extend_schema(parameters=[OpenApiParameter("status", str, description="open (the default), answered, withdrawn; "
                                                                           "comma-separated for several")],
                   responses=OpenApiTypes.OBJECT)
    def get(self, request):
        try:
            return Response(ideas.list_questions(request.query_params))
        except backlog.BacklogRefused as exc:
            return _refused(exc)
