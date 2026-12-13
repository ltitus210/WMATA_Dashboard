"""Read WMATA's static trip metadata and network-wide Metrobus Trip Updates."""
import csv
from io import BytesIO, TextIOWrapper
import time
from zipfile import ZipFile

from google.transit import gtfs_realtime_pb2 as gtfs


def trip_catalog(content):
    with ZipFile(BytesIO(content)) as archive:
        with archive.open("trips.txt") as raw:
            rows = csv.DictReader(TextIOWrapper(raw, encoding="utf-8-sig"))
            return {r["trip_id"]: (r["route_id"], r["direction_id"], r["trip_headsign"])
                    for r in rows}


def stop_predictions(content, catalog):
    feed = gtfs.FeedMessage.FromString(content)
    now = time.time()
    if not feed.IsInitialized() or not now - 300 <= feed.header.timestamp <= now + 300:
        raise ValueError("Missing or stale WMATA Trip Updates timestamp")
    by_stop = {}
    for entity in feed.entity:
        update = entity.trip_update
        trip = update.trip
        if entity.is_deleted or trip.schedule_relationship == gtfs.TripDescriptor.CANCELED:
            continue
        route, direction, destination = catalog.get(trip.trip_id, (
            trip.route_id, str(trip.direction_id) if trip.HasField("direction_id") else "", ""))
        for stop in update.stop_time_update:
            if stop.schedule_relationship in (stop.SKIPPED, stop.NO_DATA):
                continue
            arrival = stop.arrival.time or stop.departure.time
            if stop.stop_id and arrival >= now - 30:
                by_stop.setdefault(stop.stop_id, []).append({
                    "RouteID": route, "DirectionNum": direction, "DirectionText": destination,
                    "TripID": trip.trip_id, "VehicleID": update.vehicle.id,
                    "ArrivalEpoch": arrival, "Minutes": max(0, round((arrival - now) / 60)),
                })
    return by_stop
