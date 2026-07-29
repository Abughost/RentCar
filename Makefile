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

PHONE := $(word 2, $(MAKECMDGOALS))

admin:
	python3 manage.py createsuperuser --contact $(PHONE)

check:
	flake8 .
	isort .