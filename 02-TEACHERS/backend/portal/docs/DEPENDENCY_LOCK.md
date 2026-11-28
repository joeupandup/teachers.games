# Platform-complete dependency verification

The deployment lock retains its previously tested package versions and now
includes `greenlet==3.5.5`, with all 79 release SHA-256 hashes published by
[PyPI](https://pypi.org/pypi/greenlet/3.5.5/json). Its environment marker matches
[SQLAlchemy 2.0.51's declared platform requirement](https://pypi.org/pypi/SQLAlchemy/2.0.51/json):
`aarch64`, `ppc64le`, `x86_64`, `amd64`, `AMD64`, `win32`, or `WIN32`.
The package is not selected on the current Mac's `arm64` marker, matching the
upstream dependency. Python 3.12 is the deployment verification target.

The prior lock omitted this transitive dependency because the local Mac did
not require it. Hash-checking a Mac installation therefore passed while Linux
installation refused the missing pin. A lock must cover every supported target's
active dependency graph; copying `pip freeze` from one machine is insufficient.
There was no checked-in cross-platform lock-generation command accompanying
the old file. Preserve existing pins during a narrow repair, obtain hashes from
the exact official release metadata, and verify native/target resolution before
shipping a replacement lock. Do not disable hash checking or use `--no-deps`
to bypass an incomplete lock.

## Linux wheel verification from macOS

```sh
python3.12 scripts/verify_linux_lock.py \
  --output /absolute/new/private/linux-wheel-verification
```

This verifier runs `pip download` against the official PyPI index with
`--require-hashes`, `--only-binary=:all:`, CPython 3.12 ABI tags and Linux x86_64
manylinux platform tags through glibc 2.28. It explicitly sets PEP 508 marker
evaluation to the Linux target: pip's `--platform` flag alone selects wheel tags
while still evaluating platform markers on the host running pip.

After resolution, it independently reads the downloaded wheel metadata, verifies
every wheel against its exact pin/hash, and checks that every active Linux
`Requires-Dist` dependency is present and satisfies its version constraint.
`verification.json` records the target marker values, pip version, lock checksum,
wheel checksums and active dependency edges. The output must be new; old evidence
is not overwritten. `--requirements /path/to/another-lock.txt` supports negative
tests and isolated candidate comparison.

No downloaded wheel is installed or executed by this check. Native cPanel
installation is still required to prove the host's interpreter/ABI/glibc and
runtime support. If a future pip release changes the verifier's private marker
API, update and re-test the verifier rather than accepting a partial result.
The existing Linux CI hashed install remains a native installation gate.

## Regression and host checks

```sh
PYTHONDONTWRITEBYTECODE=1 python -B -m unittest discover \
  -s tests -p 'test_dependency_platform_lock.py' -v
python -m pip --isolated install --index-url https://pypi.org/simple \
  --require-hashes -r requirements-lock.txt
python -m pip check
```

The regression compares the actual installed SQLAlchemy metadata against the
hashed lock across all of its supported machine markers, including a Mac
negative control. A target download plus metadata closure check catches missing
transitive pins that a Mac-only installed-package audit would not examine.
