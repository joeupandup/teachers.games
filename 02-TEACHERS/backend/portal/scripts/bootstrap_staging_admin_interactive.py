#!/usr/bin/env python3
"""Collect staging bootstrap credentials from a controlling TTY only.

This launcher contains no account-creation or database logic.  It keeps the
three credentials out of argv, process environment variables, files, and
captured stdout/stderr, then delegates exactly once to the fail-closed staging
bootstrap CLI in the same Python process.
"""

from __future__ import annotations

import getpass
import os
import sys
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from typing import TextIO


if __package__:
    from . import bootstrap_staging_admin_once as bootstrap
else:
    import bootstrap_staging_admin_once as bootstrap


PROMPTS = (
    ("ADMIN_BOOTSTRAP_USERNAME", "Staging administrator username: "),
    ("ADMIN_BOOTSTRAP_EMAIL", "Staging administrator email: "),
    ("ADMIN_BOOTSTRAP_PASSWORD", "Staging administrator password: "),
)


@contextmanager
def _open_controlling_tty() -> Iterator[TextIO]:
    """Open only the process's existing controlling terminal device."""
    flags = os.O_RDWR | getattr(os, "O_NOCTTY", 0) | getattr(os, "O_CLOEXEC", 0)
    descriptor = os.open("/dev/tty", flags)
    stream: TextIO | None = None
    try:
        if not os.isatty(descriptor):
            raise OSError("controlling terminal is not a TTY")
        stream = os.fdopen(
            descriptor,
            # getpass opens /dev/tty independently for hidden input and uses
            # this stream only for its prompt.  A bidirectional TextIOWrapper
            # requires a seekable descriptor and fails before the first prompt
            # on terminal devices, which are deliberately non-seekable.
            "w",
            buffering=1,
            encoding="utf-8",
            errors="strict",
            closefd=True,
        )
        descriptor = -1
        yield stream
    finally:
        if stream is not None:
            stream.close()
        elif descriptor >= 0:
            os.close(descriptor)


def _hidden_prompt(prompt: str, tty: TextIO) -> str:
    """Read without echo and reject getpass's non-TTY fallback."""
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        return getpass.getpass(prompt, stream=tty)


def _collect_confirmed_credentials(tty: TextIO) -> dict[str, str] | None:
    credentials: dict[str, str] = {}
    for name, prompt in PROMPTS:
        value = _hidden_prompt(prompt, tty)
        confirmation = _hidden_prompt(f"Confirm {prompt.lower()}", tty)
        if value != confirmation:
            credentials.clear()
            return None
        credentials[name] = value
    return credentials


def _emit(status: str, exit_code: int) -> int:
    bootstrap._emit(bootstrap.BootstrapResult(status, exit_code))
    return exit_code


def main(*, arguments: tuple[str, ...] | None = None) -> int:
    supplied_arguments = tuple(sys.argv[1:]) if arguments is None else tuple(arguments)
    if supplied_arguments:
        return _emit(bootstrap.STATUS_REFUSED_ARGUMENTS, bootstrap.EXIT_REFUSED)

    credentials: dict[str, str] | None = None
    try:
        with _open_controlling_tty() as tty:
            credentials = _collect_confirmed_credentials(tty)
        if credentials is None:
            return _emit(
                bootstrap.STATUS_REFUSED_CREDENTIALS,
                bootstrap.EXIT_REFUSED,
            )
        return bootstrap.main(environment=credentials, arguments=())
    except (EOFError, KeyboardInterrupt, OSError, getpass.GetPassWarning):
        return _emit(bootstrap.STATUS_FAILED, bootstrap.EXIT_FAILED)
    except BaseException:
        return _emit(bootstrap.STATUS_FAILED, bootstrap.EXIT_FAILED)
    finally:
        if credentials is not None:
            credentials.clear()


if __name__ == "__main__":
    raise SystemExit(main(arguments=tuple(sys.argv[1:])))
