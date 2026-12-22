"""Pictures in a playground's chat (backlog 917): sent with a message in one request, kept once in the file store
(``core.files``), named by path in the turn's prompt, read back with the chat, and served to it alone."""

import json
import os
from datetime import timedelta
from pathlib import Path

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from core import files, playground_chat
from core.models import Event, Instance, Run, StoredFile
from core.setup_runs import queue_resume, run_setup
from core.tests.test_agents import client, token_for
from core.tests.test_playground_chat import playground  # noqa: F401 - fixture
from core.tests.test_setup_runs import fake_claude, project, staff  # noqa: F401 - fixtures

PNG = b"\x89PNG\r\n\x1a\n" + b"one picture"
JPEG = b"\xff\xd8\xff\xe0" + b"another"
GIF = b"GIF89a" + b"moving"
WEBP = b"RIFF\x10\x00\x00\x00WEBPVP8 "


@pytest.fixture(autouse=True)
def data_root(settings, tmp_path):
    settings.JSW_DATA_ROOT = tmp_path / "data"
    return settings.JSW_DATA_ROOT


def _image(data=PNG, name="shot.png", sent_as="image/png"):
    return SimpleUploadedFile(name, data, content_type=sent_as)


def _send(api, row, images, message="Fix this.", **more):
    return api.post(f"/api/v1/playgrounds/{row.pk}/chat/", {"message": message, "images": images, **more},
                    format="multipart")


def _kept(root) -> list[str]:
    return sorted(p.name for p in (root / "files").rglob("*") if p.is_file())


@pytest.mark.django_db
def test_pictures_go_with_the_message_to_claude_and_into_the_history(playground, staff, fake_claude):  # noqa: F811
    r = _send(staff, playground, [_image(), _image(JPEG, "צילום.jpg", "image/jpeg")], message="Fix this.\r\nAnd that.")
    assert r.status_code == 201, r.json()
    run = Run.objects.get(pk=r.json()["id"])
    first, second = run.files.all()
    assert (first.name, first.type, first.size, first.caption) == ("shot.png", "image/png", len(PNG), "Fix this.\nAnd that.")
    assert (second.name, second.type) == ("צילום.jpg", "image/jpeg")
    assert files.path_of(first).read_bytes() == PNG and files.path_of(first).suffix == ".png"

    assert run_setup(run.pk)["status"] == "done"
    prompt = json.loads(fake_claude.read_text())["stdin"]
    assert prompt.startswith("Fix this.\nAnd that.\n\nThe person sent 2 pictures with this message.")
    assert f"- {files.path_of(first)} (sent as shot.png)\n- {files.path_of(second)} (sent as צילום.jpg)\n" in prompt
    argv = json.loads(fake_claude.read_text())["argv"]
    assert "Read" in argv[argv.index("--allowedTools"):]  # alone, for any path: no card for a file outside the worktree

    turn = staff.get(f"/api/v1/playgrounds/{playground.pk}/chat/").json()["turns"][0]
    assert turn["message"] == "Fix this.\nAnd that."
    assert turn["files"][0] == {"id": first.pk, "name": "shot.png", "type": "image/png", "size": len(PNG), "missing": False,
                                "url": f"/api/v1/playgrounds/{playground.pk}/chat/files/{first.pk}/"}
    served = staff.get(turn["files"][0]["url"])
    assert b"".join(served.streaming_content) == PNG
    assert (served["Content-Type"], served["X-Content-Type-Options"]) == ("image/png", "nosniff")
    assert served["Content-Disposition"] == 'inline; filename="shot.png"'


@pytest.mark.django_db
def test_a_message_without_pictures_is_as_before(playground, staff):  # noqa: F811
    r = staff.post(f"/api/v1/playgrounds/{playground.pk}/chat/", {"message": "Hi."}, format="json")
    assert r.status_code == 201 and r.json()["files"] == []
    assert not StoredFile.objects.exists()


@pytest.mark.django_db
def test_pictures_alone_are_a_message(playground, staff):  # noqa: F811
    r = _send(staff, playground, [_image()], message="")
    assert r.status_code == 201, r.json()
    run = Run.objects.get(pk=r.json()["id"])
    assert (r.json()["message"], run.files.get().caption) == ("", "")
    assert playground_chat.prompt(run).startswith("The person sent a picture and no words.")
    assert str(files.path_of(run.files.get())) in playground_chat.prompt(run)


@pytest.mark.django_db
def test_the_same_picture_again_is_a_second_row_on_the_same_bytes(playground, staff, fake_claude, data_root):  # noqa: F811
    run_setup(_send(staff, playground, [_image()], message="Too big.").json()["id"])
    path = files.path_of(StoredFile.objects.get())
    written = path.stat().st_mtime_ns
    assert _send(staff, playground, [_image(name="again.png")], message="Now too small.").status_code == 201
    assert list(StoredFile.objects.values_list("name", "caption")) == [("shot.png", "Too big."), ("again.png", "Now too small.")]
    assert _kept(data_root) == [path.name] and path.stat().st_mtime_ns == written


@pytest.mark.parametrize("data, sent, kind", [
    (PNG, "image/jpeg", "image/png"), (JPEG, "text/html", "image/jpeg"), (GIF, "image/png", "image/gif"),
    (WEBP, "", "image/webp"),
])
@pytest.mark.django_db
def test_the_type_is_the_bytes_never_what_was_sent(playground, staff, data, sent, kind):  # noqa: F811
    r = _send(staff, playground, [_image(data, "page.html", sent)])
    assert r.status_code == 201, r.json()
    assert r.json()["files"][0]["type"] == kind
    assert staff.get(r.json()["files"][0]["url"])["Content-Type"] == kind


@pytest.mark.parametrize("images, why", [
    ([_image(), _image(b"<svg xmlns='http://www.w3.org/2000/svg'/>", "a.svg", "image/svg+xml")], "a.svg isn't a PNG"),
    ([_image(b"", "empty.png")], "empty.png isn't a PNG"),
    ([_image(b"RIFF\x10\x00\x00\x00WAVEfmt ", "a.webp", "image/webp")], "a.webp isn't a PNG"),
    ([_image(PNG + b"x" * files.SIZE_MAX, "huge.png")], "huge.png is larger than 10 MB"),
    ([_image() for _ in range(playground_chat.IMAGES_MAX + 1)], "at most 5 images"),
])
@pytest.mark.django_db
def test_a_refused_picture_sends_nothing(playground, staff, data_root, images, why):  # noqa: F811
    for image in images:
        image.seek(0)
    r = _send(staff, playground, images)
    assert r.status_code == 409 and why in r.json()["error"]
    assert not Run.objects.exists() and not StoredFile.objects.exists() and _kept(data_root) == []


@pytest.mark.django_db
def test_a_refused_turn_keeps_no_picture(playground, staff, data_root, monkeypatch):  # noqa: F811
    live = playground_chat.say(playground, "Start.", by="s")
    r = _send(staff, playground, [_image()])
    assert r.status_code == 409 and f"turn {live.pk} is queued" in r.json()["error"]
    assert not StoredFile.objects.exists() and _kept(data_root) == []
    # A picture that can't be written: the whole turn goes, its first picture's row and its event with it.
    Run.objects.all().delete()
    replace = os.replace

    def full(src, dst):
        if str(dst).endswith(".jpg"):
            raise OSError(28, "No space left on device")
        replace(src, dst)

    monkeypatch.setattr(files.os, "replace", full)
    before = Event.objects.count()
    r = _send(staff, playground, [_image(), _image(JPEG, "b.jpg")])
    assert r.status_code == 409 and r.json()["error"] == "b.jpg could not be kept: No space left on device"
    assert not Run.objects.exists() and not StoredFile.objects.exists() and Event.objects.count() == before
    assert not [name for name in _kept(data_root) if name.startswith(".partial-")]


@pytest.mark.django_db
def test_a_picture_under_another_field_is_said_not_dropped(playground, staff):  # noqa: F811
    r = staff.post(f"/api/v1/playgrounds/{playground.pk}/chat/", {"message": "See.", "image": _image()}, format="multipart")
    assert r.status_code == 409 and "images parts" in r.json()["error"]
    assert not Run.objects.exists()


@pytest.mark.parametrize("field", ["message", "fresh", "chat", "profile"])
@pytest.mark.parametrize("images", [0, 1])
@pytest.mark.django_db
def test_a_text_part_sent_as_a_file_is_refused(playground, staff, data_root, field, images):  # noqa: F811
    r = _send(staff, playground, [_image() for _ in range(images)],
              **{field: SimpleUploadedFile("note.txt", b"true", content_type="text/plain")})
    assert r.status_code == 409 and "its other fields are text" in r.json()["error"]
    assert not Run.objects.exists() and not StoredFile.objects.exists() and _kept(data_root) == []


@pytest.mark.django_db
def test_fresh_reads_the_same_from_a_form(playground, staff, fake_claude):  # noqa: F811
    first = playground_chat.say(playground, "Start.", by="s")
    run_setup(first.pk)
    assert "fresh is true" in _send(staff, playground, [_image()], fresh="yes").json()["error"]
    r = _send(staff, playground, [_image()], fresh="true")
    assert r.status_code == 201 and r.json()["revises"] is None
    run_setup(r.json()["id"])
    assert _send(staff, playground, [_image()], fresh="false").json()["revises"] == r.json()["id"]


@pytest.mark.django_db
def test_a_resume_after_the_limit_finds_the_pictures(playground, staff, fake_claude):  # noqa: F811
    run = Run.objects.get(pk=_send(staff, playground, [_image()]).json()["id"])
    run_setup(run.pk)
    Run.objects.filter(pk=run.pk).update(status="failed", outcome="limit_stopped", limit_window="five_hour",
                                         limit_resets_at=timezone.now() - timedelta(minutes=1))
    run.refresh_from_db()
    resume = queue_resume(run, by="s")
    run_setup(resume.pk)
    called = json.loads(fake_claude.read_text())
    # The same conversation, which holds the first prompt and its path; the file is still there.
    assert called["argv"][called["argv"].index("--resume") + 1] == run.session_id
    assert files.path_of(run.files.get()).read_bytes() == PNG
    turns = staff.get(f"/api/v1/playgrounds/{playground.pk}/chat/").json()["turns"]
    assert [len(t["files"]) for t in turns] == [1, 0]


@pytest.mark.django_db
def test_the_chat_serves_only_its_own_pictures(playground, staff, tmp_path):  # noqa: F811
    r = _send(staff, playground, [_image()])
    url = r.json()["files"][0]["url"]
    anyone = __import__("django.test", fromlist=["Client"]).Client()
    assert anyone.get(url).status_code == 200  # as the chat itself, read by anyone here
    assert anyone.get(url, headers={"authorization": "Bearer nonsense"}).status_code == 401
    assert anyone.get(url, headers={"accept": "image/png"}).status_code == 200
    other = Instance.objects.create(project=playground.project, kind="playground", branch="playground/other",
                                    worktree_path=str(tmp_path), state="running", checked_at=timezone.now())
    file = StoredFile.objects.get()
    assert anyone.get(f"/api/v1/playgrounds/{other.pk}/chat/files/{file.pk}/").status_code == 404
    loose = files.keep(files.check(_image(GIF)))
    assert anyone.get(f"/api/v1/playgrounds/{playground.pk}/chat/files/{loose.pk}/").status_code == 404
    # A copied row whose bytes stayed in the main app: said on the chat, a plain 404 for the picture.
    files.path_of(file).unlink()
    assert staff.get(f"/api/v1/playgrounds/{playground.pk}/chat/").json()["turns"][0]["files"][0]["missing"] is True
    assert "isn't on this machine" in anyone.get(url).json()["error"]


@pytest.mark.django_db
def test_an_instance_sends_no_picture_and_an_agent_needs_the_run_scope(playground, staff, settings, data_root):  # noqa: F811
    reader, _ = token_for(scopes=("read",), label="manager-2")
    assert _send(client(reader), playground, [_image()]).status_code == 403
    settings.JSW_INSTANCE = "8"
    r = _send(staff, playground, [_image()])
    assert r.status_code == 403 and r.json()["reason"] == "instance"
    assert not StoredFile.objects.exists() and _kept(data_root) == []


@pytest.mark.parametrize("name, safe", [
    ("../../etc/shot.png", "shot.png"), ("C:\\Users\\me\\shot.png", "shot.png"), ("a\nb\u202e\u2028.png", "ab.png"),
    ("\n", "image"), (None, "image"), ("x" * 300, "x" * files.NAME_MAX),
])
def test_a_name_is_one_safe_line(name, safe):
    assert files.clean_name(name) == safe


def test_paths_are_under_the_data_root(data_root):
    file = StoredFile(sha256="ab" * 32, type="image/jpeg")
    assert files.path_of(file) == Path(data_root) / "files" / "ab" / f"{'ab' * 32}.jpg"
