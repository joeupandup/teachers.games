"""Public school IT facts derived from the running portal's player settings."""
from urllib.parse import urlsplit

from flask import current_app

from .. import config


def school_it():
    domains = [{"origin": "https://classboardgames.com", "purpose": "Website and discovery"},
               {"origin": "https://www.classboardgames.com", "purpose": "Website and discovery"},
               {"origin": config.PUBLIC_BASE_URL, "purpose": "Game pages, uploads and accounts"}]
    if config.CLEAN_INSTANCE:
        domains = domains[-1:]
    player = config.PLAYER_BASE_URL or config.PUBLIC_BASE_URL
    if urlsplit(player).netloc != urlsplit(config.PUBLIC_BASE_URL).netloc:
        domains.append({"origin": player, "purpose": "Hosted game player and assets"})
    for origin in current_app.config.get("PUBLICATION_PLAY_ORIGINS", ()):
        if origin not in {item["origin"] for item in domains}:
            domains.append({"origin": origin, "purpose": "ClassBoardGames.com releases and their files"})
    return {"domains": domains, "local": config.IS_DEV, "checks": [
        "Open a published game while signed out. Pupils do not need accounts.",
        "Test touch targets, dragging and keyboard input on the actual board.",
        "Check text from the back of the room, fullscreen and portrait or landscape layout.",
        "Start sound with a tap and check the board speakers and volume.",
        "Play a complete round on the school network, including images, sound and restart.",
    ]}
