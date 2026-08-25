-- Rental.Meta declares an ExclusionConstraint that mixes an equality test on `car` (a uuid) with
-- a `&&` range overlap (apps/models/rentals.py). PostgreSQL can only build the backing GiST index
-- over a uuid column when btree_gist is installed; without it `migrate` dies with
-- "data type uuid has no default operator class for access method gist".
--
-- This lives here rather than in a Django migration on purpose. Migrations are gitignored
-- (.gitignore:86) and every clone regenerates 0001_initial with `make mig`, so a hand-added
-- BtreeGistExtension() operation would be lost for the next person. The extension is a property
-- of the database, so the database creates it.
--
-- Runs only on the FIRST start of an empty pg_data volume, against POSTGRES_DB. On a volume that
-- already exists, create it by hand once:
--   docker compose exec postgres_service psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
--     -c 'CREATE EXTENSION IF NOT EXISTS btree_gist'
--   docker compose exec postgres_service psql -U "$POSTGRES_USER" -d template1 \
--     -c 'CREATE EXTENSION IF NOT EXISTS btree_gist'

-- POSTGRES_DB: initdb creates it before this script runs, so it does not inherit from template1.
CREATE EXTENSION IF NOT EXISTS btree_gist;

-- template1: every database created afterwards is copied from it. Django's test runner builds
-- test_<name> from template1 on every run, so without this `manage.py test` fails on the same
-- constraint even when the main database is fine.
\connect template1
CREATE EXTENSION IF NOT EXISTS btree_gist;
