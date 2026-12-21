#!/usr/bin/env python3
"""Put together what a host needs to run Teachers.games: one folder, one zip and a checksum list.

It copies files and nothing else: the portal's tracked files without its tests, the asset files that are
kept outside git (named one by one in 02-TEACHERS/backend/.gitignore), the contract schemas the
application reads, and the install guide. It holds no settings, no key, no database and no content: the
site it installs is empty (decisions D86 and D87). It writes only into --out, which must not exist yet and
must lie outside the checkout.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[4]
BACKEND = "02-TEACHERS/backend"
PORTAL = BACKEND + "/portal"
GUIDE = "02-TEACHERS/documentation/INSTALL-TEACHERS-GAMES.md"
TOP = "teachers-games"

# Rehearsal tools. They load games, point at this Mac, or walk a private shelf.
# The installed site stays empty (D86, D87). look_show.py is outside the portal.
NOT_ON_THE_HOST = {
    "seed_demo.py",
    "measure_first_visit.py",
    "verify_first_visit.py",
    "first_visit_chrome.mjs",
    "check_language_switch.cjs",
    "demo_content.py",
    "demo_publish_locally.py",
    "run_demo_locally.py",
    "bootstrap_staging_admin_once.py",
    "bootstrap_staging_admin_interactive.py",
    "verify_demo_walks.py",
    "verify_demo_walks.cjs",
    "audit_shelf.py",
    "audit_shelf_browser.cjs",
    "shelf_sources.py",
    "probe_shelf_network.cjs",
    "prove_shelf_network.py",
    "drill_publication_restore.py",
    "verify_publication_lock_locally.py",
    "verify_clean_walk.py",
    "verify_clean_walk.cjs",
    "look_show.py",
}


def git(*args):
    return subprocess.run(["git", "-C", str(ROOT), *args], check=True, capture_output=True).stdout.decode()


def tracked(*paths):
    return [name for name in git("ls-files", "-z", "--", *paths).split("\0") if name]


def release_assets():
    """The files 02-TEACHERS/backend/.gitignore names one by one (known issue K37). The teachers.games repository
    tracks them and has no such list, so a checkout of it has none to add."""
    path = ROOT / BACKEND / ".gitignore"
    if not path.is_file():
        return []
    listed = path.read_text(encoding="utf-8").splitlines()
    return [BACKEND + line for line in listed if line.startswith("/portal/")]


def unwanted(name):
    parts = Path(name).parts
    base = parts[-1] if parts else ""
    return (base in NOT_ON_THE_HOST or "look_show" in base
            or base == ".env" or base.startswith(".env")
            or name.startswith(PORTAL + "/tests/") or "__pycache__" in parts
            # The evacuation's practice harness runs on this Mac only (Docker, made-up data).
            or name.startswith(PORTAL + "/scripts/evacuation/practice/")
            # The copy program and the key-file tool run on the old host and the restore proof on the lead's Mac:
            # none of them on a server.
            or name in (PORTAL + "/scripts/evacuation/capture_portal.py", PORTAL + "/scripts/evacuation/key_file.py",
                        PORTAL + "/scripts/evacuation/restore_proof.py")
            or any(part.startswith("._") or part == ".DS_Store" for part in parts))


def collect():
    changed = [line for line in git("status", "--porcelain", "--", PORTAL, "03-SHARED/contracts", GUIDE).splitlines()
               if not line.startswith("??")]
    if changed:
        sys.exit("Commit the changes in the portal before bundling:\n" + "\n".join(changed[:10]))
    files = tracked(PORTAL) + [GUIDE]
    files += [name for name in tracked("03-SHARED/contracts")
              if name.count("/") == 2 and name.endswith(".schema.json")]
    assets = release_assets()
    missing = [name for name in assets if not unwanted(name) and not (ROOT / name).is_file()]
    if missing:
        sys.exit(f"{len(missing)} asset files are missing from this checkout (known issue K37), for example "
                 f"{missing[0]}. Copy them in from a complete checkout first.")
    return sorted({name for name in files + assets if not unwanted(name)}), len([a for a in assets if not unwanted(a)])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="A new folder outside the checkout.")
    args = parser.parse_args()
    out = args.out.resolve()
    if out.exists():
        parser.error("--out must be a new folder.")
    if out == ROOT or ROOT in out.parents:
        parser.error("Write the bundle outside the checkout.")
    files, asset_count = collect()
    commit = git("rev-parse", "HEAD").strip()
    tree = out / TOP
    lines, total = [], 0
    for name in files:
        source = ROOT / name
        if source.is_symlink() or not source.is_file():
            sys.exit(f"Not a plain file: {name}")
        target = tree / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        target.chmod(0o755 if name.rsplit("/", 1)[-1] in {"cbg-kill", "cbg-kill-enforce"} else 0o644)
        data = target.read_bytes()
        total += len(data)
        lines.append(f"{hashlib.sha256(data).hexdigest()}  {name}")
    (tree / "MANIFEST.sha256").write_text("\n".join(lines) + "\n", encoding="utf-8")
    release = {"what": "Teachers.games for a host: code and fixed assets only, no settings, no data, no content",
               "commit": commit, "files": len(files), "bytes": total, "assets_outside_git": asset_count,
               "application_root": f"{TOP}/{PORTAL}", "entry_point": "passenger_teachers_wsgi.py",
               "install_guide": f"{TOP}/{GUIDE}"}
    (tree / "RELEASE.json").write_text(json.dumps(release, indent=2) + "\n", encoding="utf-8")
    archive = out / f"teachers-games-{commit[:7]}.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as bundle:
        for path in sorted(tree.rglob("*")):
            if path.is_file():
                bundle.write(path, path.relative_to(out).as_posix())
    print(f"Teachers.games bundle of commit {commit[:7]}: {len(files)} files, {total:,} bytes "
          f"({asset_count} asset files from outside git).")
    print(f"Folder: {tree}")
    print(f"Zip: {archive} ({archive.stat().st_size:,} bytes, sha256 "
          f"{hashlib.sha256(archive.read_bytes()).hexdigest()})")


if __name__ == "__main__":
    main()
