# Portal Source Provenance

## Baseline status

This directory is the canonical ClassBoard Games Portal application-code source as of 25 August 2026.

The designation applies to the safe application-code baseline described below
and to the specifically recorded production source and Passenger checks. It
does not certify credentials, environment-variable values, runtime data, or
unrecorded hosting-control-plane settings.

## Production comparison

A sanitised, read-only export of the deployed production Portal was compared with this source using exact per-file SHA-256 hashes.

Before hashing, a fail-closed filename and file-type inventory confirmed that the comparison export contained:

- 104 regular, safely comparable application files;
- no symlinks or special files;
- no secrets, runtime environments, databases, uploads, logs, caches, backups, or generated runtime files by excluded filename or path; and
- only `storage/README.txt` beneath `storage/`.

Comparison result:

- 104 of 104 safely comparable files were byte-for-byte identical;
- no comparable file existed only in this source;
- no comparable file existed only in the production export; and
- no same-path file had a different SHA-256 hash.

The SHA-256 of the original 106-entry provisional comparison manifest was:

`9027204b0137f36942ebb96fc2f56ff7d344f14adc28e1f372af397fbefb3b70`

Two entries in that manifest were intentionally excluded from the safe export.
Their production-baseline hashes were subsequently verified directly on the
server as recorded below.

## Resolved production source checks

The remaining source checks were completed after hosting control-panel access
was restored:

- The deployed production-baseline `.env.example` SHA-256 is
  `3a109acf697e1045fe5f46d9071483ad2293117a6e49607fe1627dafca5dee3a`.
- The sibling production `upload/.htaccess` SHA-256 is
  `d7e0bca052ae2749f9f3c95876b592801da8f1a5fafa16337cd8219ae72b4bed`.
- Both hashes exactly match their original production-baseline values.

This hash result concerns the verified baseline. A later feature branch may
deliberately update the safe `.env.example`; such a candidate change does not
alter the historical production-baseline result.

## Resolved Passenger identity

The active production Setup Python App identity was verified as:

- Python `3.12.14`;
- application root `classboardgames.com/portal`;
- application URL `classboardgames.com/upload`;
- startup file `passenger_wsgi.py`;
- entry point `application`; and
- dependency configuration manifest `requirements.txt`.

No credential or environment-variable value was inspected or recorded for this
provenance document. The Passenger log location remains unrecorded; that is a
non-blocking operational note rather than a source-equivalence or application-
identity blocker.

## Repository boundary

This baseline contains Portal application source, startup modules, source schemas and migrations, tests, documentation, dependency manifests, static assets, templates, scripts, and safe examples.

It excludes credentials, real environment files, virtual environments, installed packages, databases and dumps, runtime storage, user uploads and generated games, logs, caches, backups, archives, editor metadata, and generated build output. Runtime storage is excluded except for `storage/README.txt`.

The source-controlled startup modules `passenger_wsgi.py`, `wsgi.py`, and
`run.py` are part of the verified application baseline. The active Passenger
identity recorded above confirms the production interpreter and entry-point
selection without extending this provenance claim to secrets, environment
values, process state, logs, or runtime data.
