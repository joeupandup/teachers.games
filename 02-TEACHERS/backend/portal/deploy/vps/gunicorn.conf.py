"""Gunicorn settings for Teachers.games on its own VPS (D96). teachers-games.service starts it with these.

One worker, as INSTALL-TEACHERS-GAMES.md starts every host. More workers come from one setting,
TEACHERS_WEB_WORKERS (1 to 8), in the site's private settings file or in the service's own environment;
"setup-server.sh workers <n>" writes it and restarts the site.

The sum to keep in mind: every worker is its own process with its own database pool, so the site holds at most
    workers x (DB_POOL_SIZE + DB_MAX_OVERFLOW)
connections. As installed that is one and one spare for each worker (the spare is set in teachers-games.service),
so 4 workers hold at most 8 of the 151 connections MariaDB allows as Ubuntu installs it. Raise the workers only
after the class test (scripts/evacuation/class_test.py) on this server says it helps.

nginx, on the same machine, buffers each request body before passing it on. The worker therefore receives a
53 MiB upload in one piece, and the timeout covers only the upload's synchronous checks.
"""
import os
import re


def _workers():
    """TEACHERS_WEB_WORKERS from the environment, else from the site's private settings file, else 1."""
    value = os.environ.get("TEACHERS_WEB_WORKERS")
    settings = os.environ.get("CBG_ENV_FILE", "")
    if value is None and settings and os.path.isfile(settings):
        with open(settings, encoding="utf-8") as stream:
            for line in stream:
                found = re.match(r'\s*TEACHERS_WEB_WORKERS\s*=\s*"?([^"\s]*)"?\s*$', line)
                if found:
                    value = found.group(1)
    if value is None or value == "":
        return 1
    if not re.fullmatch(r"[1-8]", value):
        raise SystemExit("TEACHERS_WEB_WORKERS must be a number from 1 to 8.")
    return int(value)


bind = "127.0.0.1:8000"  # loopback only: nothing outside the machine reaches gunicorn directly
workers = _workers()
worker_class = "sync"
timeout = 180
graceful_timeout = 30
keepalive = 2
# A tool that connects (docs/CONNECTOR.md) asks its question in the address, and the question goes through the sign-in
# page once more. gunicorn's own limit of 4094 characters could cut one off. nginx passes on up to 8 KB as installed.
limit_request_line = 8190

# Only nginx on this machine may say that a request came over HTTPS (X-Forwarded-Proto). The portal's own
# rate limits read the visitor's address from X-Forwarded-For through TRUST_PROXY and TRUSTED_PROXY_IPS,
# which teachers-games.service sets to this same loopback address.
forwarded_allow_ips = "127.0.0.1"

accesslog = "-"
errorlog = "-"
capture_output = True
