from __future__ import annotations

import ast
import contextlib
import getpass
import io
import json
import os
import sys
import unittest
import warnings
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import bootstrap_staging_admin_interactive as interactive  # noqa: E402
from scripts import bootstrap_staging_admin_once as bootstrap  # noqa: E402


TEST_USERNAME = "stage_operator"
TEST_EMAIL = "stage-operator@test.invalid"
TEST_PASSWORD = "TestOnly!42Password"
TEST_CREDENTIALS = {
    "ADMIN_BOOTSTRAP_USERNAME": TEST_USERNAME,
    "ADMIN_BOOTSTRAP_EMAIL": TEST_EMAIL,
    "ADMIN_BOOTSTRAP_PASSWORD": TEST_PASSWORD,
}


class _FakeTTY:
    def __init__(self):
        self.output: list[str] = []

    def isatty(self):
        return True

    def write(self, text):
        self.output.append(str(text))
        return len(text)

    def flush(self):
        return None

    def rendered(self):
        return "".join(self.output)


class InteractiveStagingAdminTests(unittest.TestCase):
    def _invoke(self, responses, *, delegate=None, arguments=()):
        tty = _FakeTTY()
        response_iterator = iter(responses)
        prompts: list[str] = []

        def hidden_prompt(prompt, stream=None):
            self.assertIs(stream, tty)
            prompts.append(prompt)
            stream.write(prompt)
            response = next(response_iterator)
            if isinstance(response, BaseException):
                raise response
            if response is getpass.GetPassWarning:
                warnings.warn("fixed fallback warning", getpass.GetPassWarning)
            if response is getpass.fallback_getpass:
                return getpass.fallback_getpass(prompt, stream)
            return response

        if delegate is None:
            delegate = mock.Mock(return_value=bootstrap.EXIT_CREATED)
        stdout = io.StringIO()
        stderr = io.StringIO()
        with (
            redirect_stdout(stdout),
            redirect_stderr(stderr),
            mock.patch.object(
                interactive,
                "_open_controlling_tty",
                return_value=contextlib.nullcontext(tty),
            ),
            mock.patch.object(
                interactive.getpass,
                "getpass",
                side_effect=hidden_prompt,
            ),
            mock.patch.object(interactive.bootstrap, "main", delegate),
        ):
            exit_code = interactive.main(arguments=tuple(arguments))
        return exit_code, stdout.getvalue(), stderr.getvalue(), tty, prompts, delegate

    @staticmethod
    def _confirmed_responses():
        return [
            TEST_USERNAME,
            TEST_USERNAME,
            TEST_EMAIL,
            TEST_EMAIL,
            TEST_PASSWORD,
            TEST_PASSWORD,
        ]

    def test_successful_delegation_is_exactly_once_in_memory_and_redacted(self):
        captured: dict[str, object] = {}

        def delegate(*, environment, arguments):
            captured["environment_copy"] = dict(environment)
            captured["environment_reference"] = environment
            captured["arguments"] = arguments
            bootstrap._emit(
                bootstrap.BootstrapResult(
                    bootstrap.STATUS_CREATED,
                    bootstrap.EXIT_CREATED,
                    total_users=1,
                    admin_count=1,
                    ready_admin_count=1,
                )
            )
            return bootstrap.EXIT_CREATED

        delegate_mock = mock.Mock(side_effect=delegate)
        before_environment = dict(os.environ)
        exit_code, stdout, stderr, tty, prompts, called = self._invoke(
            self._confirmed_responses(),
            delegate=delegate_mock,
        )

        self.assertEqual(exit_code, bootstrap.EXIT_CREATED)
        self.assertEqual(called.call_count, 1)
        self.assertEqual(captured["environment_copy"], TEST_CREDENTIALS)
        self.assertEqual(captured["arguments"], ())
        self.assertEqual(captured["environment_reference"], {})
        self.assertEqual(dict(os.environ), before_environment)
        self.assertEqual(len(prompts), 6)
        self.assertEqual(stderr, "")
        self.assertEqual(
            json.loads(stdout),
            {
                "status": bootstrap.STATUS_CREATED,
                "total_users": 1,
                "admin_count": 1,
                "ready_admin_count": 1,
            },
        )
        observable = stdout + stderr + tty.rendered()
        for value in TEST_CREDENTIALS.values():
            self.assertNotIn(value, observable)

    def test_unavailable_controlling_tty_fails_without_prompt_or_delegation(self):
        stdout = io.StringIO()
        stderr = io.StringIO()
        delegate = mock.Mock()
        prompt = mock.Mock()
        hidden_error = "unavailable TTY private diagnostic"
        with (
            redirect_stdout(stdout),
            redirect_stderr(stderr),
            mock.patch.object(
                interactive,
                "_open_controlling_tty",
                side_effect=OSError(hidden_error),
            ),
            mock.patch.object(interactive.getpass, "getpass", prompt),
            mock.patch.object(interactive.bootstrap, "main", delegate),
        ):
            exit_code = interactive.main(arguments=())

        self.assertEqual(exit_code, bootstrap.EXIT_FAILED)
        self.assertEqual(json.loads(stdout.getvalue()), {"status": "failed"})
        self.assertEqual(stderr.getvalue(), "")
        self.assertNotIn(hidden_error, stdout.getvalue())
        prompt.assert_not_called()
        delegate.assert_not_called()

    def test_non_tty_device_is_closed_and_rejected(self):
        with (
            mock.patch.object(interactive.os, "open", return_value=91),
            mock.patch.object(interactive.os, "isatty", return_value=False),
            mock.patch.object(interactive.os, "fdopen") as fdopen,
            mock.patch.object(interactive.os, "close") as close,
        ):
            with self.assertRaises(OSError):
                with interactive._open_controlling_tty():
                    self.fail("non-TTY descriptor was accepted")
        fdopen.assert_not_called()
        close.assert_called_once_with(91)

    def test_controlling_tty_uses_only_the_expected_device_and_safe_flags(self):
        stream = mock.Mock()
        open_device = mock.Mock(return_value=92)
        wrap_device = mock.Mock(return_value=stream)
        with (
            mock.patch.object(interactive.os, "open", open_device),
            mock.patch.object(interactive.os, "isatty", return_value=True),
            mock.patch.object(interactive.os, "fdopen", wrap_device),
            mock.patch.object(interactive.os, "close") as close,
        ):
            with interactive._open_controlling_tty() as opened:
                self.assertIs(opened, stream)

        path, flags = open_device.call_args.args
        self.assertEqual(path, "/dev/tty")
        self.assertEqual(flags & os.O_RDWR, os.O_RDWR)
        if hasattr(os, "O_NOCTTY"):
            self.assertEqual(flags & os.O_NOCTTY, os.O_NOCTTY)
        if hasattr(os, "O_CLOEXEC"):
            self.assertEqual(flags & os.O_CLOEXEC, os.O_CLOEXEC)
        _descriptor, mode = wrap_device.call_args.args[:2]
        self.assertEqual(mode, "w")
        self.assertEqual(wrap_device.call_args.kwargs["buffering"], 1)
        stream.close.assert_called_once_with()
        close.assert_not_called()

    def test_arguments_are_refused_without_tty_prompt_or_delegation(self):
        argument = "credential-must-not-be-echoed"
        stdout = io.StringIO()
        stderr = io.StringIO()
        open_tty = mock.Mock()
        prompt = mock.Mock()
        delegate = mock.Mock()
        with (
            redirect_stdout(stdout),
            redirect_stderr(stderr),
            mock.patch.object(interactive, "_open_controlling_tty", open_tty),
            mock.patch.object(interactive.getpass, "getpass", prompt),
            mock.patch.object(interactive.bootstrap, "main", delegate),
        ):
            exit_code = interactive.main(arguments=(argument,))

        self.assertEqual(exit_code, bootstrap.EXIT_REFUSED)
        self.assertEqual(
            json.loads(stdout.getvalue()),
            {"status": bootstrap.STATUS_REFUSED_ARGUMENTS},
        )
        self.assertEqual(stderr.getvalue(), "")
        self.assertNotIn(argument, stdout.getvalue() + stderr.getvalue())
        open_tty.assert_not_called()
        prompt.assert_not_called()
        delegate.assert_not_called()

    def test_each_confirmation_mismatch_refuses_without_delegation(self):
        fields = (TEST_USERNAME, TEST_EMAIL, TEST_PASSWORD)
        for field_index, field_value in enumerate(fields):
            responses: list[str] = []
            for index, value in enumerate(fields):
                responses.extend(
                    [value, value if index != field_index else f"{value}-mismatch"]
                )
                if index == field_index:
                    break
            delegate = mock.Mock()
            with self.subTest(field_index=field_index):
                exit_code, stdout, stderr, tty, _prompts, called = self._invoke(
                    responses,
                    delegate=delegate,
                )
                self.assertEqual(exit_code, bootstrap.EXIT_REFUSED)
                self.assertEqual(
                    json.loads(stdout),
                    {"status": bootstrap.STATUS_REFUSED_CREDENTIALS},
                )
                self.assertEqual(stderr, "")
                called.assert_not_called()
                observable = stdout + stderr + tty.rendered()
                self.assertNotIn(field_value, observable)
                self.assertNotIn(f"{field_value}-mismatch", observable)

    def test_eof_and_interruption_fail_without_traceback_or_delegation(self):
        for failure in (EOFError("hidden EOF"), KeyboardInterrupt()):
            for prompt_index in range(6):
                responses = self._confirmed_responses()[:prompt_index] + [failure]
                delegate = mock.Mock()
                with self.subTest(
                    failure=type(failure).__name__,
                    prompt_index=prompt_index,
                ):
                    exit_code, stdout, stderr, _tty, _prompts, called = self._invoke(
                        responses,
                        delegate=delegate,
                    )
                    self.assertEqual(exit_code, bootstrap.EXIT_FAILED)
                    self.assertEqual(json.loads(stdout), {"status": "failed"})
                    self.assertEqual(stderr, "")
                    self.assertNotIn("hidden EOF", stdout + stderr)
                    called.assert_not_called()

    def test_getpass_fallback_warning_and_failure_are_redacted(self):
        failures = (
            getpass.fallback_getpass,
            getpass.GetPassWarning,
            RuntimeError("getpass failure containing private diagnostic"),
        )
        for failure in failures:
            delegate = mock.Mock()
            with self.subTest(failure=str(failure)):
                exit_code, stdout, stderr, _tty, _prompts, called = self._invoke(
                    [failure],
                    delegate=delegate,
                )
                self.assertEqual(exit_code, bootstrap.EXIT_FAILED)
                self.assertEqual(json.loads(stdout), {"status": "failed"})
                self.assertEqual(stderr, "")
                self.assertNotIn("private diagnostic", stdout + stderr)
                self.assertNotIn("fallback warning", stdout + stderr)
                called.assert_not_called()

    def test_real_bootstrap_main_suppresses_dependency_credential_output(self):
        captured: dict[str, str] = {}

        def fake_bootstrap_once(runtime, credential_values):
            captured.update(credential_values)
            print(" ".join(credential_values.values()))
            sys.stderr.write(" ".join(credential_values.values()))
            return bootstrap.BootstrapResult(
                bootstrap.STATUS_CREATED,
                bootstrap.EXIT_CREATED,
                total_users=1,
                admin_count=1,
                ready_admin_count=1,
            )

        with (
            mock.patch.object(bootstrap, "_load_runtime", return_value=object()),
            mock.patch.object(
                bootstrap,
                "bootstrap_once",
                side_effect=fake_bootstrap_once,
            ),
        ):
            exit_code, stdout, stderr, tty, _prompts, _called = self._invoke(
                self._confirmed_responses(),
                delegate=bootstrap.main,
            )

        self.assertEqual(exit_code, bootstrap.EXIT_CREATED)
        self.assertEqual(captured, TEST_CREDENTIALS)
        self.assertEqual(stderr, "")
        self.assertEqual(
            json.loads(stdout),
            {
                "status": bootstrap.STATUS_CREATED,
                "total_users": 1,
                "admin_count": 1,
                "ready_admin_count": 1,
            },
        )
        observable = stdout + stderr + tty.rendered()
        for value in TEST_CREDENTIALS.values():
            self.assertNotIn(value, observable)

    def test_existing_delegate_exit_codes_are_propagated_without_retry(self):
        cases = (
            (bootstrap.EXIT_CREATED, bootstrap.STATUS_CREATED),
            (bootstrap.EXIT_REFUSED, bootstrap.STATUS_REFUSED_CREDENTIALS),
            (bootstrap.EXIT_FAILED, bootstrap.STATUS_FAILED),
        )
        for expected_code, status in cases:
            def delegate(*, environment, arguments, code=expected_code, value=status):
                bootstrap._emit(bootstrap.BootstrapResult(value, code))
                return code

            delegate_mock = mock.Mock(side_effect=delegate)
            with self.subTest(exit_code=expected_code):
                actual, stdout, stderr, _tty, _prompts, called = self._invoke(
                    self._confirmed_responses(),
                    delegate=delegate_mock,
                )
                self.assertEqual(actual, expected_code)
                self.assertEqual(json.loads(stdout), {"status": status})
                self.assertEqual(stderr, "")
                self.assertEqual(called.call_count, 1)

    def test_delegate_exception_is_not_retried_and_cannot_expose_credentials(self):
        environment_reference: dict[str, str] | None = None

        def delegate(*, environment, arguments):
            nonlocal environment_reference
            environment_reference = environment
            raise RuntimeError(
                f"hidden {environment['ADMIN_BOOTSTRAP_PASSWORD']} exception"
            )

        delegate_mock = mock.Mock(side_effect=delegate)
        exit_code, stdout, stderr, tty, _prompts, called = self._invoke(
            self._confirmed_responses(),
            delegate=delegate_mock,
        )
        self.assertEqual(exit_code, bootstrap.EXIT_FAILED)
        self.assertEqual(json.loads(stdout), {"status": "failed"})
        self.assertEqual(stderr, "")
        self.assertEqual(called.call_count, 1)
        self.assertEqual(environment_reference, {})
        observable = stdout + stderr + tty.rendered()
        for value in TEST_CREDENTIALS.values():
            self.assertNotIn(value, observable)

    def test_launcher_source_has_no_credential_persistence_or_runtime_io(self):
        path = ROOT / "scripts" / "bootstrap_staging_admin_interactive.py"
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
        imported_roots: set[str] = set()
        bootstrap_main_calls = []
        os_open_calls = []
        forbidden_calls = {
            "open",
            "exec",
            "eval",
            "compile",
            "__import__",
            "input",
            "print",
        }

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported_roots.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported_roots.add((node.module or "").split(".")[0])
            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name):
                    self.assertNotIn(node.func.id, forbidden_calls)
                if (
                    isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "bootstrap"
                    and node.func.attr == "main"
                ):
                    bootstrap_main_calls.append(node)
                if (
                    isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "os"
                    and node.func.attr == "open"
                ):
                    os_open_calls.append(node)

        forbidden_imports = {
            "dotenv",
            "flask",
            "logging",
            "pymysql",
            "requests",
            "socket",
            "sqlite3",
            "sqlalchemy",
            "subprocess",
            "urllib",
        }
        self.assertFalse(imported_roots & forbidden_imports)
        self.assertNotIn("os.environ", source)
        self.assertNotIn("os.getenv", source)
        self.assertNotIn("os.putenv", source)
        self.assertNotIn("os.unsetenv", source)
        self.assertNotIn("DATABASE_URL", source)
        self.assertNotIn("SELECT ", source)
        self.assertNotIn("INSERT ", source)
        self.assertNotIn("fallback_getpass", source)
        self.assertEqual(len(os_open_calls), 1)
        tty_path = os_open_calls[0].args[0]
        self.assertIsInstance(tty_path, ast.Constant)
        self.assertEqual(tty_path.value, "/dev/tty")
        self.assertEqual(len(bootstrap_main_calls), 1)
        delegate_call = bootstrap_main_calls[0]
        keyword_names = {keyword.arg for keyword in delegate_call.keywords}
        self.assertEqual(keyword_names, {"environment", "arguments"})
        arguments_keyword = next(
            keyword for keyword in delegate_call.keywords if keyword.arg == "arguments"
        )
        self.assertIsInstance(arguments_keyword.value, ast.Tuple)
        self.assertEqual(arguments_keyword.value.elts, [])


if __name__ == "__main__":
    unittest.main()
