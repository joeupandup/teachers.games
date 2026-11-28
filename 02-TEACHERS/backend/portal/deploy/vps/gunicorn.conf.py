"""Gunicorn settings for Teachers.games on its own VPS (D96). teachers-games.service starts it with these.

One worker, as INSTALL-TEACHERS-GAMES.md starts every host: the generated settings give each process one
database connection and no overflow. Raise it only after the first checks on the server.

nginx, on the same machine, buffers each request body before passing it on. The worker therefore receives a
53 MiB upload in one piece, and the timeout covers only the upload's synchronous checks.
"""
bind = "127.0.0.1:8000"  # loopback only: nothing outside the machine reaches gunicorn directly
workers = 1
worker_class = "sync"
timeout = 180
graceful_timeout = 30
keepalive = 2

# Only nginx on this machine may say that a request came over HTTPS (X-Forwarded-Proto). The portal's own
# rate limits read the visitor's address from X-Forwarded-For through TRUST_PROXY and TRUSTED_PROXY_IPS,
# which teachers-games.service sets to this same loopback address.
forwarded_allow_ips = "127.0.0.1"

accesslog = "-"
errorlog = "-"
capture_output = True
