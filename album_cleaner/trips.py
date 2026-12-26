"""Group photos taken away from home into trips."""
import collections
import datetime as dt
import math

MAX_GAP = 3  # days without a located photo inside one trip


def distance_km(lat1, lon1, lat2, lon2):
    r = math.pi / 180
    h = (math.sin((lat2 - lat1) * r / 2) ** 2
         + math.cos(lat1 * r) * math.cos(lat2 * r) * math.sin((lon2 - lon1) * r / 2) ** 2)
    return 12742 * math.asin(math.sqrt(min(1, h)))


def find(assets, home, radius_km, min_items):
    """Map asset id -> trip name, such as '2025-03-14 Osaka'."""
    if not home:
        return {}
    days = collections.defaultdict(list)
    for d in assets:
        if d["camera"]:
            located = d["lat"] is not None
            days[d["day"]].append((d, located and distance_km(*home, d["lat"], d["lon"]) > radius_km, located))
    trips = []
    for day in sorted(days):
        located = [away for _, away, has_gps in days[day] if has_gps]
        if not located:
            continue  # says nothing about where you were
        if not any(located):
            trips.append(None)  # a day at home ends the trip
            continue
        date = dt.date.fromisoformat(day)
        if trips and trips[-1] and (date - trips[-1][1]).days <= MAX_GAP:
            trips[-1][1] = date
        else:
            trips.append([date, date])
    names = {}
    for trip in filter(None, trips):
        start, end = trip
        members, places = [], collections.Counter()
        for n in range((end - start).days + 1):
            for d, away, has_gps in days.get((start + dt.timedelta(n)).isoformat(), []):
                if away or not has_gps:
                    members.append(d["uuid"])
                if away and d["place"]:
                    places[d["place"]] += 1
        if len(members) >= min_items:
            place = places.most_common(1)[0][0] if places else "Trip"
            names.update(dict.fromkeys(members, f"{start} {place}".replace("/", "-")))
    return names
