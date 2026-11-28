#!/usr/bin/env python3
"""Put together the first commit of the teachers.games repository: Teachers.games on its own, with no history.

The owner, 26 Nov 2026: the code goes on GitHub, in a new repository called teachers.games that another agent sets
up. This writes into a new folder outside the checkout exactly what belongs there:
- the portal's tracked files, its tests and tools included;
- the asset files kept outside git (named in 02-TEACHERS/backend/.gitignore), so the repository runs on its own;
- the contract schemas the portal reads, and the install guide;
- the two things outside the portal that its tests read: the owner's 40 avatar pictures and one design catalogue;
- a README and a .gitignore for the repository's root.

Nothing else from this workspace goes in: not the owner's games, the records, the delegated work, the designs, the
evidence, or this workspace's git history. It writes no settings, keys, data or content.

Then, in that folder: git init -b main && git add -A && git commit, and push it to the new repository.
"""
import argparse
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_host_bundle as bundle  # noqa: E402  the same roots, tracked files and asset list

ROOTS = (bundle.PORTAL + "/", "03-SHARED/contracts/")
# Read by the portal's own tests (test_avatar_set, test_lesson_search), so the repository's suite runs by itself.
TEST_SOURCES = ("04-DESIGN/avatars/pocket-console-40-avatars/",)
TEST_FILES = ("02-TEACHERS/documentation/lesson-library-design-v1.2/evidence/prototype-v1.2/catalogue.json",)

README = """# Teachers.games

The place for classroom games made by teachers: a Flask site in Python 3.12, with MariaDB in production.

- **The site** is in `02-TEACHERS/backend/portal`. Its tests run with
  `python -B scripts/run_security_tests.py --scope portal` from that folder.
- **The contract schemas** it reads are in `03-SHARED/contracts`.
- **Installing it:** see `02-TEACHERS/documentation/INSTALL-TEACHERS-GAMES.md`. To install it on a VPS of its own, see
  `02-TEACHERS/backend/portal/deploy/vps/INSTALL-ON-A-VPS.md`.

This repository holds code and fixed assets only: no settings, keys, accounts or content. The fonts are Noto Sans and
Nunito, under the SIL Open Font License; their licence files sit beside them.

Made from the ClassBoard and Teachers workspace at commit {commit}.
"""

GITIGNORE = """# Never commit settings, keys or data. The portal's own .gitignore lists more.
.env
.env.*
!.env.example
__pycache__/
*.py[cod]
._*
.DS_Store
"""


def unwanted(name):
    parts = Path(name).parts
    base = parts[-1] if parts else ""
    return ("__pycache__" in parts or any(part.startswith("._") or part == ".DS_Store" for part in parts)
            or (base.startswith(".env") and base != ".env.example"))


def names():
    """Every file the repository holds, from this workspace. Paths stay as they are here."""
    files = bundle.tracked(bundle.PORTAL) + [bundle.GUIDE]
    files += [name for name in bundle.tracked("03-SHARED/contracts")
              if name.count("/") == 2 and name.endswith(".schema.json")]
    files += bundle.tracked(*TEST_SOURCES) + [name for name in bundle.tracked(*TEST_FILES)]
    return sorted({name for name in files + bundle.release_assets() if not unwanted(name)})


def executable():
    """The files git records as executable (mode 100755)."""
    listing = bundle.git("ls-files", "-s", "-z", "--", bundle.PORTAL)
    return {entry.split("\t", 1)[1] for entry in listing.split("\0") if entry.startswith("100755 ")}


def write_tree(files, out, commit):
    out.mkdir(parents=True)
    runnable = executable()
    for name in files:
        source = bundle.ROOT / name
        if source.is_symlink() or not source.is_file():
            sys.exit(f"Not a plain file: {name}")
        target = out / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        target.chmod(0o755 if name in runnable else 0o644)
    (out / "README.md").write_text(README.format(commit=commit), encoding="utf-8")
    (out / ".gitignore").write_text(GITIGNORE, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="A new folder outside the checkout.")
    args = parser.parse_args()
    out = args.out.resolve()
    if out.exists():
        parser.error("--out must be a new folder.")
    if out == bundle.ROOT or bundle.ROOT in out.parents:
        parser.error("Write the repository outside the checkout.")
    changed = [line for line in bundle.git("status", "--porcelain", "--", bundle.PORTAL, "03-SHARED/contracts",
                                           bundle.GUIDE).splitlines() if not line.startswith("??")]
    if changed:
        sys.exit("Commit the changes in the portal first:\n" + "\n".join(changed[:10]))
    files = names()
    missing = [name for name in files if not (bundle.ROOT / name).is_file()]
    if missing:
        sys.exit(f"{len(missing)} files are missing from this checkout (the assets outside git, known issue K37), "
                 f"for example {missing[0]}. Copy them in from a complete checkout first.")
    commit = bundle.git("rev-parse", "HEAD").strip()
    write_tree(files, out, commit)
    print(f"teachers.games repository from commit {commit[:7]}: {len(files) + 2} files in {out}")
    print("Next, in that folder: git init -b main && git add -A && git commit -m 'Teachers.games'")


if __name__ == "__main__":
    main()
