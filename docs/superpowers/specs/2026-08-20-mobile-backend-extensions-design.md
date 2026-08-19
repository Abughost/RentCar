# Backend extensions for the KM0 mobile app

**Date:** 2026-08-20
**Status:** approved, awaiting implementation plan
**Phase:** 1 of 3

## Why

`P2P rentCar mobile app` (Claude Design project `cd8fbd9c-e678-4de9-a654-a4e7731ae37a`,
file `KM0 Mobile.dc.html`) specifies fifteen screens. Eleven of them read data this API
already serves. Four do not:

| Screen | What it needs that does not exist |
|---|---|
| Messages | any messaging model at all |
| Map / "Pick up near" | coordinates on a car, and named handover points |
| Checkout | damage cover and extras as priced concepts |
| Every car card | `plate` and `seats` on `Car` |

The mobile app will be a React Native / Expo project built against this API (phases 2 and
3, their own specs). This phase closes the four gaps so that phase 3 never has to invent a
number to fill a screen.

That constraint is not new. The audit of 2026-08-16 removed GPS, speed, fuel level and
bank-settlement state from the web UI precisely because no real source backed them. The
live-trip screen's hold-to-unlock and distance-used gauge fall in the same category and are
**out of scope** here and in phase 3: there is no telematics hardware, so both would be
theatre. The trip screen renders dates, car, owner, pickup location and status.

## Non-goals

- Real-time transport. No Channels, no websockets, no Redis pub/sub. Clients poll.
- PostGIS. The overlap constraint already needs `btree_gist`; a geospatial extension is a
  deployment burden that a few thousand cars do not justify.
- Door unlock, odometer, or any telematics.
- Changes to `RentCar_UI`. The existing API surface stays backward compatible and the web
  client keeps working untouched.

## 1 · Messaging

### Thread scope

The design's message screen is a single conversation, not an inbox list: its header carries
the car, the owner's name, a verified badge and the plate. The car-detail screen has a
`Message` button, so a renter must be able to open a conversation **before** any booking
exists. Threading by `Rental` would make that impossible, so a thread is keyed by car and
renter.

```
Thread
  car        FK -> apps.Car, CASCADE, related_name='threads'
  renter     FK -> apps.User, CASCADE, related_name='threads'
  created_at (CreatedBaseModel)
  Meta: unique_together (car, renter); ordering ('-created_at',)

Message
  thread     FK -> apps.Thread, CASCADE, related_name='messages'
  sender     FK -> apps.User, CASCADE, related_name='sent_messages'
  text       TextField
  read_at    DateTimeField(null=True, blank=True)
  created_at (CreatedBaseModel)
  Meta: ordering ('created_at',)
```

The host side of a thread is `thread.car.author`. It is not stored, so a car changing hands
does not orphan the conversation.

### Endpoints

| Method | Path | Behaviour |
|---|---|---|
| `GET` | `/threads` | Threads where the requester is the renter **or** owns the car. Ordered by latest message. Each row carries car, counterparty, last message, unread count. |
| `POST` | `/threads` | Body `{car}`. Get-or-create for `(car, request.user)`. 201 on create, 200 on fetch. Refuses a car the requester owns — messaging yourself is not a feature. |
| `GET` | `/threads/<uuid>/messages` | Paginated, oldest first. Marks the requester's unread incoming messages read. |
| `POST` | `/threads/<uuid>/messages` | Body `{text}`. `sender` is bound from `request.user`, never from the payload. |

### Permission

A `IsThreadParticipant` permission: `request.user == thread.renter or request.user ==
thread.car.author`. Anything else is 404, not 403 — a 403 confirms the thread exists.

This is the same class of hole the 2026-08-16 audit found and fixed (IDOR on rentals), so
it gets explicit tests: a third party reading a thread, a third party posting to a thread,
and a renter trying to set `sender` to somebody else.

### Response statistics

The design carries two distinct numbers, and an earlier draft of this spec conflated them:

- `hostSince:'Hosting since {y} · replies {r}'` with `withinHour:'within an hour'` — a
  **latency**.
- `trustRate:'response rate'` — a **percentage**.

Both are computed, never stored:

| Field | Definition |
|---|---|
| `response_time` | Median delay between a message received by the owner and their next outgoing message in that thread, bucketed to `within_an_hour`, `within_a_day`, `over_a_day`. |
| `response_rate` | Share of threads the owner has ever replied to, as an integer percent. |

Both are null until the owner has replied at least three times, and the app omits the line
when null rather than printing a zero.

## 2 · Geo and stations

### Models

```
Station
  name       CharField(max_length=120)      # 'Chilonzor · Bunyodkor'
  city       CharField(max_length=80)
  latitude   DecimalField(max_digits=9,  decimal_places=6)
  longitude  DecimalField(max_digits=9,  decimal_places=6)
  is_active  BooleanField(default=True)

Car
  latitude   DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
  longitude  DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
```

`Station` models the named handover points the "Pick up near" picker lists. `Car`
coordinates are the car's home point and are **entered by the host** during listing — the
design's "List a car" flow gains a location step. No geocoding service, no API key.

Both car columns are nullable because every existing row predates them. A car without
coordinates is simply absent from proximity results; it still appears in unfiltered
listings.

### Distance

`GET /cars?near=<lat>,<lng>&radius_km=<n>` filters by a latitude/longitude bounding box in
SQL, then refines with a haversine calculation and sorts by distance in Python. The bounding
box is what keeps the row count sane; the haversine is what makes "within 2 km" true rather
than "within a 2 km square".

`GET /stations` lists active stations, optionally `?city=`.

Malformed `near` (not two floats, out of range) is a 400 with a field error, not a 500. The
audit found a 500 in search from exactly this kind of unvalidated parameter.

### Serializer

Car list and detail gain `latitude`, `longitude`, and — only when `near` was supplied —
`distance_km`, rounded to one decimal.

## 3 · Damage cover and extras

`apps/pricing.py` states in its own docstring that cover and extras are front-end concepts
with no model behind them, deliberately excluded until modelled. This section models them.

### Cover

Three fixed options, so an enum rather than a table:

```
Rental.Cover(TextChoices):
  STANDARD = 'standard'   # included, renter carries the excess up to Car.deposit
  ZERO     = 'zero'       # ZERO_COVER_PER_DAY = 14, nothing to claim from the owner
  OWN      = 'own'        # renter's own policy; deposit is held on the card
```

Rates live in `pricing.py` beside the existing tier table. `standard` and `own` add zero.

### Extras

A catalogue, because these change without a deploy and a host may eventually offer their
own:

```
Extra
  code           SlugField(unique=True)
  name           CharField(max_length=120)
  price_per_day  PositiveIntegerField
  is_active      BooleanField(default=True)

RentalExtra                         # through table
  rental  FK -> apps.Rental, CASCADE, related_name='extras'
  extra   FK -> apps.Extra,  PROTECT
  price_per_day  PositiveIntegerField   # snapshotted at booking time
  Meta: unique_together (rental, extra)
```

`price_per_day` is copied onto the through row so that repricing the catalogue never
rewrites the history of a completed booking. `Extra` is `PROTECT`ed for the same reason.

Seed migration, matching `EXTRA_RATE` in the design:

| code | name | price_per_day |
|---|---|---|
| `second_driver` | Second driver | 6 |
| `unlimited_km` | Unlimited kilometres | 9 |
| `child_seat` | Child seat | 5 |
| `delivery` | Delivery to your address | 11 |

### Rental totals

```
Rental
  cover          CharField(choices=Cover.choices, default=Cover.STANDARD)
  cover_total    PositiveIntegerField(default=0)
  extras_total   PositiveIntegerField(default=0)
  tax            PositiveIntegerField(default=0)
  total_price    PositiveIntegerField(default=0)   # existing; now the full amount
```

`pricing.py` gains `LOCAL_TAX_RATE = Decimal('0.09')` and returns the extended quote:

```
base      = daily_rate * billable_days
cover     = cover_rate_per_day * billable_days
extras    = sum(price_per_day for each selected extra) * billable_days
subtotal  = base + cover + extras
tax       = int((Decimal(subtotal) * LOCAL_TAX_RATE).quantize(0, ROUND_HALF_UP))
total     = subtotal + tax
```

Rounding is `ROUND_HALF_UP` on a `Decimal`, not Python's banker's rounding, so that a
half-cent always resolves the same way the app's arithmetic resolves it. All stored money
stays whole units, as `daily_rate` and `total_price` already are.

The client computes the same arithmetic to show a total before committing, and the server's
figures remain the ones of record. A booking request naming its own price is still rejected
— that rule now covers cover and extras too.

**Backward compatibility:** `cover` defaults to `standard` and extras default to empty, so a
`POST /user/rentals` body written for the current web client produces `cover_total = 0`,
`extras_total = 0` and the same `total_price` it produces today **plus tax**. Tax is new
money on an existing endpoint, so `RentCar_UI/src/lib/pricing.js` must gain the same 9% line
in phase 2 or the web checkout will understate the total. Recorded here as a known follow-up.

### Quote endpoint

`POST /rentals/quote` — body identical to a booking, returns the full breakdown without
writing a row. The checkout screen needs a server-priced total before the customer commits,
and duplicating the arithmetic in the app is how the two drift apart.

## 4 · Car field gaps

```
Car
  plate  CharField(max_length=20)                 # '12 B 640'
  seats  PositiveSmallIntegerField(default=5)
```

Both are non-null going forward. The migration backfills existing rows with `seats = 5` and
the literal plate `'UNSET'`, then a follow-up data check reports any car still holding it —
a real plate cannot be invented, and a visibly wrong value is safer than a plausible one.
The listing form makes both required, so no new row can carry the placeholder.

### Plate visibility

The design's confirmation copy reads: *"The plate appears an hour before handover."* That is
a privacy rule, so the serializer enforces it. `plate` is returned only when the requester

- owns the car, or
- holds a non-cancelled rental on it whose `pick_up_data_time` is within the next hour or
  already past.

Otherwise the field is omitted entirely — not blanked, not masked, absent. Tests cover an
anonymous reader, a renter two days early, and a renter thirty minutes out.

### Owner trust stats

Read off existing data, exposed on car detail as an `owner` object:

| Field | Source |
|---|---|
| `hosting_since` | `car.author.date_joined.year` |
| `trips_hosted` | count of `completed` rentals across the author's cars |
| `rating` | `Avg('reviews__stars')` across the author's cars, rounded as `_round_rating` already does |
| `response_rate` | §1, null until three replies |

## Testing

TDD throughout, RED then GREEN, extending the existing suite rather than replacing it. The
78 tests that exist must stay green — any that go red mean a compatibility break, not a test
to update.

New coverage, by section:

1. **Messaging** — get-or-create idempotence; owner cannot open a thread on their own car;
   third party is 404 on read and on write; `sender` cannot be spoofed; unread count and the
   read-marking side effect; response rate null under three replies.
2. **Geo** — bounding box excludes a car just outside the radius that a naive square would
   include; null coordinates are absent from proximity results but present in plain listings;
   malformed `near` is 400; `distance_km` appears only when `near` was given.
3. **Pricing** — each cover option; extras scale with days; snapshot price survives a
   catalogue change; tax rounding at a boundary; a body with no cover or extras matches
   today's behaviour plus tax; the quote endpoint writes nothing.
4. **Car fields** — plate hidden at four hours out, shown at thirty minutes, always shown to
   the owner; migration backfill leaves no null.

## Order of work

1. Car fields (`plate`, `seats`, coordinates) — smallest, and §2 depends on the columns.
2. Stations and proximity search.
3. Cover, extras, quote endpoint.
4. Messaging, then the response-rate statistic that depends on it.

Sections 1 through 3 are independent of each other; section 4's response rate is the only
cross-dependency.
