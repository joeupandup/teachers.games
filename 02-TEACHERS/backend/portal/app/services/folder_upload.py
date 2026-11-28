"""Accept a selected folder through the existing immutable package workflow.

The browser sends file bytes and relative names. We never read a client-supplied
filesystem path, rewrite a game, install dependencies, or execute build commands.
"""
from ..i18n import t
import io
import json
import stat
import zipfile

from .. import config
from .game_validate import _safe_member, MAX_ARCHIVE_PATH_BYTES, validate_zip_bytes


def package_folder(uploads, path_manifest=""):
    uploads = [item for item in uploads if item.filename]
    if not uploads:
        raise ValueError(t('val.folder.empty'))
    if len(uploads) > config.MAX_EXTRACTED_GAME_FILES:
        raise ValueError(t('val.folder.tooManyFiles', max_files=(f'{config.MAX_EXTRACTED_GAME_FILES:,}')))
    if path_manifest:
        if len(path_manifest) > config.MAX_EXTRACTED_GAME_FILES * (MAX_ARCHIVE_PATH_BYTES * 6 + 8):
            raise ValueError(t('val.folder.listTooLarge'))
        try:
            paths = json.loads(path_manifest)
        except (ValueError, TypeError):
            raise ValueError(t('val.folder.listUnreadable')) from None
        if not isinstance(paths, list) or len(paths) != len(uploads):
            raise ValueError(t('val.folder.listIncomplete'))
    else:
        # Browsers that submit relative multipart filenames work without JS too.
        paths = [item.filename for item in uploads]

    entries = []
    for item, path in zip(uploads, paths):
        if (not isinstance(path, str) or not _safe_member(path) or path.endswith("/")
                or path.split("/")[-1] != item.filename.split("/")[-1]):
            raise ValueError(t('val.folder.unsafePath'))
        entries.append((path, item))

    # Fixed order, timestamps and attributes make an interrupted upload retry
    # identical. Original file bytes and relative directory hierarchy are kept.
    package = io.BytesIO()
    total = 0
    with zipfile.ZipFile(package, "w", compression=zipfile.ZIP_STORED, allowZip64=False) as archive:
        for path, item in sorted(entries, key=lambda entry: entry[0]):
            allowance = min(config.MAX_INDIVIDUAL_GAME_FILE_BYTES,
                            config.MAX_GAME_PACKAGE_BYTES - total)
            data = item.read(allowance + 1)
            if len(data) > config.MAX_INDIVIDUAL_GAME_FILE_BYTES:
                raise ValueError(t('val.folder.file25'))
            total += len(data)
            if total > config.MAX_GAME_PACKAGE_BYTES:
                raise ValueError(t('val.folder.smaller50'))
            entry = zipfile.ZipInfo(path, date_time=(1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(entry, data)
            if package.tell() > config.MAX_GAME_PACKAGE_BYTES:
                raise ValueError(t('val.folder.names50'))
    data = package.getvalue()
    # The 50 MiB rule counts this generated ZIP, including the 76 bytes plus
    # twice the path length per file and 22 bytes that ZIP itself adds (the
    # upload pages use the same sum). When those push it over, say so in folder
    # terms rather than with the generic package message.
    if len(data) > config.MAX_GAME_PACKAGE_BYTES:
        raise ValueError(t('val.folder.names50'))
    validation = validate_zip_bytes(data, mode="static_zip")
    # Keep the existing archive validator authoritative for every path, file
    # type, collision, HTML entry, secret, and byte boundary.
    if not validation["ok"]:
        validation["errors"] = [t('val.folder.needIndex') if message == t('val.zip.needIndex')
                                else message.replace("Browser-ready ZIP", "Game folder")
                                .replace("browser-ready ZIP", "game folder")
                                .replace("inside ZIP", "in the folder")
                                for message in validation["errors"]]
    validation["submitted_as"] = "folder"
    return validation, data
