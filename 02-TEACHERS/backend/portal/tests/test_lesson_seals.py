import base64
import json
import subprocess
import unittest
import zlib
from datetime import datetime, timezone

from app.services.lesson_seals import PureSigningKey, lesson_link, seal_lesson, seal_message


class LessonSealTests(unittest.TestCase):
    # RFC 8032 §7.1, tests 1, 2 and 3.
    RFC_VECTORS = (
        (
            "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
            "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a",
            "",
            "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
            "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b",
        ),
        (
            "4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
            "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c",
            "72",
            "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da"
            "085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00",
        ),
        (
            "c5aa8df43f9f837bedb7442f31dcb7b166d38535076f094b85ce3a2e0b4458f7",
            "fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025",
            "af82",
            "6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac"
            "18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a",
        ),
    )

    def test_rfc_8032_vectors(self):
        for seed, public, message, signature in self.RFC_VECTORS:
            with self.subTest(message=message):
                signer = PureSigningKey(bytes.fromhex(seed))
                self.assertEqual(signer.public_key_bytes.hex(), public)
                self.assertEqual(signer.sign(bytes.fromhex(message)).hex(), signature)

    def test_seal_and_fragment_are_verified_independently(self):
        signer = PureSigningKey(bytes.fromhex(self.RFC_VECTORS[0][0]))
        now = datetime(2026, 11, 21, tzinfo=timezone.utc)
        lesson = {
            "format": "cbg-lesson/1",
            "title": "Apple",
            "sets": [{"id": "words", "type": "word-list", "items": [{"text": "apple"}]}],
            "share": {"id": "tg.AAAAAAAAAAAAAAAAAAAAAA", "made_by": "teachers-games"},
        }
        sealed = seal_lesson(lesson, kid="fixture", key=signer, now=now)
        self.assertNotIn("seal", lesson)
        self.assertEqual(sealed["seal"]["expires"], "2027-02-19T00:00:00Z")
        signature = sealed["seal"]["sig"]
        vectors = [
            (seal_message(sealed), True),
            (seal_message({**sealed, "title": "Apples"}), False),
            (seal_message(sealed).replace(b"seal/1", b"seal/2", 1), False),
        ]
        script = """
        const {createPublicKey, verify} = require("node:crypto");
        const {readFileSync} = require("node:fs");
        const {key, sig, vectors} = JSON.parse(readFileSync(0, "utf8"));
        const publicKey = createPublicKey({
          key: Buffer.from("302a300506032b6570032100" + key, "hex"),
          format: "der", type: "spki"
        });
        for (const [message, okay] of vectors) {
          if (verify(null, Buffer.from(message, "hex"), publicKey, Buffer.from(sig, "base64url")) !== okay) {
            process.exit(1);
          }
        }
        """
        subprocess.run(
            ["node", "-e", script],
            input=json.dumps({
                "key": signer.public_key_bytes.hex(), "sig": signature,
                "vectors": [(message.hex(), result) for message, result in vectors],
            }),
            text=True, check=True, timeout=15,
        )
        link = lesson_link(sealed, board_origin="https://classboardgames.com")
        kind, data, crc = link.split("/#lesson=", 1)[1].split(".")
        raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
        if kind == "z":
            raw = zlib.decompress(raw, -zlib.MAX_WBITS)
        self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
        self.assertEqual(json.loads(raw), sealed)
