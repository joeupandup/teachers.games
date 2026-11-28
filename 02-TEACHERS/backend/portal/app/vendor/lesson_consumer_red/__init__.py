"""Checksum pins for the accepted Lessons v1.4 consumer reference."""
from hashlib import sha256
from pathlib import Path


POLICY_SHA256 = "757d825fd48a22fc91bc1d98e7a41551c44d140b1beed80a25721b581e6bb444"
UNICODE_SHA256 = "3d6ac45d5a977bcb97475a8fcf907ee67ef9e74ca958d0f3458cf82dccaece28"
REFERENCE_SHA256 = "1c7588e794a7ffd6abb4764a02b4a98ee8fcff5c1e1c069e5efaa46e92b7b54a"


def verify_pins(folder):
    for name, expected in (
        ("consumer-red-policy.json", POLICY_SHA256),
        ("consumer-red-unicode.json", UNICODE_SHA256),
        ("consumer_red.py", REFERENCE_SHA256),
    ):
        if sha256((folder / name).read_bytes()).hexdigest() != expected:
            raise ValueError(f"Lesson consumer checksum mismatch: {name}")


verify_pins(Path(__file__).parent)
