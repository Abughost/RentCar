# RentCar Documentation

Everything written about this project lives here. The repository root keeps a single
[`README.md`](../README.md) as the front page; every other document is part of this package.

---

## Start here

| # | Document | Read it when you want to… |
|---|---|---|
| 1 | **[Getting started](GETTING_STARTED.md)** | Install the project and get a server running locally or in Docker |
| 2 | **[Configuration](CONFIGURATION.md)** | Know what every environment variable and settings block does |
| 3 | **[Architecture](ARCHITECTURE.md)** | Understand how the code is organised and how a request flows through it |
| 4 | **[Data model](DATA_MODEL.md)** | Look up a model, a field, or a relationship |
| 5 | **[API reference](API.md)** | Call the API — endpoints, payloads, permissions, errors |
| 6 | **[Deployment](DEPLOYMENT.md)** | Run this in Docker Compose or ship it to a server |
| 7 | **[Contributing](CONTRIBUTING.md)** | Make a change and get it merged |

## Project health

| Document | Contents |
|---|---|
| **[Code review](CODE_REVIEW.md)** | Full audit of the current codebase: 4 blockers, 8 security findings, 17 correctness bugs, 17 quality items, each with file, line and fix |
| **[Roadmap](ROADMAP.md)** | The same findings turned into an ordered, phased plan with verification gates |

> **Read these two before deploying.** The project is pre-alpha and there are known defects that
> stop it from starting; the roadmap sequences the fixes so schema changes land before the first
> migration is committed.

## Reading paths

**"I just cloned this and want it running."**
[Getting started](GETTING_STARTED.md) → [Configuration](CONFIGURATION.md) → [API reference](API.md)

**"I'm integrating a frontend against it."**
[API reference](API.md) → [Data model](DATA_MODEL.md) → the live Swagger UI at `/en/`

**"I'm about to work on the code."**
[Architecture](ARCHITECTURE.md) → [Data model](DATA_MODEL.md) → [Code review](CODE_REVIEW.md) →
[Roadmap](ROADMAP.md) → [Contributing](CONTRIBUTING.md)

**"I'm deploying it."**
[Deployment](DEPLOYMENT.md) → [Configuration](CONFIGURATION.md) → [Code review](CODE_REVIEW.md)
(security section)

## Conventions used in these docs

- Paths are relative to the repository root: `apps/models/cars.py`.
- References of the form `apps/views.py:42` mean file and line number.
- API paths are written without the language prefix (`/api/v1/cars`); in practice every URL is
  served under `/en/` or `/uz/` — see [Architecture § Internationalisation](ARCHITECTURE.md#internationalisation).
- ⚠️ marks behaviour that is known to be broken or misleading today, with a pointer into
  [CODE_REVIEW.md](CODE_REVIEW.md). Documentation describes what the code *does*, not what it was
  meant to do.

## Keeping documentation current

When a change alters behaviour, update the matching document in the same pull request:

| You changed… | Update… |
|---|---|
| A model or a field | [DATA_MODEL.md](DATA_MODEL.md) |
| A URL, serializer or permission class | [API.md](API.md) |
| `root/settings.py` or an env variable | [CONFIGURATION.md](CONFIGURATION.md) |
| `Dockerfile`, `docker-compose.yaml`, `entrypoint.sh` | [DEPLOYMENT.md](DEPLOYMENT.md) |
| Project structure or a cross-cutting mechanism | [ARCHITECTURE.md](ARCHITECTURE.md) |
| Fixed something listed in the review | Tick it off in [ROADMAP.md](ROADMAP.md) |
