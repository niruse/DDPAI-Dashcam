"""A live session that keeps ending the same way warns once (live/__init__.py: ended_log).

live/__init__.py needs a Home Assistant installation to import, so the function
is taken from its source and run on its own: it uses nothing but its arguments
and the logging levels.
"""
from __future__ import annotations

import ast
import logging
from pathlib import Path

import pytest

_SOURCE = Path(__file__).resolve().parents[1] / "custom_components" / "ddpai" / "live" / "__init__.py"
_OFFLINE = "ERROR The camera is offline (not connected to 4G)"
_OTHER = "exit code 1"


@pytest.fixture(scope="module")
def ended_log():
    tree = ast.parse(_SOURCE.read_text(encoding="utf-8"))
    func = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "ended_log")
    scope: dict = {"logging": logging}
    exec(compile(ast.Module(body=[func], type_ignores=[]), "live/__init__.py", "exec"), scope)  # noqa: S102
    return scope["ended_log"]


def test_the_first_failure_is_a_warning(ended_log):
    assert ended_log(None, _OFFLINE) == (logging.WARNING, _OFFLINE)


def test_the_same_reason_again_is_debug(ended_log):
    _, warned = ended_log(None, _OFFLINE)
    for _ in range(5):  # every retry of an always-on feed
        level, warned = ended_log(warned, _OFFLINE)
        assert level == logging.DEBUG
        assert warned == _OFFLINE


def test_a_different_reason_is_a_warning(ended_log):
    _, warned = ended_log(None, _OFFLINE)
    level, warned = ended_log(warned, _OTHER)
    assert (level, warned) == (logging.WARNING, _OTHER)
    # ... and going back to the first one is news again.
    assert ended_log(warned, _OFFLINE)[0] == logging.WARNING


def test_after_video_arrived_the_same_reason_warns_again(ended_log):
    _, warned = ended_log(None, _OFFLINE)
    assert ended_log(warned, _OFFLINE)[0] == logging.DEBUG
    warned = None  # what _pump does when a frame arrives
    assert ended_log(warned, _OFFLINE)[0] == logging.WARNING


def test_the_stream_uses_it():
    source = _SOURCE.read_text(encoding="utf-8")
    assert "ended_log(self._warned_reason, self.last_error)" in source
    # Forgotten when a frame arrives, so a later outage warns again.
    pump = source[source.index("async def _pump("):source.index("def _snapshot_path(")]
    assert pump.index("self._warned_reason = None") < pump.index("finally:")
    # The warning carries one line, not the whole stderr.
    warning = pump[pump.index("_LOGGER.warning("):pump.index("_LOGGER.debug(")]
    assert "self.last_error" in warning and "self._stderr" not in warning
