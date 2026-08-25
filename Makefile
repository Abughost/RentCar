mig:
	python3 manage.py makemigrations
	python3 manage.py migrate

# Idempotent — creates the ADMIN_USERNAME account if it is missing, repairs its flags if not.
seed_admin:
	python3 manage.py seed_admin

# Native equivalent of what entrypoint.sh does in Docker.
run: mig seed_admin
	python3 manage.py runserver

msg:
	python3 manage.py makemessages -l uz -l en

compile_msg:
	python3 manage.py compilemessages -i .venv

dbshell:
	docker compose exec postgres_service psql -U postgres -d rent_car

# "user" seeds the author that cars.json references; without it the load fails on a foreign key.
loaddata:
	python3 manage.py loaddata user carbrand carcategory carcolor feature carfeature cars carprice

# Idempotent — seeds 20 cross-linked test rows for every model (users, cars, rentals, news...).
seed_test_data:
	python3 manage.py seed_test_data

PHONE := $(word 2, $(MAKECMDGOALS))

admin:
	python3 manage.py createsuperuser --contact $(PHONE)

test:
	python3 manage.py test apps.tests --noinput

# What CI runs: lint, import order, then the suite. `isort --check-only` reports without
# rewriting, so a dirty tree fails the build instead of being silently fixed.
check:
	flake8 .
	isort --check-only .
	python3 manage.py test apps.tests --noinput

# Refuses to boot on a dev SECRET_KEY, empty ALLOWED_HOSTS or OTP_DEBUG_PRINT=True, then runs
# Django's own deployment audit. Run before every release.
check_prod:
	DJANGO_SETTINGS_MODULE=root.settings.prod python3 manage.py check --deploy

docker-up:
	docker compose up --build -d

docker-down:
	docker compose down

.PHONY: mig seed_admin run msg compile_msg dbshell loaddata seed_test_data admin test check check_prod docker-up docker-down