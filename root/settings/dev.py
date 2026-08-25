"""Dev/staging — a prod-like environment reached over Docker, not a developer's own machine.

Identical to local.py: nothing here overrides a value. Moving from local to dev is a matter of
pointing DJANGO_SETTINGS_MODULE at this module and handing it a dev-flavoured .env (DEBUG=False,
explicit ALLOWED_HOSTS, container hostnames for Postgres/Redis/MinIO) — no code changes.
"""

from .local import *  # noqa: F401,F403
