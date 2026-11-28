from __future__ import annotations

import json
import os
import unittest
from pathlib import Path


os.environ.setdefault("CBG_DEV", "1")
os.environ.setdefault("CBG_SKIP_DOTENV", "1")
os.environ.setdefault("SECRET_KEY", "terminal-contract-tests-use-no-real-secret")

from app.services.terminal_capability import (  # noqa: E402
    InvalidCapability,
    LaunchCapabilityService,
    hash_jti,
)


FIXTURE = json.loads(
    (Path(__file__).with_name("fixtures") / "terminal-launch-capability.json").read_text(
        encoding="utf-8"
    )
)


class TerminalCapabilityTests(unittest.TestCase):
    def service(self):
        return LaunchCapabilityService(
            keys={FIXTURE["kid"]: FIXTURE["secret"]},
            active_kid=FIXTURE["kid"],
            issuer=FIXTURE["claims"]["iss"],
            audience=FIXTURE["claims"]["aud"],
            clock=lambda: FIXTURE["now"],
        )

    def test_python_issuer_matches_shared_golden_token(self):
        claims = FIXTURE["claims"]
        issued = self.service().issue(
            subject=claims["sub"],
            project_id=claims["project_id"],
            run_id=claims["run_id"],
            scopes=claims["scopes"],
            ttl_seconds=claims["exp"] - claims["iat"],
            jti=claims["jti"],
        )
        self.assertEqual(FIXTURE["token"], issued.token)
        self.assertEqual(claims, issued.claims.to_payload())

    def test_python_verifier_accepts_node_member_order(self):
        verified = self.service().verify(FIXTURE["nodeToken"])
        self.assertEqual(FIXTURE["claims"], verified.to_payload())

    def test_expiry_tampering_and_cross_environment_audience_fail_closed(self):
        service = self.service()
        with self.assertRaises(InvalidCapability):
            service.verify(FIXTURE["token"], now=FIXTURE["claims"]["exp"])
        header, payload, signature = FIXTURE["token"].split(".")
        altered = f"{header}.{payload[:-1]}{'A' if payload[-1] != 'A' else 'B'}.{signature}"
        with self.assertRaises(InvalidCapability):
            service.verify(altered)
        wrong_audience = LaunchCapabilityService(
            keys={FIXTURE["kid"]: FIXTURE["secret"]},
            active_kid=FIXTURE["kid"],
            issuer=FIXTURE["claims"]["iss"],
            audience="https://terminal-staging.classboardgames.com",
            clock=lambda: FIXTURE["now"],
        )
        with self.assertRaises(InvalidCapability):
            wrong_audience.verify(FIXTURE["token"])

    def test_jti_is_persisted_only_as_sha256_shape(self):
        digest = hash_jti(FIXTURE["claims"]["jti"])
        self.assertRegex(digest, r"^[0-9a-f]{64}$")
        self.assertNotIn(FIXTURE["claims"]["jti"], digest)


if __name__ == "__main__":
    unittest.main()
