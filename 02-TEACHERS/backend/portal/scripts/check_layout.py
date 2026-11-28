#!/usr/bin/env python3
"""Check supplied deployment paths without importing the app or touching data.

Use the effective paths from the Python app configuration and every cPanel
Domains document root. This checks containment and local access, not HTTP
access controls, provider quotas, or the correctness of supplied settings.
"""
import argparse
import json
import os
import stat
from pathlib import Path


def within(path, root):
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def check_layout(app_root, storage_root, public_roots, config_file=None, sqlite_file=None):
    roots = [Path(root).resolve() for root in public_roots]
    results = []

    def record(name, ok, detail):
        results.append({'name': name, 'ok': bool(ok), 'detail': detail})

    record('document_roots', bool(roots) and all(root.is_dir() for root in roots),
           'Every listed public document root must exist; include all domains and aliases.')
    for name, raw in [('application', app_root), ('storage', storage_root)]:
        path = Path(raw).resolve()
        record(name + '_exists', path.is_dir(), 'Directory must already exist.')
        record(name + '_private', bool(roots) and not any(within(path, root) for root in roots),
               'Must be outside every public document root, including resolved symlinks.')
    app, storage = Path(app_root).resolve(), Path(storage_root).resolve()
    record('storage_separate', not within(storage, app) and not within(app, storage),
           'Keep persistent storage separate from replaceable application code.')
    record('storage_access', storage.is_dir() and os.access(storage, os.R_OK | os.W_OK | os.X_OK),
           'Current user must be able to read/write/traverse storage. Run as the Passenger account.')
    if config_file:
        file = Path(config_file).resolve()
        record('config_private', file.is_file() and not any(within(file, root) for root in roots),
               'Protected configuration must exist outside public document roots.')
        record('config_permissions', file.is_file() and not (stat.S_IMODE(file.stat().st_mode) & 0o077),
               'Protected configuration must not grant group/other access (normally chmod 600).')
    if sqlite_file:
        file = Path(sqlite_file).resolve()
        record('sqlite_private', file.is_file() and not any(within(file, root) for root in roots),
               'Any retained SQLite database must be private; this does not migrate it to MariaDB.')
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--app-root', required=True)
    parser.add_argument('--storage-root', required=True)
    parser.add_argument('--public-root', action='append', required=True)
    parser.add_argument('--config-file')
    parser.add_argument('--sqlite-file')
    args = parser.parse_args()
    try:
        checks = check_layout(args.app_root, args.storage_root, args.public_root, args.config_file, args.sqlite_file)
    except (OSError, RuntimeError, ValueError):
        print(json.dumps({'ok': False, 'error': 'A deployment path could not be inspected.'}))
        return 2
    ok = all(item['ok'] for item in checks)
    print(json.dumps({'ok': ok, 'checks': checks,
                      'scope': 'Supplied filesystem paths only; no network/database operations or quota checks.'}, indent=2))
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
