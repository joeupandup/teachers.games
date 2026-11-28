#!/usr/bin/env python3
"""Fail-closed source safety checks for clean Portal release candidates.

The scan reports paths and rule names only. It never prints matched text or
environment values.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN_PARTS = {
    ".venv", "venv", "env", "node_modules", "__pycache__", "uploads",
    "upload", "logs", "backups", "database", "databases", "dumps",
}
SKIP_WALK_DIRS = FORBIDDEN_PARTS | {
    ".git", ".next", ".vinext", ".wrangler", ".pytest_cache", ".mypy_cache",
    "dist", "build", "coverage", "storage",
}
FORBIDDEN_SUFFIXES = {
    ".db", ".sqlite", ".sqlite3", ".log", ".pem", ".key", ".p12", ".pfx",
    ".bak", ".backup", ".dump",
}
SECRET_PATTERNS = {
    "private_key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    "aws_access_key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "github_token": re.compile(
        r"\b(?:gh[opsur]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})\b"
    ),
    "cloudflare_token": re.compile(
        r"\b(?:CF_API_TOKEN|CLOUDFLARE_API_TOKEN)\s*=\s*['\"]?[A-Za-z0-9_-]{20,}['\"]?"
    ),
}
SENSITIVE_ASSIGNMENT_NAMES = {
    "ADMIN_BOOTSTRAP_PASSWORD",
    "DATABASE_URL",
    "LAUNCH_HMAC_KEYRING",
    "SECRET_KEY",
    "SMTP_PASSWORD",
}
SENSITIVE_ASSIGNMENT_RE = re.compile(
    r"^(?:export\s+)?(" + "|".join(sorted(SENSITIVE_ASSIGNMENT_NAMES))
    + r")\s*=(?!=)\s*(.*)$"
)
OBSOLETE_UPLOAD_PATTERNS = {
    "obsolete_1_5_mb": re.compile(r"\b1\.5(?:&nbsp;|\s)*(?:MB|MiB)\b", re.I),
    "obsolete_10_mb": re.compile(r"\b10\s*(?:MB|MiB)\b", re.I),
    "obsolete_35_mb": re.compile(r"\b35\s*(?:MB|MiB)\b", re.I),
    "obsolete_limit_symbol": re.compile(r"\b(?:MAX_HTML_BYTES|MAX_ZIP_BYTES)\b"),
    "obsolete_limit_number": re.compile(r"\b(?:1500000|1_500_000|25_000_000)\b"),
}
def secret_scan_exempt(relative: Path, rule: str | None = None) -> bool:
    # Pattern definitions do not contain strings that match their compiled
    # secret forms, so no source file needs a blanket exemption.
    return False


def contains_sensitive_assignment(text: str) -> bool:
    """Detect non-placeholder Portal credentials without returning values."""
    safe_expressions = (
        "TEST_",
        "_DEFAULT_SECRET",
        "os.environ",
        "os.getenv",
        "getenv(",
        "json.dumps(",
        "_normalise_database_url(",
        "_parse_launch_keyring(",
    )
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "//")):
            continue
        matched = SENSITIVE_ASSIGNMENT_RE.fullmatch(stripped)
        if not matched:
            continue
        value = matched.group(2).strip()
        if value.endswith(","):
            value = value[:-1].rstrip()
        if value in ("", "''", '""', "None", "null", "{}", "[]"):
            continue
        if value.startswith(safe_expressions):
            continue
        unquoted = value
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            unquoted = value[1:-1].strip()
        if (
            unquoted.startswith("<")
            and unquoted.endswith(">")
            or unquoted.startswith("replace-with-")
            or unquoted in (
                "...",
                "PRIVATE_LONG_RANDOM_VALUE",
                "GENERATE_A_NEW_LONG_RANDOM_VALUE",
            )
            or "ENCODED_PASSWORD" in unquoted
            or "mysql+pymysql://..." in unquoted
        ):
            continue
        return True
    return False


def _git_candidate_paths():
    try:
        completed = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
            cwd=ROOT,
            capture_output=True,
            check=False,
        )
    except OSError:
        return None
    if completed.returncode != 0:
        return None
    paths = []
    for raw in completed.stdout.split(b"\0"):
        if raw:
            paths.append(Path(raw.decode("utf-8")))
    return paths


def _walk_candidate_paths():
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [name for name in dirnames if name not in SKIP_WALK_DIRS]
        root = Path(dirpath)
        for filename in filenames:
            relative = (root / filename).relative_to(ROOT)
            if set(relative.parts) & SKIP_WALK_DIRS:
                continue
            yield relative


def candidate_paths():
    git_paths = _git_candidate_paths()
    if git_paths is not None:
        yield from git_paths
        return
    yield from _walk_candidate_paths()


def main() -> int:
    findings: list[tuple[str, str]] = []
    paths = sorted(candidate_paths())
    for relative in paths:
        parts = set(relative.parts)
        if relative.name == ".env" or (relative.name.startswith(".env.") and relative.name != ".env.example"):
            findings.append((str(relative), "environment_file"))
        if parts & FORBIDDEN_PARTS:
            findings.append((str(relative), "runtime_or_user_data_path"))
        if relative.suffix.lower() in FORBIDDEN_SUFFIXES:
            findings.append((str(relative), "sensitive_or_runtime_file_type"))
        if relative.parts[:1] == ("storage",) and relative.as_posix() != "storage/README.txt":
            findings.append((str(relative), "runtime_storage_content"))

        path = ROOT / relative
        if path.is_symlink():
            findings.append((str(relative), "source_symlink"))
            continue
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        is_scanner = relative.as_posix() == "scripts/security_scan.py"
        for rule, pattern in SECRET_PATTERNS.items():
            if not secret_scan_exempt(relative, rule) and pattern.search(text):
                findings.append((str(relative), rule))
        if contains_sensitive_assignment(text):
            findings.append((str(relative), "portal_secret_assignment"))
        is_test = relative.parts[:1] == ("tests",)
        if not is_test and not is_scanner:
            for rule, pattern in OBSOLETE_UPLOAD_PATTERNS.items():
                if pattern.search(text):
                    findings.append((str(relative), rule))

    if findings:
        for path, rule in sorted(set(findings)):
            print(f"FAIL {rule}: {path}")
        return 1
    print(f"Source safety scan passed: {len(paths)} candidate files; no secret or runtime artefacts detected.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
