"""The live view's token check never raises (live/__init__.py: _token_ok).

live/__init__.py needs a Home Assistant installation to import, so the function
is taken from its source and run on its own: it uses nothing but its arguments
and the secrets module.
"""
from __future__ import annotations

import ast
import secrets
from pathlib import Path

import pytest

_SOURCE = Path(__file__).resolve().parents[1] / "custom_components" / "ddpai" / "live" / "__init__.py"
_WANTED = "0123456789abcdef" * 4


@pytest.fixture(scope="module")
def token_ok():
    tree = ast.parse(_SOURCE.read_text(encoding="utf-8"))
    func = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_token_ok")
    scope: dict = {"secrets": secrets}
    exec(compile(ast.Module(body=[func], type_ignores=[]), "live/__init__.py", "exec"), scope)  # noqa: S102
    return scope["_token_ok"]


def test_the_right_token_is_accepted(token_ok):
    assert token_ok(_WANTED, _WANTED) is True


@pytest.mark.parametrize(
    "given",
    [
        "",                       # no token in the request
        "wrong",
        _WANTED[:-1],
        _WANTED + "0",
        "\u00e9",                 # non-ASCII: str compare_digest() raises on these
        "\u05e9\u05dc\u05d5\u05dd",
        _WANTED[:-1] + "\u00e9",
        "\ud800",                 # a lone surrogate cannot be encoded strictly
        "\x00",
    ],
)
def test_any_other_token_is_refused_without_raising(token_ok, given):
    assert token_ok(given, _WANTED) is False


def test_the_view_uses_it():
    source = _SOURCE.read_text(encoding="utf-8")
    assert "_token_ok(token, live_token(self.hass))" in source
    # Only the helper calls compare_digest(): no str comparison is left.
    assert source.count("secrets.compare_digest(") == 1
