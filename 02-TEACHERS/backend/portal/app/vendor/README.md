# Pure-Python lesson dependencies

- `rfc8785` 0.1.4 implements JSON canonicalization. The original wheel is
  `rfc8785-0.1.4-py3-none-any.whl` with SHA-256
  `520d690b448ecf0703691c76e1a34a24ddcd4fc5bc41d589cb7c58ec651bcd48`.
  Both implementation files and the Apache 2.0 license are unmodified.
- `pure25519` 0.0.1 implements Ed25519. The original source distribution is
  `pure25519-0.0.1.tar.gz` with SHA-256
  `8982b990294efc7bef12d8e89e3e3d0a8249ef7e21adf567660941fce255033d`.
  PyPI's source metadata identifies Brian Warner as the author and MIT as
  the license. Only `basic.py` and `eddsa.py` are included. Their only
  change is the relative import in `eddsa.py`.
