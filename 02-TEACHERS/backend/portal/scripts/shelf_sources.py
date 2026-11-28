"""Read the owner's original games and accepted catalogue without writing either."""
from dataclasses import dataclass
import json
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile
from io import BytesIO
from urllib.parse import unquote, urlsplit

READY = {"quiz", "flying-fruit", "whack-a-mole", "flash-cards", "hangman", "unjumble",
         "word-magnets", "open-the-box"}
READY_MAC = (Path.home() / "VibeCoding/!~Sandbox/Antigravity/CBG-Delegated/"
             "07-small-games-lesson-ready/Classroom-Games-v1.2")


@dataclass(frozen=True)
class Source:
    slug: str
    folder: Path
    group: str

    def upload(self):
        if self.slug == "dolch":
            return self.folder / "Super compression/index.html", None
        members = [file for file in sorted(self.folder.rglob("*")) if file.is_file() and not file.is_symlink()
                   and not any(part.startswith(".") for part in file.relative_to(self.folder).parts)
                   and file.name not in {"MANIFEST.sha256", "DEBRAND-REPORT.md"}]
        pages = [file for file in members if file.parent == self.folder and file.suffix.lower() in {".html", ".htm"}]
        if self.group != "Hybrid" or len(members) == 1:
            if not pages:
                raise ValueError("Source entry is missing.")
            return pages[0], None
        from app.services.upload_limits import GAME_PACKAGE_MAX_BYTES
        if sum(file.stat().st_size for file in members) > GAME_PACKAGE_MAX_BYTES:
            raise ValueError("The maximum game-package size is 50 MB.")
        data = BytesIO()
        with ZipFile(data, "w", ZIP_STORED) as archive:
            for file in members:
                archive.write(file, file.relative_to(self.folder))
        data.seek(0)
        return None, data


def sources(small, hybrid, lesson_ready=None):
    groups = [(small, "Small v1.0.1"), (hybrid, "Hybrid")]
    if lesson_ready:
        groups += [(lesson_ready, "Lesson-ready v1.2")]
    for root, group in groups:
        for folder in sorted(root.iterdir()):
            if not folder.is_dir() or folder.is_symlink() or folder.name.startswith("."):
                continue
            if group != "Hybrid" and not folder.name[:2].isdigit():
                continue
            name = folder.name if group == "Hybrid" else folder.name.split("-", 1)[1].lower()
            if name == "sky-sort" or group == "Lesson-ready v1.2" and name not in READY:
                continue
            yield Source(name, folder, group)


def catalogue(workspace):
    filename = workspace / "01-CLASSBOARDGAMES/source/dev-data/option-c.snapshot.json"
    return {game["slug"]: game for game in json.loads(filename.read_bytes())["games"]}


def cover(workspace, record):
    """Resolve the accepted picture to a read-only local file, never to a URL."""
    if not record:
        return None
    value = record.get("media", {}).get("card_image", {}).get("url")
    if not value:
        return None
    path = Path(unquote(urlsplit(value).path).lstrip("/"))
    relative = Path("01-CLASSBOARDGAMES/game-cartridges/dev-fixtures")
    if ".." in path.parts or not path.is_relative_to(relative):
        raise ValueError("The accepted card image must name a file in the board's picture fixtures.")
    target = (workspace / path).resolve()
    if not target.is_relative_to((workspace / relative).resolve()):
        raise ValueError("The accepted card image escapes the board's picture fixtures.")
    return target
