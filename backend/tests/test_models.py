"""Tests de la validation des trames (lancer : pytest backend/tests depuis la racine,
ou "pytest" dans le dossier backend).

Chaque test correspond à une règle du contrat JSON : on vérifie qu'une trame
correcte est acceptée et qu'une trame hors limites est refusée.
"""
import time

import pytest
from pydantic import ValidationError

from app.models import Event, Telemetry


def good_telemetry() -> dict:
    return {
        "device_id": "esp32-node-01", "boot_id": 2871364105, "seq": 1234,
        "ts": int(time.time()), "uptime_s": 14520, "rssi_dbm": -62, "free_heap": 214000,
        "sensors": {"temperature_c": 24.0, "humidity_pct": 48.0, "soil_raw": 2310, "motion": 0},
        "sensor_status": {"dht11": "ok", "soil": "ok", "pir": "ok"},
    }


def test_valid_telemetry_is_accepted():
    t = Telemetry.model_validate(good_telemetry())
    assert t.sensors.temperature_c == 24.0
    assert t.sensor_status.rfid is None  # lecteur désactivé : clé absente


def test_null_value_allowed_when_sensor_faulty():
    d = good_telemetry()
    d["sensors"]["temperature_c"] = None
    d["sensors"]["humidity_pct"] = None
    d["sensor_status"]["dht11"] = "timeout"
    assert Telemetry.model_validate(d).sensors.temperature_c is None


@pytest.mark.parametrize("path, value", [
    (("sensors", "temperature_c"), 80),       # hors plage DHT11
    (("sensors", "humidity_pct"), 5),
    (("sensors", "soil_raw"), 5000),          # l'ADC est sur 12 bits
    (("sensors", "motion"), 2),
    (("rssi_dbm"), 10),
    (("free_heap"), -1),
    (("sensor_status", "dht11"), "panne"),    # état inconnu
    (("device_id"), "esp 32/01"),             # caractères interdits
    (("ts"), int(time.time()) + 3600),        # horodatage dans le futur
    (("seq"), -1),
])
def test_out_of_contract_values_are_rejected(path, value):
    d = good_telemetry()
    target = d
    keys = path if isinstance(path, tuple) else (path,)
    for k in keys[:-1]:
        target = target[k]
    target[keys[-1]] = value
    with pytest.raises(ValidationError):
        Telemetry.model_validate(d)


def test_missing_field_is_rejected():
    d = good_telemetry()
    del d["sensors"]
    with pytest.raises(ValidationError):
        Telemetry.model_validate(d)


def good_event() -> dict:
    return {"device_id": "esp32-node-01", "boot_id": 1, "seq": 5, "ts": int(time.time()),
            "event_type": "rfid_scan", "data": {"badge_uid": "A4:7B:19:02"}}


def test_valid_rfid_event_is_accepted():
    assert Event.model_validate(good_event()).data.badge_uid == "A4:7B:19:02"


@pytest.mark.parametrize("uid", ["a4:7b:19:02", "A47B1902", "A4:7B", "ZZ:7B:19:02"])
def test_bad_badge_uid_is_rejected(uid):
    d = good_event()
    d["data"]["badge_uid"] = uid
    with pytest.raises(ValidationError):
        Event.model_validate(d)


def test_unknown_event_type_is_rejected():
    d = good_event()
    d["event_type"] = "door_open"
    with pytest.raises(ValidationError):
        Event.model_validate(d)
