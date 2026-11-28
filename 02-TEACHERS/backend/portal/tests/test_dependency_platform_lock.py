"""Guard platform-specific dependency completeness using real package metadata."""
import importlib.util
import hashlib
from importlib.metadata import requires
from pathlib import Path
import tempfile
import unittest
import zipfile

from pip._vendor.packaging.requirements import Requirement


PORTAL = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("linux_lock", PORTAL / "scripts/verify_linux_lock.py")
verification = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verification)


class DependencyPlatformLockTests(unittest.TestCase):
    def test_sqlalchemy_platform_dependencies_are_locked_for_all_upstream_machines(self):
        locked = verification.read_lock(PORTAL / "requirements-lock.txt")
        requirements = [Requirement(value) for value in requires("SQLAlchemy")]
        for machine in ("x86_64", "aarch64", "ppc64le", "amd64", "AMD64", "win32", "WIN32", "arm64"):
            environment = {**verification.LINUX_ENV, "platform_machine": machine, "extra": ""}
            active = {name: entry for name, entry in locked.items() if entry["requirement"].marker is None or entry["requirement"].marker.evaluate(environment)}
            for requirement in requirements:
                if requirement.marker is not None and not requirement.marker.evaluate(environment):
                    continue
                name = requirement.name.lower().replace("_", "-")
                with self.subTest(machine=machine, dependency=name):
                    self.assertIn(name, active, "Target dependency is missing from the hashed lock")
                    self.assertTrue(requirement.specifier.contains(active[name]["version"]))

    def test_greenlet_marker_matches_actual_sqlalchemy_metadata(self):
        locked = verification.read_lock(PORTAL / "requirements-lock.txt")
        dependency = next(Requirement(value) for value in requires("SQLAlchemy") if value.startswith("greenlet") and "platform_machine" in value)
        greenlet = locked["greenlet"]["requirement"]
        self.assertIsNotNone(greenlet.marker)
        for machine in ("x86_64", "aarch64", "ppc64le", "amd64", "AMD64", "win32", "WIN32", "arm64", "riscv64", "s390x"):
            environment = {**verification.LINUX_ENV, "platform_machine": machine, "extra": ""}
            with self.subTest(machine=machine):
                self.assertEqual(greenlet.marker.evaluate(environment), dependency.marker.evaluate(environment))

    def test_wheel_graph_uses_own_metadata_and_ignores_vendored_dist_info(self):
        with tempfile.TemporaryDirectory(prefix="cbg-wheel-metadata-") as raw:
            root = Path(raw)
            wheel = root / "example-1.0-py3-none-any.whl"
            with zipfile.ZipFile(wheel, "w") as archive:
                archive.writestr("example-1.0.dist-info/METADATA", "Metadata-Version: 2.1\nName: example\nVersion: 1.0\n")
                archive.writestr("example/_vendor/nested-1.0.dist-info/METADATA", "Name: nested\nVersion: 1.0\nRequires-Dist: intentionally-absent\n")
            lock = root / "requirements.txt"
            lock.write_text("example==1.0 --hash=sha256:" + hashlib.sha256(wheel.read_bytes()).hexdigest() + "\n")
            self.assertEqual(set(verification.validate_wheel_graph(root, lock)["wheels"]), {"example"})

    def test_wheel_graph_rejects_missing_linux_only_dependency_on_any_host(self):
        with tempfile.TemporaryDirectory(prefix="cbg-wheel-dependency-") as raw:
            root = Path(raw)
            wheel = root / "example-1.0-py3-none-any.whl"
            with zipfile.ZipFile(wheel, "w") as archive:
                archive.writestr("example-1.0.dist-info/METADATA", 'Metadata-Version: 2.1\nName: example\nVersion: 1.0\nRequires-Dist: greenlet>=1; platform_machine == "x86_64"\n')
            lock = root / "requirements.txt"
            lock.write_text("example==1.0 --hash=sha256:" + hashlib.sha256(wheel.read_bytes()).hexdigest() + "\n")
            with self.assertRaisesRegex(ValueError, "greenlet"):
                verification.validate_wheel_graph(root, lock)


if __name__ == "__main__":
    unittest.main()
