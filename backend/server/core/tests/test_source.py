"""The member's own Python compiles without a warning (JSW-27): an invalid escape such as ``"\\|"`` in a docstring is a
SyntaxWarning on every import today and a SyntaxError in a later Python, and ``./stack update`` printed it."""

import warnings
from pathlib import Path

MEMBER = Path(__file__).resolve().parents[4]  # backend/server/core/tests → the member's root
SKIP = {"venv", "node_modules", "__pycache__", ".venv"}


def _sources():
    for top in ("backend", "pipeline"):
        for path in sorted((MEMBER / top).rglob("*.py")):
            if not SKIP.intersection(path.relative_to(MEMBER).parts):
                yield path


def test_every_python_file_compiles_with_warnings_as_errors():
    sources = list(_sources())
    assert any(p.name == "views.py" for p in sources) and any(p.parts[-2] == "pipeline" for p in sources)
    failed = []
    for path in sources:
        with warnings.catch_warnings():
            warnings.simplefilter("error")  # as ``python -W error``: a SyntaxWarning becomes a SyntaxError
            try:
                compile(path.read_text(encoding="utf-8"), str(path), "exec")
            except SyntaxError as exc:
                failed.append(f"{path.relative_to(MEMBER)}:{exc.lineno}: {exc.msg}")
    assert failed == []


def test_the_check_catches_an_invalid_escape():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        try:
            compile('"""a \\| b"""\n', "x.py", "exec")
        except SyntaxError as exc:
            assert "invalid escape sequence" in exc.msg
        else:
            raise AssertionError("an invalid escape compiled without a warning")
