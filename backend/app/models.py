"""Modèles de validation des messages MQTT.

Ils traduisent en code la section "Validation côté backend" du contrat JSON
(docs/contrat_json.md). Un message qui ne respecte pas ces règles est rejeté et
journalisé : il n'est jamais écrit en base.

Pydantic est la bibliothèque qui fait ce travail : on décrit la forme attendue
d'un objet, et elle vérifie les types et les bornes de chaque champ.
"""
import time
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .config import settings

SensorState = Literal["ok", "timeout", "out_of_range", "error"]


class Sensors(BaseModel):
    model_config = ConfigDict(extra="ignore")

    # Les bornes sont celles de la fiche technique du DHT11.
    # None (null en JSON) = capteur en défaut, voir sensor_status.
    temperature_c: Optional[float] = Field(default=None, ge=0, le=50)
    humidity_pct: Optional[float] = Field(default=None, ge=20, le=90)
    soil_raw: Optional[int] = Field(default=None, ge=0, le=4095)
    motion: int = Field(ge=0, le=1)


class SensorStatus(BaseModel):
    model_config = ConfigDict(extra="ignore")

    dht11: SensorState
    soil: SensorState
    pir: SensorState
    rfid: Optional[SensorState] = None  # absent tant que le lecteur est désactivé


class Envelope(BaseModel):
    """Champs communs à toutes les trames envoyées par la carte."""

    model_config = ConfigDict(extra="ignore")

    device_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    boot_id: int = Field(ge=0, le=2**32 - 1)
    seq: int = Field(ge=0, le=2**32 - 1)
    ts: int = Field(gt=0)

    @field_validator("ts")
    @classmethod
    def ts_not_in_future(cls, v: int) -> int:
        if v > time.time() + settings.max_future_skew_s:
            raise ValueError("ts dans le futur")
        return v


class Telemetry(Envelope):
    uptime_s: int = Field(ge=0)
    rssi_dbm: int = Field(ge=-100, le=0)
    free_heap: int = Field(ge=0)
    sensors: Sensors
    sensor_status: SensorStatus


class RfidData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    # Format "A4:7B:19:02" : 4 à 10 octets en hexadécimal majuscule
    badge_uid: str = Field(pattern=r"^[0-9A-F]{2}(:[0-9A-F]{2}){3,9}$")


class Event(Envelope):
    event_type: Literal["rfid_scan"]
    data: RfidData


class AcknowledgeRequest(BaseModel):
    acknowledged_by: str = Field(min_length=1, max_length=64)
