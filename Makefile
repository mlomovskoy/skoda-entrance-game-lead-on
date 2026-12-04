.PHONY: setup ingest run stop test check migrate seed

# One-time: create .env, build images, create tables and the fictional demo data.
setup:
	test -f .env || cp .env.example .env
	docker compose build
	docker compose run --rm web python manage.py migrate
	docker compose run --rm web python manage.py seed_demo

# Index the Slack sample files placed unchanged in data/raw/ into data/processed/.
ingest:
	docker compose run --rm --user "$$(id -u):$$(id -g)" web python manage.py ingest_documents

# Start the app on http://localhost:8000
run:
	docker compose up

stop:
	docker compose stop

test:
	docker compose run --rm web python manage.py test journey

check:
	docker compose run --rm web python manage.py check

migrate:
	docker compose run --rm web python manage.py migrate

seed:
	docker compose run --rm web python manage.py seed_demo
