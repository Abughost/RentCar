"""Distance arithmetic for the "cars near you" search.

Deliberately plain trigonometry rather than PostGIS. The overlap constraint on Rental
already requires the btree_gist extension; a geospatial extension on top of that is a
deployment burden a few thousand cars do not justify.

The two functions work as a pair: `bounding_box` narrows the candidate rows in SQL, then
`haversine_km` refines the survivors, so that "within 2 km" means a circle and not a square.
"""

from math import asin, cos, radians, sin, sqrt

EARTH_RADIUS_KM = 6371.0088
KM_PER_DEGREE_LAT = 110.574


def haversine_km(lat1, lon1, lat2, lon2):
    """Great-circle distance in kilometres between two decimal-degree points."""
    lat1, lon1, lat2, lon2 = (radians(float(v)) for v in (lat1, lon1, lat2, lon2))
    d_lat = lat2 - lat1
    d_lon = lon2 - lon1
    h = sin(d_lat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(d_lon / 2) ** 2
    return 2 * EARTH_RADIUS_KM * asin(sqrt(h))


def bounding_box(lat, lon, radius_km):
    """The latitude/longitude square enclosing a circle of `radius_km` around a point.

    A degree of longitude narrows towards the poles, so the longitude span is divided by
    cos(latitude). At the pole that cosine reaches zero, so the span opens to the whole
    globe rather than dividing by it.
    """
    lat = float(lat)
    lon = float(lon)
    radius_km = float(radius_km)

    lat_delta = radius_km / KM_PER_DEGREE_LAT
    shrink = abs(cos(radians(lat)))
    lon_delta = 180.0 if shrink < 1e-9 else min(180.0, radius_km / (KM_PER_DEGREE_LAT * shrink))

    return lat - lat_delta, lat + lat_delta, lon - lon_delta, lon + lon_delta


def parse_near(value):
    """Read a `?near=<lat>,<lon>` parameter, or raise ValueError.

    Raising rather than returning None so the view can answer 400 with a field error. An
    unvalidated query parameter answering 500 is exactly the bug the 2026-08-16 audit found
    in search.
    """
    parts = str(value or '').split(',')
    if len(parts) != 2:
        raise ValueError('near must be "<latitude>,<longitude>".')

    try:
        lat, lon = float(parts[0]), float(parts[1])
    except (TypeError, ValueError):
        raise ValueError('near must be two decimal numbers.')

    if not -90.0 <= lat <= 90.0:
        raise ValueError('Latitude must be between -90 and 90.')
    if not -180.0 <= lon <= 180.0:
        raise ValueError('Longitude must be between -180 and 180.')

    return lat, lon
