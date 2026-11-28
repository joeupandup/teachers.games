"""Phase 3 route expectations independent of the application classifiers."""

BOARD = "/api/public/v1/"
PHONE = "/api/v1/pairings/"
RECORDS = "/api/community/lesson-records"
BOARD_ORIGIN = "https://classboardgames.com"

BOARD_POSTS = {
    BOARD + "lessons/search": "search",
    BOARD + "lesson-codes/lookup": "lookup",
    BOARD + "pairings": "create_pair",
    BOARD + "pairings/poll": "poll",
    BOARD + "pairings/pack": "pack",
    BOARD + "pairings/end": "end_pair",
    BOARD + "pairings/save-playlist": "propose",
}
PHONE_POSTS = {
    PHONE + "claim": "claim",
    PHONE + "send": "send",
    PHONE + "stop": "stop",
    PHONE + "pending-save": "pending",
    PHONE + "save-confirm": "confirm",
}
SHARE_POSTS = {
    RECORDS + "/sharing": "sharing",
    RECORDS + "/share": "share",
    RECORDS + "/move-code": "move",
    RECORDS + "/stop-share": "stop_share",
    RECORDS + "/file": "lesson_file",
    RECORDS + "/link": "link",
}

PHASE3_ROUTES = (
    *(("POST", "lesson_sharing." + endpoint, path) for path, endpoint in BOARD_POSTS.items()),
    *(("OPTIONS,POST", "lesson_sharing." + endpoint, path)
      for path, endpoint in (PHONE_POSTS | SHARE_POSTS).items()),
    ("GET,HEAD,OPTIONS", "lesson_sharing.send_page", "/send"),
    ("OPTIONS,POST", "game_lessons.preview", RECORDS + "/preview"),
    ("OPTIONS,POST", "game_lessons.trust", "/admin/games/<int:game_id>/lesson-trust"),
    ("GET,HEAD,OPTIONS", "game_lessons.wrapper", "/lesson-player/<slug>/<int:number>"),
    ("GET,HEAD,OPTIONS", "play_api.lesson_frame", "/play-frame/<slug>/_lesson/<int:number>"),
    ("GET,HEAD,OPTIONS", "play_api.lesson_asset", "/game-asset/<slug>/_lesson/<int:number>/<path:asset_path>"),
)


PHASE4_ROUTES = (
    ("GET,HEAD,OPTIONS", "lesson_library_pages.index", "/library"),
    ("GET,HEAD,OPTIONS", "lesson_library_pages.category_index", "/library/<facet>"),
    ("GET,HEAD,OPTIONS", "lesson_library_pages.category", "/library/<facet>/<code>"),
    ("GET,HEAD,OPTIONS", "lesson_library_pages.book", "/library/book/<series>"),
    ("GET,HEAD,OPTIONS", "lesson_library_pages.book", "/library/book/<series>/<book>"),
    ("GET,HEAD,OPTIONS", "lesson_library_pages.book", "/library/book/<series>/<book>/<int:unit>"),
    ("GET,HEAD,OPTIONS", "lesson_library_pages.typeahead", "/library/categories.json"),
    ("OPTIONS,POST", "lesson_library_pages.search_lessons", "/api/lesson-library/search"),
    ("GET,HEAD,OPTIONS", "lesson_library_pages.ready", "/library/ready/<shape>/<topic>"),
    ("GET,HEAD,OPTIONS", "lesson_library_pages.lesson", "/library/lesson/<public_id>"),
    ("OPTIONS,POST", "lesson_owner_search.search", RECORDS + "/search"),
)


PHASE5_ROUTES = (
    ("GET,HEAD,OPTIONS", "lesson_library_moderation.listing_page", "/dashboard/lesson-listing"),
    ("GET,HEAD,OPTIONS", "lesson_library_moderation.editor_queue", "/admin/lesson-reviews"),
    ("GET,HEAD,OPTIONS", "lesson_library_moderation.report_lesson", "/library/report/<public_id>"),
    ("GET,HEAD,OPTIONS", "lesson_library_moderation.rights_page", "/library/rights"),
    ("GET,HEAD,OPTIONS", "lesson_library_moderation.organize", "/dashboard/lesson-organize"),
    *[
        ("OPTIONS,POST", "lesson_library_moderation." + handler, path)
        for handler, path in (
            ("submit", "/api/community/lesson-records/list"),
            ("submit", "/api/community/lesson-records/update-listing"),
            ("listing_preview", "/api/community/lesson-records/list-preview"),
            ("copy_listed", "/api/community/lesson-records/copy-listed"),
            ("unlist", "/api/community/lesson-records/unlist"),
            ("editor_action", "/api/admin/lesson-reviews/action"),
            ("editor_rights", "/api/admin/lesson-reviews/rights"),
            ("editor_report", "/api/admin/lesson-reviews/report"),
            ("report", "/api/community/lesson-reports"),
            ("rights", "/api/community/lesson-rights"),
            ("save_class", "/api/community/lesson-classes/save"),
            ("save", "/api/community/lesson-library/save"),
            ("unsave", "/api/community/lesson-library/unsave"),
            ("merit", "/api/community/lesson-library/merit"),
            ("collection", "/api/community/lesson-library/collection"),
            ("collect", "/api/community/lesson-library/collect"),
            ("playlist", "/api/community/lesson-playlists"),
        )
    ],
)
