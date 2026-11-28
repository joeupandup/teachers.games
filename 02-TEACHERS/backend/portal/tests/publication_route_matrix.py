"""Release B routes added to the preserved ground inventory."""

PUBLICATION_ROUTES = [
    "GET,HEAD,OPTIONS revival.profile_data /api/profile/<username>",
    "GET,HEAD,OPTIONS revival.profile_page /api/profile/page/<username>",
    "GET,HEAD,OPTIONS revival.teacher_shares /api/teacher-shares/<path:resource>",
    "GET,HEAD,OPTIONS public.report_page /games/<slug>/report",
    "GET,HEAD,OPTIONS admin.listing_queue /admin/listings",
    "GET,HEAD,OPTIONS,POST admin.listing_review /admin/listings/<int:game_id>",
    "GET,HEAD,OPTIONS admin.listing_preview /admin/listings/<int:game_id>/_preview_session/<capability>/<path:asset>",
]
