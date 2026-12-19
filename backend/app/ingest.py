"""Ingestion MQTT : le backend s'abonne aux topics des cartes, valide chaque
message puis l'écrit en base.

Chaque message passe par ces étapes :
    topic correct ? -> JSON lisible ? -> champs conformes au contrat ? ->
    device_id du message = device_id du topic ? -> écriture en base.
Au moindre doute, le message est rejeté (journal + compteur), jamais stocké.
"""
import asyncio
import json
import logging
from collections import Counter

import aiomqtt
import asyncpg
from pydantic import ValidationError

from . import db
from .config import Settings
from .models import Event, Telemetry

log = logging.getLogger("ingest")

TOPICS = ("iot/+/telemetry", "iot/+/event", "iot/+/status")


class Ingestor:
    def __init__(self, pool: asyncpg.Pool, settings: Settings) -> None:
        self.pool = pool
        self.settings = settings
        self.connected = False
        self.counters: Counter[str] = Counter()

    async def run(self) -> None:
        """Boucle sans fin : se connecte, lit les messages, se reconnecte en cas de coupure."""
        while True:
            try:
                async with aiomqtt.Client(
                    hostname=self.settings.mqtt_host,
                    port=self.settings.mqtt_port,
                    username=self.settings.mqtt_user,
                    password=self.settings.mqtt_password,
                    identifier=self.settings.mqtt_client_id,
                    clean_session=False,  # session persistante : rien n'est perdu si on redémarre
                    keepalive=30,
                ) as client:
                    for topic in TOPICS:
                        await client.subscribe(topic, qos=1)
                    self.connected = True
                    log.info("Connecté au broker %s, abonné à %s", self.settings.mqtt_host, TOPICS)
                    async for message in client.messages:
                        await self.handle(message)
            except aiomqtt.MqttError as exc:
                log.warning("Liaison MQTT perdue (%s), nouvelle tentative dans 5 s", exc)
            finally:
                self.connected = False
            await asyncio.sleep(5)

    async def handle(self, message: aiomqtt.Message) -> None:
        # Un message défectueux ne doit jamais faire tomber la boucle d'ingestion.
        try:
            await self._handle(message)
        except asyncio.CancelledError:
            raise
        except Exception:
            self.counters["errors"] += 1
            log.exception("Erreur inattendue sur %s", message.topic.value)

    async def _handle(self, message: aiomqtt.Message) -> None:
        topic = message.topic.value
        parts = topic.split("/")
        if len(parts) != 3 or parts[0] != "iot":
            return self._reject(topic, "topic inattendu")
        device_id, kind = parts[1], parts[2]
        payload = bytes(message.payload)

        if kind == "status":
            return await self._handle_status(device_id, payload)

        try:
            data = json.loads(payload)
        except (UnicodeDecodeError, json.JSONDecodeError):
            return self._reject(topic, "JSON illisible")

        try:
            if kind == "telemetry":
                frame = Telemetry.model_validate(data)
            else:
                frame = Event.model_validate(data)
        except ValidationError as exc:
            first = exc.errors()[0]
            where = ".".join(str(p) for p in first["loc"])
            return self._reject(topic, f"non conforme au contrat ({where} : {first['msg']})")

        # Cohérence topic / contenu : une carte ne doit pas parler au nom d'une autre.
        if frame.device_id != device_id:
            return self._reject(topic, f"device_id du message ({frame.device_id}) différent du topic")

        try:
            if kind == "telemetry":
                res = await db.ingest_telemetry(self.pool, frame)
                self._count_telemetry(frame, res)
            else:
                res = await db.ingest_event(self.pool, frame)
                self._count_event(frame, res)
        except db.UnknownDevice:
            self._reject(topic, "device_id absent de la table devices")

    async def _handle_status(self, device_id: str, payload: bytes) -> None:
        status = payload.decode("utf-8", errors="replace").strip()
        if status not in ("online", "offline"):
            return self._reject(f"iot/{device_id}/status", f"statut inconnu : {status!r}")
        result = await db.apply_status(self.pool, device_id, status)
        if result == "unknown":
            return self._reject(f"iot/{device_id}/status", "device_id absent de la table devices")
        if result == "changed":
            self.counters[f"status_{status}"] += 1
            log.info("Carte %s : %s", device_id, status)

    # -- compteurs et journal -------------------------------------------------
    def _reject(self, topic: str, reason: str) -> None:
        self.counters["rejected"] += 1
        log.warning("Message rejeté sur %s : %s", topic, reason)

    def _count_telemetry(self, t: Telemetry, res: db.TelemetryResult) -> None:
        if not res.inserted:
            self.counters["duplicates"] += 1
            return
        self.counters["telemetry"] += 1
        if res.alerts:
            self.counters["alerts"] += res.alerts
            log.warning("Carte %s : %d alerte(s) créée(s) ou aggravée(s) (seq=%d)", t.device_id, res.alerts, t.seq)
        if res.new_boot:
            log.info("Carte %s : nouveau démarrage (boot_id %d)", t.device_id, t.boot_id)
        if res.lost:
            self.counters["lost_frames"] += res.lost
            log.warning("Carte %s : %d trame(s) manquante(s) avant seq=%d", t.device_id, res.lost, t.seq)

    def _count_event(self, e: Event, res: db.EventResult) -> None:
        if not res.inserted:
            self.counters["duplicates"] += 1
            return
        self.counters["events"] += 1
        log.info("Événement %s : badge %s (%s)", e.event_type, e.data.badge_uid,
                 "autorisé" if res.authorized else "INCONNU")
