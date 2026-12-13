import time
from google.transit import gtfs_realtime_pb2 as pb

from app.wmata.bus_gtfs import stop_predictions
from app.predictions.engine import _matches


def test_trip_updates_match_saved_destination_and_skip_cancelled_stops():
    now = int(time.time())
    feed = pb.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    feed.header.timestamp = now
    entity = feed.entity.add(id="bus")
    update = entity.trip_update
    update.trip.trip_id = "123-service"
    update.vehicle.id = "456"
    for code in ("1002006", "skipped"):
        stop = update.stop_time_update.add(stop_id=code)
        stop.arrival.time = now + 300
    stop.schedule_relationship = stop.SKIPPED
    rows = stop_predictions(feed.SerializeToString(), {"123-service": ("D4X", "0", "Silver Spring")})
    assert set(rows) == {"1002006"}
    prediction, = rows["1002006"]
    assert prediction["Minutes"] == 5
    assert _matches({"route": "D4X", "direction": "0", "destination": "North to Silver Spring"}, prediction)
