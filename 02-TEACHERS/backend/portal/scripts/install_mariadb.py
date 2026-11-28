"""Read the exact scope of the new Teachers.games MariaDB account."""
import re
from urllib.parse import quote

_GRANT = re.compile(
    r"GRANT (?P<privileges>[A-Z_ ,]+) ON (?P<scope>\*|`[^`]+`|[^ .]+)\.\* TO "
    r"`?(?P<user>[A-Z0-9_]+)`?@`?(?P<host>localhost|127\.0\.0\.1|%)`?"
    r"(?: IDENTIFIED BY PASSWORD '[^']*')?\Z", re.IGNORECASE,
)


def scoped_grants(grants, database, account):
    dedicated = False
    for grant in grants:
        match = _GRANT.fullmatch(grant)
        if not match or match["user"] != account:
            return False
        name = match["scope"].strip("`")
        if name == "*":
            if match["privileges"].strip().upper() != "USAGE":
                return False
            continue
        # In a database grant, an unescaped _ or % describes a pattern.
        if re.search(r"(?<!\\)[_%]", name) or re.sub(r"\\([_%])", r"\1", name) != database:
            return False
        dedicated = True
    return dedicated


def url(data):
    return "mysql+pymysql://" + quote(data["user"], safe="") + ":" + quote(data["password"], safe="") + (
        "@localhost/" + quote(data["database"], safe=""))
