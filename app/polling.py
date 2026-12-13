from __future__ import annotations

from datetime import datetime, timedelta
import logging
import threading
from zoneinfo import ZoneInfo

from .vehicles.state_tracker import VehicleStateTracker
from .wmata.client import WMATAClient, WMATAError

LOG = logging.getLogger(__name__)
EASTERN = ZoneInfo("America/New_York")


def schedule_service_dates(now_local: datetime) -> set[str]:
    """Current and previous dates cover service that crosses local midnight."""
    return {(now_local + timedelta(days=offset)).date().isoformat() for offset in (-1, 0)}


class PollingManager:
    def __init__(self, app, db, client: WMATAClient, settings):
        self.app, self.db, self.client, self.settings = app, db, client, settings
        self.tracker = VehicleStateTracker(db)
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._run, name="wmata-poller", daemon=True)
        self.running = False

    def start(self) -> None:
        self.thread.start()

    def stop(self, timeout: float = 5) -> None:
        """Ask the polling loop to exit and wait briefly for a clean stop."""
        self.stop_event.set()
        if self.thread.is_alive() and threading.current_thread() is not self.thread:
            self.thread.join(timeout=timeout)
        LOG.info("Central WMATA poller stopped")

    def _run(self) -> None:
        self.running = True
        LOG.info("Central WMATA poller started")
        while not self.stop_event.is_set():
            try:
                self.poll_once()
                self.db.set_meta("polling_status", "healthy")
                self.db.delete_meta("polling_error")
            except Exception as exc:  # polling must survive malformed upstream data
                LOG.exception("Polling cycle failed")
                self.db.set_meta("polling_status", "degraded")
                self.db.set_meta("polling_error", str(exc))
            self.stop_event.wait(self.settings.poll_interval)
        self.running = False

    def poll_once(self, force: bool = False) -> None:
        entries = self.db.rows("SELECT * FROM entries WHERE enabled=1 ORDER BY profile_id,position")
        bus_entries, rail_entries = [e for e in entries if e["mode"] == "bus"], [e for e in entries if e["mode"] == "rail"]
        try:
            # The station catalog has a one-day TTL, so this is normally a cache read.
            self.client.stations(force)
        except WMATAError:
            pass
        stops_by_id = {}
        if bus_entries:
            try:
                stops_by_id = {str(x["StopID"]): x for x in self.client.stops(force)["payload"]}
                if any(self.db.one("SELECT show_occupancy FROM profiles WHERE id=?", (e["profile_id"],))["show_occupancy"] for e in bus_entries):
                    self.client.bus_occupancy(force)
            except WMATAError:
                pass
        now_local = datetime.now(EASTERN)
        service_dates = schedule_service_dates(now_local)
        predictions_by_stop: dict[str, list[dict]] = {}
        stop_ids = {e["location_id"] for e in bus_entries}
        try:
            self.client.refresh_predictions(stop_ids, force)
        except WMATAError:
            pass
        for stop_id in sorted(stop_ids):
            try:
                prediction_cache = self.db.get_cache("predictions", stop_id)
                if not prediction_cache or prediction_cache["last_error"]:
                    raise WMATAError("No current predictions")
                payload = prediction_cache["payload"]
                predictions_by_stop[stop_id] = payload.get("Predictions", []) if isinstance(payload, dict) else []
            except WMATAError:
                pass
            for service_date in sorted(service_dates):
                try:
                    self.client.stop_schedule(stop_id, service_date, force)
                except WMATAError:
                    # Schedule data supplements live predictions; one missing date
                    # must not abort updates for every other configured stop.
                    continue

        positions_by_route: dict[str, list[dict]] = {}
        for route in sorted({e["route"] for e in bus_entries if e["route"]}):
            try:
                positions_by_route[route] = self.client.positions(route, force)["payload"]
            except WMATAError:
                positions_by_route[route] = []

        for stop_id in sorted({e["location_id"] for e in bus_entries}):
            if stop_id not in predictions_by_stop:
                continue
            predictions = predictions_by_stop.get(stop_id, [])
            for route in sorted({e["route"] for e in bus_entries
                                 if e["location_id"] == stop_id and e["route"]}):
                positions = positions_by_route.get(route, [])
                stop = stops_by_id.get(stop_id)
                if not stop:
                    continue
                prediction_keys = {str(p["VehicleID"]): p for p in predictions
                                   if p.get("VehicleID") and p["RouteID"] == route}
                for position in positions:
                    pred = prediction_keys.get(str(position.get("VehicleID", "")))
                    if pred and str(pred["DirectionNum"]) != str(position.get("DirectionNum", "")):
                        pred = None
                    if str(position.get("RouteID", "")) == route:
                        self.tracker.observe(stop, position, pred.get("Minutes") if pred else None, pred is not None)
        for code in sorted({e["location_id"] for e in rail_entries}):
            try:
                self.client.discover_station(code, force)
            except WMATAError:
                continue
        self.tracker.expire()
        self.db.set_meta("last_poll_completed", datetime.now().astimezone().isoformat())

    def force_refresh(self) -> None:
        self.poll_once(force=True)
