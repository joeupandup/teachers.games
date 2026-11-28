"""Locate the shared audit without keeping a second copy in the Portal repo."""
import os
from pathlib import Path


PORTAL_ROOT = Path(__file__).resolve().parents[1]
_default_workspace = next(
    (p for p in PORTAL_ROOT.parents if (p / "!~Dynamic Engine").is_dir()),
    PORTAL_ROOT / ".workspace-not-configured",
)
WORKSPACE = Path(os.environ.get("CBG_WORKSPACE_ROOT", _default_workspace))
AUDIT_ROOT = Path(os.environ.get(
    "CBG_SECURITY_AUDIT_ROOT", WORKSPACE / "CBG/Data/Tests/security-audit"
))


def workspace_test(test_id):
    """Tests assigned to the separately required multi-repository gate.

Supply-chain/invariant lanes inspect Engine, Site, and the original audit;
Worker lanes compare the actual sibling deployable against the Portal fixture.
Portal CI has only the Portal checkout. Never manufacture a deployable copy to
make that CI job claim it verified another repository.
    """
    module, case, method = test_id.removeprefix("tests.").split(".", 2)
    if module == "test_public_profile_urls":
        # This one contract reads the real sibling PHP facade and rewrites.
        # Keep the profile API/authorization checks in Portal-only CI.
        return method == "test_php_facade_and_rewrite_reservations_match_backend"
    if module == "test_cloudflare_player_worker_v32":
        return True
    if not module.startswith("test_security_gauntlet"):
        return False
    external_lanes = {
        "test_security_gauntlet_w2j_supply", "test_security_gauntlet_r2j", "test_security_gauntlet_r3j",
        "test_security_gauntlet_w2l_invariants", "test_security_gauntlet_r2l", "test_security_gauntlet_r3l",
        "test_security_gauntlet_w2i_worker", "test_security_gauntlet_r2i", "test_security_gauntlet_r3i",
    }
    return module in external_lanes or "worker" in (case + "." + method).lower()
