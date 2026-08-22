FROM ghcr.io/astral-sh/uv:python3.12-alpine

# Never buffer stdout: under Docker the log collector reads it, and buffering means the
# logs of a crashing container are lost.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_CACHE_DIR=/app/.cache/uv

WORKDIR /app

# Dependencies first, so a source change does not invalidate the install layer.
COPY pyproject.toml uv.lock /app/
RUN uv sync --frozen --no-dev

COPY ./ /app
RUN chmod +x /app/entrypoint.sh

# Drop privileges: nothing the app does at runtime needs root.
RUN adduser -D -H appuser && chown -R appuser:appuser /app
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
