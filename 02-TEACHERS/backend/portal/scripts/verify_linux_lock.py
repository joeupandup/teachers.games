#!/usr/bin/env python3
"""Download and hash-check the complete CPython 3.12 Linux x86_64 wheel graph.

pip's --platform changes wheel tags, not PEP 508 environment-marker evaluation.
Explicitly supply the deployment marker environment as well, so a Mac arm64
verification cannot silently omit SQLAlchemy's Linux greenlet dependency.
No wheel is installed or executed; this is not a Linux runtime test.
"""
from __future__ import annotations

import argparse
from email.parser import BytesParser
import hashlib
import json
from pathlib import Path
import re
import sys
import zipfile


PORTAL = Path(__file__).resolve().parents[1]
LINUX_ENV = {
    "implementation_name": "cpython", "implementation_version": "3.12.14",
    "os_name": "posix", "platform_machine": "x86_64",
    "platform_release": "", "platform_system": "Linux", "platform_version": "",
    "platform_python_implementation": "CPython", "python_full_version": "3.12.14",
    "python_version": "3.12", "sys_platform": "linux",
}
PLATFORMS = ["manylinux_2_28_x86_64", "manylinux_2_27_x86_64", "manylinux_2_24_x86_64", "manylinux_2_17_x86_64", "manylinux2014_x86_64"]


def read_lock(path):
    from pip._vendor.packaging.requirements import Requirement
    from pip._vendor.packaging.utils import canonicalize_name
    text = re.sub(r"\\\r?\n", "", path.read_text())
    locked = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        requirement = Requirement(line.split("--hash=", 1)[0].strip())
        pins = list(requirement.specifier)
        if len(pins) != 1 or pins[0].operator != "==" or "*" in pins[0].version or requirement.url:
            raise ValueError("Every lock entry must have one exact version pin.")
        name = canonicalize_name(requirement.name)
        hashes = re.findall(r"--hash=sha256:([a-f0-9]{64})(?=\s|$)", line)
        if not hashes or name in locked:
            raise ValueError("Every lock entry needs SHA-256 hashes and a unique package name.")
        locked[name] = {"requirement": requirement, "version": pins[0].version, "hashes": set(hashes)}
    return locked


def validate_wheel_graph(output, requirements):
    from pip._vendor.packaging.requirements import Requirement
    from pip._vendor.packaging.utils import canonicalize_name
    locked = {name: entry for name, entry in read_lock(requirements).items()
              if entry["requirement"].marker is None or entry["requirement"].marker.evaluate(LINUX_ENV)}
    wheels, metadata = {}, {}
    for wheel in sorted(output.glob("*.whl")):
        with zipfile.ZipFile(wheel) as archive:
            # Some distributions (Bleach) vendor another package's dist-info;
            # only the wheel's own top-level record defines dependencies.
            names = [name for name in archive.namelist() if name.count("/") == 1 and name.endswith(".dist-info/METADATA")]
            if len(names) != 1:
                raise ValueError("A wheel lacks an unambiguous metadata record.")
            message = BytesParser().parsebytes(archive.read(names[0]))
        name = canonicalize_name(message["Name"])
        checksum = hashlib.sha256(wheel.read_bytes()).hexdigest()
        if name not in locked or name in wheels or message["Version"] != locked[name]["version"] or checksum not in locked[name]["hashes"]:
            raise ValueError("Downloaded wheel does not match its exact lock entry and hash.")
        wheels[name] = {"version": message["Version"], "filename": wheel.name, "sha256": checksum}
        metadata[name] = message
    if set(wheels) != set(locked):
        raise ValueError("Downloaded wheel set differs from the active target lock entries.")
    dependencies = []
    for name, message in metadata.items():
        for raw in message.get_all("Requires-Dist", []):
            requirement = Requirement(raw)
            if requirement.marker and not requirement.marker.evaluate({**LINUX_ENV, "extra": ""}):
                continue
            dependency = canonicalize_name(requirement.name)
            if dependency not in wheels or not requirement.specifier.contains(wheels[dependency]["version"]):
                raise ValueError("A Linux wheel's required dependency is missing or incompatible: " + dependency)
            dependencies.append({"package": name, "requires": dependency})
    return {"wheels": wheels, "activeDependencies": dependencies}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requirements", type=Path, default=PORTAL / "requirements-lock.txt")
    parser.add_argument("--output", type=Path, required=True, help="New private directory for verified wheels and report")
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 12):
        parser.error("Run this production-target verification with Python 3.12.")
    if not args.output.is_absolute() or args.output.exists() or args.output.is_symlink():
        parser.error("Output must be a new absolute directory; existing evidence is not overwritten.")
    read_lock(args.requirements)
    args.output.mkdir(mode=0o700)
    import pip
    from pip._vendor.packaging import markers
    from pip._internal.cli.main import main as pip_main
    original_environment = markers.default_environment
    # Restore after invocation; this modification is local to this short-lived
    # verifier process and never affects application or global Python settings.
    markers.default_environment = lambda: dict(LINUX_ENV)
    command = ["--isolated", "download", "--index-url", "https://pypi.org/simple", "--require-hashes",
               "--only-binary=:all:", "--python-version", "3.12", "--implementation", "cp", "--abi", "cp312",
               "--dest", str(args.output), "-r", str(args.requirements), "--disable-pip-version-check", "--no-cache-dir"]
    for platform in PLATFORMS:
        command.extend(["--platform", platform])
    try:
        code = pip_main(command)
    finally:
        markers.default_environment = original_environment
    if code:
        return code
    report = {"ok": True, "targetEnvironment": LINUX_ENV, "pipVersion": pip.__version__,
              "requirementsSha256": hashlib.sha256(args.requirements.read_bytes()).hexdigest(),
              "scope": "Wheel resolution, target marker closure and SHA-256 verification only; no installation/runtime claim",
              **validate_wheel_graph(args.output, args.requirements)}
    (args.output / "verification.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"ok": True, "wheelCount": len(report["wheels"]), "report": str(args.output / "verification.json")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
