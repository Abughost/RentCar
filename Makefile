mig:
	python3 manage.py makemigrations
	python3 manage.py migrate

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