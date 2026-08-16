#!/bin/sh
# exit immediately if a command exits with a non-zero status
set -e

# `makemigrations` deliberately does NOT run here. Generating migrations at boot means the
# schema depends on whichever container started first, and a model change nobody reviewed
# gets applied to production silently. Migrations are authored in development, committed,
# and only applied here.
echo "Applying database migrations..."
uv run python3 manage.py migrate --noinput

echo "Seeding the default admin account..."
uv run python3 manage.py seed_admin

echo "Collecting static files..."
uv run python3 manage.py collectstatic --noinput

echo "Starting application server..."
exec "$@"
