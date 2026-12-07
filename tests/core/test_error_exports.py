"""Every error class the core defines is exported from core.errors and core."""

from __future__ import annotations

import inspect

import notesmcp.core as core
import notesmcp.core.errors as errors


def _defined() -> set[str]:
    return {
        name
        for name, obj in vars(errors).items()
        if inspect.isclass(obj)
        and issubclass(obj, BaseException)
        and obj.__module__ == errors.__name__
    }


def test_errors_exports_every_error_it_defines() -> None:
    assert _defined() <= set(errors.__all__)


def test_core_reexports_every_error() -> None:
    assert _defined() <= set(core.__all__)


def test_every_error_is_a_notesmcp_error() -> None:
    assert all(issubclass(getattr(errors, n), errors.NotesMCPError) for n in _defined())
