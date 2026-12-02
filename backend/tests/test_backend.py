from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from kst.plate_text import fuzzy_key, normalize_plate

from backend.app.db import repo
from backend.app.services.db_writer import DbWriter

T0 = datetime(2026, 11, 28, 10, 0, tzinfo=timezone.utc)


def make_run(s, camera="KHI-TEST-01") -> uuid.UUID:
    rid = uuid.uuid4()
    repo.insert_runs(s, [{"id": rid, "camera_id": camera, "source_type": "demo",
                          "source_ref": "test", "started_at": T0, "device": "cpu",
                          "settings": {}}])
    return rid


def add(s, rid, track, plate, vtype="car", color="white", minutes=0):
    repo.upsert_sightings(s, [repo.to_row({
        "run_id": rid, "track_id": track, "vehicle_type": vtype, "det_conf": 0.8,
        "plate_text": plate, "plate_conf": 0.9 if plate else None, "color": color,
        "color_conf": 0.7, "shape": "sedan", "crop_path": None,
        "seen_at": T0 + timedelta(minutes=minutes)})])


# ---------------------------------------------------------------- plate keys
def test_plate_keys():
    assert normalize_plate("bka-492 ") == "BKA492"
    assert fuzzy_key("BKA 492") == fuzzy_key("8KA492") == "8KA492"
    assert fuzzy_key("SOLD") == "5010"
    assert fuzzy_key(None) == ""


def test_merge_records_rules():
    rid = uuid.uuid4()
    a = repo.to_row({"run_id": rid, "track_id": 1, "vehicle_type": "car", "det_conf": 0.9,
                     "plate_text": "ABC123", "color": "red", "seen_at": T0})
    b = repo.to_row({"run_id": rid, "track_id": 1, "vehicle_type": "van", "det_conf": 0.5,
                     "plate_text": None, "color": "blue",
                     "seen_at": T0 + timedelta(seconds=5)})
    (m,) = repo.merge_records([a, b])
    assert m["det_conf"] == 0.9 and m["plate_text"] == "ABC123"      # max / keep non-null
    assert m["vehicle_type"] == "van" and m["color"] == "blue"        # newer wins
    assert m["first_seen"] == T0 and m["last_seen"] == T0 + timedelta(seconds=5)


# ---------------------------------------------------------------- search
def test_search_fuzzy_partial_and_filters(db):
    rid = make_run(db)
    add(db, rid, 1, "BKA 492")
    add(db, rid, 2, "KHI-1234", vtype="motorcycle", color="black", minutes=1)
    add(db, rid, 3, "LEA 7788", vtype="bus", color="red", minutes=2)
    add(db, rid, 4, None, minutes=3)
    db.commit()

    def plates(**kw):
        total, rows = repo.search(db, repo.SightingFilter(**kw))
        return total, [(r[0].plate_text, round(r[2], 2) if r[2] is not None else None)
                       for r in rows]

    # acceptance check from the plan: 8KA492 finds BKA 492 (B/8 confusion)
    assert plates(plate="8KA492")[1] == [("BKA 492", 1.0)]
    assert plates(plate="492")[1] == [("BKA 492", 1.0)]                # partial
    assert plates(plate="khi")[1] == [("KHI-1234", 1.0)]                # case + partial
    # one wrong character: found at the default strictness, not at 0.9
    one_off = plates(plate="BKA493")[1]
    assert one_off and one_off[0][0] == "BKA 492" and 0.6 <= one_off[0][1] < 0.9
    assert plates(plate="BKA493", strictness=0.9)[0] == 0
    # filters, no plate query: newest first
    assert plates()[0] == 4 and plates()[1][0][0] is None
    assert [p for p, _ in plates(types=["motorcycle", "bus"])[1]] == ["LEA 7788", "KHI-1234"]
    assert [p for p, _ in plates(colors=["red"])[1]] == ["LEA 7788"]
    assert plates(camera_id="nope")[0] == 0
    assert plates(date_from=T0 + timedelta(minutes=2))[0] == 2
    assert [p for p, _ in plates(sort="plate")[1]][:3] == ["BKA 492", "KHI-1234", "LEA 7788"]


def test_upsert_merge_rules_in_db(db):
    rid = make_run(db)
    add(db, rid, 7, "ABC 123")
    repo.upsert_sightings(db, [repo.to_row({
        "run_id": rid, "track_id": 7, "vehicle_type": "car", "det_conf": 0.4,
        "plate_text": None, "color": "silver", "seen_at": T0 + timedelta(minutes=5)})])
    db.commit()
    _, rows = repo.search(db, repo.SightingFilter())
    s = rows[0][0]
    assert len(rows) == 1
    assert s.plate_text == "ABC 123" and s.det_conf > 0.79 and s.color == "silver"
    assert s.first_seen == T0 and s.last_seen == T0 + timedelta(minutes=5)


# ---------------------------------------------------------------- db-writer
def test_db_writer_batches_and_merges(db):
    w = DbWriter()
    w.start()
    rid = uuid.uuid4()
    w.put_run({"id": rid, "camera_id": "KHI-W", "source_type": "rtsp", "source_ref": "x",
               "started_at": T0, "device": "cpu", "settings": {"a": 1}})
    for i in range(300):                         # same track many times in one batch
        w.put_sighting({"run_id": rid.hex, "track_id": i % 3, "vehicle_type": "car",
                        "det_conf": i / 1000, "plate_text": "XYZ 9" if i == 10 else None,
                        "plate_conf": None, "color": "white", "color_conf": None,
                        "shape": None, "crop_path": None, "seen_at": T0})
    w.put_run_end(rid.hex, "Stopped by operator")
    assert w.flush(10)
    w.stop()
    assert w.last_error is None and w.dropped == 0
    total, rows = repo.search(db, repo.SightingFilter(run_id=rid, sort="track_id"))
    assert total == 3
    assert rows[1][0].plate_text == "XYZ 9"                  # track 1 got the plate
    assert abs(rows[2][0].det_conf - 0.299) < 1e-4            # max det_conf of track 2
    from backend.app.db.models import Run
    run = db.get(Run, rid)
    db.refresh(run)
    assert run.end_reason == "Stopped by operator" and run.ended_at is not None


def test_db_writer_full_queue_drops_oldest():
    w = DbWriter(max_pending=5)                  # not started: nothing drains the queue
    for i in range(8):
        w.put_run_end(uuid.uuid4().hex, str(i))
    assert w.pending == 5 and w.dropped == 3


# ---------------------------------------------------------------- API
def test_api_errors_share_one_shape(client, db):
    r = client.get("/api/sightings/999999")
    assert r.status_code == 404 and r.json()["error"] == "not_found"
    r = client.get("/api/runs/deadbeef")
    assert r.status_code == 404 and set(r.json()) == {"error", "detail"}
    r = client.request("DELETE", "/api/sightings", json={"confirm": "nope"})
    assert r.status_code == 422 and r.json()["error"] == "validation_error"
    r = client.post("/api/runs", json={"source": {"type": "teleport"}})
    assert r.status_code == 422 and r.json()["error"] == "validation_error"
    r = client.post("/api/runs", json={"source": {"type": "rtsp", "ref": "not a url"}})
    assert r.status_code == 422


def test_api_sightings_flow(client, db):
    rid = make_run(db)
    add(db, rid, 1, "BKA 492")
    add(db, rid, 2, "KHI 1234", minutes=1)
    db.commit()
    r = client.get("/api/sightings", params={"plate": "8KA492"})
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 1 and body["items"][0]["plate_text"] == "BKA 492"
    assert body["items"][0]["match"] == 1.0 and body["items"][0]["camera_id"] == "KHI-TEST-01"
    sid = body["items"][0]["id"]
    assert client.get(f"/api/sightings/{sid}").json()["id"] == sid
    assert client.get(f"/api/sightings/{sid}/crop.jpg").status_code == 404
    csv = client.get("/api/sightings/export.csv")
    assert csv.status_code == 200 and csv.text.count("\n") == 3
    assert csv.text.startswith("id,run_id,camera_id")
    facets = client.get("/api/sightings/facets").json()
    assert facets["cameras"] == ["KHI-TEST-01"]
    r = client.request("DELETE", "/api/sightings", json={"confirm": "DELETE"})
    assert r.json()["deleted"] == 2
    assert client.get("/api/sightings").json()["total"] == 0


def test_api_health_system_sources_openapi(client):
    h = client.get("/api/health").json()
    assert h["db"] == "up" and h["streamer"] == "not_configured" and not h["models_loaded"]
    s = client.get("/api/system").json()
    assert s["torch_device"] in ("cpu",) or s["torch_device"].startswith("cuda")
    assert any(m["stage"] == "Tracking" for m in s["models"])
    src = client.get("/api/sources").json()
    assert src["streamer"]["configured"] is False and src["demo_available"] is True
    schemas = client.get("/api/openapi.json").json()["components"]["schemas"]
    for name in ("WsStats", "WsZoneRows", "WsFinished", "RunOut", "SightingPage"):
        assert name in schemas


def test_upload_rejects_non_video(client):
    r = client.post("/api/uploads", files={"file": ("notes.txt", b"hello", "text/plain")})
    assert r.status_code == 422 and "Unsupported" in r.json()["detail"]
