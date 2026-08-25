FROM ghcr.io/astral-sh/uv:python3.12-alpine

# Never buffer stdout: under Docker the log collector reads it, and buffering means the
# logs of a crashing container are lost.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

# Dependencies first, so a source change does not invalidate the install layer.
COPY pyproject.toml uv.lock /app/
RUN uv sync --frozen --no-dev

COPY ./ /app
RUN chmod +x /app/entrypoint.sh

# Drop privileges: nothing the app does at runtime needs root.
# The home directory is NOT optional (no `-H`): every entrypoint command is `uv run`, and uv
# initialises a cache under $HOME on startup. Without /home/appuser it dies with
# "Failed to initialize cache at /home/appuser/.cache/uv: Permission denied" before Django
# is ever reached.
# media/ and static/ are created here so that the named volumes mounted over them inherit
# appuser ownership: Docker seeds an empty volume from the image path, and a path that does
# not exist in the image yields a root-owned volume the app cannot write to.
RUN adduser -D appuser \
    && mkdir -p /app/media /app/static \
    && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

ENTRYPOINT ["/app/entrypoint.sh"]

# Gunicorn, not runserver: the dev server is single-threaded, does not restart workers and
# is explicitly documented as unfit for production use.
CMD ["uv", "run", "gunicorn", "root.wsgi:application", \
     "--bind", "0.0.0.0:8000", \
     "--workers", "3", \
     "--timeout", "60", \
     "--access-logfile", "-", \
     "--error-logfile", "-"]
