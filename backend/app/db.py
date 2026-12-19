"""Accès à PostgreSQL (bibliothèque asyncpg).

"Asynchrone" : pendant qu'une requête SQL attend la réponse de la base, le
programme peut traiter autre chose (par exemple recevoir un message MQTT) au
lieu de rester bloqué. C'est le principe d'asyncio.

Toutes les requêtes utilisent des paramètres ($1, $2...) et jamais de texte
collé dans la requête : c'est la protection contre l'injection SQL.
"""
import asyncio
import json
import logging
from dataclasses import dataclass
from typing import Any, Optional

import asyncpg

from . import alerts
from .config import Settings, settings as default_settings
from .models import Event, Telemetry

log = logging.getLogger("db")


class UnknownDevice(Exception):
    """La carte n'existe pas dans la table devices."""


@dataclass
class TelemetryResult:
    inserted: bool      # False = doublon (même device_id, boot_id, seq déjà en base)
    lost: int           # trames manquantes détectées juste avant celle-ci
    new_boot: bool      # la carte a redémarré
    alerts: int = 0     # alertes créées ou aggravées par les règles sur cette trame


@dataclass
class EventResult:
    inserted: bool
    authorized: Optional[bool]


async def _init_connection(conn: asyncpg.Connection) -> None:
    # Les colonnes JSONB sont lues et écrites comme des dict Python.
    await conn.set_type_codec(
        "jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog"
    )


async def create_pool(settings: Settings, attempts: int = 30) -> asyncpg.Pool:
    """Ouvre un pool de connexions. Réessaie : au démarrage de docker compose,
    PostgreSQL peut mettre quelques secondes à être prêt."""
    for attempt in range(1, attempts + 1):
        try:
            return await asyncpg.create_pool(
                host=settings.postgres_host,
                port=settings.postgres_port,
                user=settings.postgres_user,
                password=settings.postgres_password,
                database=settings.postgres_db,
                min_size=1,
                max_size=5,
                init=_init_connection,
            )
        except (OSError, asyncpg.PostgresError) as exc:
            log.warning("PostgreSQL pas prêt (essai %d/%d) : %s", attempt, attempts, exc)
            await asyncio.sleep(2)
    raise RuntimeError("Impossible de se connecter à PostgreSQL")


async def migrate(pool: asyncpg.Pool) -> None:
    """Petites évolutions du schéma, rejouables sans danger (IF NOT EXISTS).

    schema.sql n'est exécuté qu'à la toute première création de la base : une
    base déjà créée n'est pas modifiée. Cet index est donc aussi créé ici.
    Il empêche d'enregistrer deux fois le même événement quand le broker
    redélivre un message (QoS 1). Les événements créés par le serveur n'ont pas
    de seq (NULL) et ne sont pas concernés : PostgreSQL considère deux NULL
    comme différents dans un index unique.
    """
    await pool.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_events_device_boot_seq
        ON system_events (device_id, boot_id, seq)
        """
    )
    # Moteur de règles : une alerte est liée à un "problème" (condition_key) et peut être
    # résolue quand le problème disparaît (resolved_at). Nouveau type d'alerte : threshold.
    await pool.execute(
        """
        ALTER TABLE anomalies ADD COLUMN IF NOT EXISTS condition_key TEXT;
        ALTER TABLE anomalies ADD COLUMN IF NOT EXISTS resolved_at TIMESTAMPTZ;
        ALTER TABLE anomalies DROP CONSTRAINT IF EXISTS anomalies_anomaly_type_check;
        ALTER TABLE anomalies ADD CONSTRAINT anomalies_anomaly_type_check CHECK (anomaly_type IN
            ('sensor_fault', 'intrusion', 'unknown_badge', 'ml_drift', 'device_offline', 'threshold'));
        CREATE INDEX IF NOT EXISTS idx_anomalies_open
            ON anomalies (device_id, condition_key) WHERE resolved_at IS NULL;
        """
    )


# ---------------------------------------------------------------------------
# Écriture
# ---------------------------------------------------------------------------
async def _touch_device(
    conn: asyncpg.Connection, dev: asyncpg.Record, device_id: str, boot_id: int, seq: int
) -> tuple[int, bool]:
    """Met à jour last_seen / boot_id / last_seq. Renvoie (trames_manquantes, redémarrage)."""
    new_boot = dev["boot_id"] != boot_id
    lost = 0
    if not new_boot and dev["last_seq"] is not None and seq > dev["last_seq"] + 1:
        lost = seq - dev["last_seq"] - 1
    # On ne fait jamais reculer last_seq (trame en retard ou redélivrée).
    await conn.execute(
        """
        UPDATE devices
        SET last_seen_at = now(),
            boot_id = $2,
            last_seq = CASE WHEN $4 OR last_seq IS NULL THEN $3
                            ELSE GREATEST(last_seq, $3) END
        WHERE device_id = $1
        """,
        device_id, boot_id, seq, new_boot,
    )
    return lost, new_boot


async def ingest_telemetry(
    pool: asyncpg.Pool, t: Telemetry, cfg: Optional[Settings] = None
) -> TelemetryResult:
    cfg = cfg or default_settings
    async with pool.acquire() as conn:
        # Une transaction = tout réussit ou rien n'est enregistré.
        async with conn.transaction():
            dev = await conn.fetchrow(
                "SELECT boot_id, last_seq FROM devices WHERE device_id = $1 FOR UPDATE",
                t.device_id,
            )
            if dev is None:
                raise UnknownDevice(t.device_id)

            row = await conn.fetchrow(
                """
                INSERT INTO telemetry_data
                    (device_id, boot_id, seq, device_ts, uptime_s, rssi_dbm,
                     free_heap, sensors, sensor_status)
                VALUES ($1, $2, $3, to_timestamp($4::double precision), $5, $6, $7, $8, $9)
                ON CONFLICT (device_id, boot_id, seq) DO NOTHING
                RETURNING id
                """,
                t.device_id, t.boot_id, t.seq, float(t.ts), t.uptime_s, t.rssi_dbm,
                t.free_heap, t.sensors.model_dump(), t.sensor_status.model_dump(exclude_none=True),
            )
            if row is None:
                return TelemetryResult(inserted=False, lost=0, new_boot=False)

            lost, new_boot = await _touch_device(conn, dev, t.device_id, t.boot_id, t.seq)
            raised = await alerts.evaluate_frame(conn, t, cfg)
            return TelemetryResult(inserted=True, lost=lost, new_boot=new_boot, alerts=raised)


async def ingest_event(pool: asyncpg.Pool, e: Event) -> EventResult:
    async with pool.acquire() as conn:
        async with conn.transaction():
            dev = await conn.fetchrow(
                "SELECT boot_id, last_seq FROM devices WHERE device_id = $1 FOR UPDATE",
                e.device_id,
            )
            if dev is None:
                raise UnknownDevice(e.device_id)

            # La carte envoie seulement l'UID : c'est ici qu'on décide s'il est autorisé.
            authorized = await conn.fetchval(
                "SELECT EXISTS (SELECT 1 FROM authorized_badges WHERE badge_uid = $1 AND active)",
                e.data.badge_uid,
            )
            row = await conn.fetchrow(
                """
                INSERT INTO system_events
                    (device_id, boot_id, seq, device_ts, event_type, badge_uid, authorized, details)
                VALUES ($1, $2, $3, to_timestamp($4::double precision), $5, $6, $7, $8)
                ON CONFLICT (device_id, boot_id, seq) DO NOTHING
                RETURNING id
                """,
                e.device_id, e.boot_id, e.seq, float(e.ts), e.event_type,
                e.data.badge_uid, authorized, e.data.model_dump(),
            )
            if row is None:
                return EventResult(inserted=False, authorized=authorized)

            await _touch_device(conn, dev, e.device_id, e.boot_id, e.seq)
            if authorized:
                # Badge valide présenté juste APRÈS un mouvement : la personne était autorisée,
                # l'alerte d'intrusion levée dans les secondes précédentes est résolue.
                await conn.execute(
                    """
                    UPDATE anomalies
                    SET resolved_at = now(),
                        description = description || ' (badge valide présenté ensuite : ' || $3 || ')'
                    WHERE device_id = $1 AND condition_key = 'intrusion' AND resolved_at IS NULL
                      AND detected_at >= to_timestamp($2::double precision) - make_interval(secs => $4::float8)
                    """,
                    e.device_id, float(e.ts), e.data.badge_uid, float(default_settings.intrusion_window_s),
                )
            if not authorized:
                await conn.execute(
                    """
                    INSERT INTO anomalies
                        (device_id, anomaly_type, severity, root_sensors, description)
                    VALUES ($1, 'unknown_badge', 'warning', $2, $3)
                    """,
                    e.device_id, ["rfid"], f"Badge inconnu présenté : {e.data.badge_uid}",
                )
            return EventResult(inserted=True, authorized=authorized)


async def apply_status(pool: asyncpg.Pool, device_id: str, status: str) -> str:
    """Traite un message online/offline. Renvoie "unknown", "unchanged" ou "changed"."""
    async with pool.acquire() as conn:
        async with conn.transaction():
            current = await conn.fetchval(
                "SELECT status FROM devices WHERE device_id = $1 FOR UPDATE", device_id
            )
            if current is None:
                return "unknown"
            if current == status:
                return "unchanged"
            await conn.execute(
                """
                UPDATE devices
                SET status = $2,
                    last_seen_at = CASE WHEN $2 = 'online' THEN now() ELSE last_seen_at END
                WHERE device_id = $1
                """,
                device_id, status,
            )
            await conn.execute(
                """
                INSERT INTO system_events (device_id, event_type, details)
                VALUES ($1, $2, $3)
                """,
                device_id, f"device_{status}", {"source": "mqtt_status"},
            )
            if status == "offline":
                await conn.execute(
                    """
                    INSERT INTO anomalies
                        (device_id, anomaly_type, severity, description)
                    VALUES ($1, 'device_offline', 'critical',
                            'La carte ne répond plus (testament MQTT reçu)')
                    """,
                    device_id,
                )
            return "changed"


# ---------------------------------------------------------------------------
# Lecture (utilisée par l'API)
# ---------------------------------------------------------------------------
def _rows(records: list[asyncpg.Record]) -> list[dict[str, Any]]:
    return [dict(r) for r in records]


async def list_devices(pool: asyncpg.Pool) -> list[dict[str, Any]]:
    return _rows(await pool.fetch("SELECT * FROM devices ORDER BY device_id"))


async def list_telemetry(
    pool: asyncpg.Pool, device_id: Optional[str], limit: int
) -> list[dict[str, Any]]:
    return _rows(
        await pool.fetch(
            """
            SELECT id, device_id, boot_id, seq, device_ts, recorded_at, uptime_s,
                   rssi_dbm, free_heap, sensors, sensor_status, anomaly_score
            FROM telemetry_data
            WHERE ($1::text IS NULL OR device_id = $1)
            ORDER BY device_ts DESC, id DESC
            LIMIT $2
            """,
            device_id, limit,
        )
    )


def bucket_seconds(hours: float, max_points: int = 400) -> float:
    """Largeur (en secondes) des tranches de temps pour tenir en ~max_points points.

    Une carte envoie une trame toutes les 5 s : 24 h = 17 280 trames, trop pour un
    graphique. On regroupe donc par tranches et on affiche la moyenne de chacune.
    """
    return max(5.0, hours * 3600 / max_points)


async def telemetry_series(
    pool: asyncpg.Pool, device_id: str, hours: float
) -> dict[str, Any]:
    """Séries agrégées pour les graphiques (moyenne par tranche, mouvement = max)."""
    bucket = bucket_seconds(hours)
    rows = await pool.fetch(
        """
        SELECT date_bin(make_interval(secs => $3::float8), device_ts,
                        TIMESTAMPTZ '2001-01-01') AS t,
               avg((sensors->>'temperature_c')::float8) AS temperature_c,
               avg((sensors->>'humidity_pct')::float8)  AS humidity_pct,
               avg((sensors->>'soil_raw')::float8)      AS soil_raw,
               max((sensors->>'motion')::int)           AS motion,
               avg(rssi_dbm)::float8                    AS rssi_dbm,
               avg(anomaly_score)::float8               AS anomaly_score,
               count(*)                                 AS n
        FROM telemetry_data
        WHERE device_id = $1 AND device_ts >= now() - $2::float8 * interval '1 hour'
        GROUP BY 1 ORDER BY 1
        """,
        device_id, hours, bucket,
    )
    return {"bucket_s": bucket, "points": _rows(rows)}


async def list_events(
    pool: asyncpg.Pool, device_id: Optional[str], limit: int
) -> list[dict[str, Any]]:
    return _rows(
        await pool.fetch(
            """
            SELECT * FROM system_events
            WHERE ($1::text IS NULL OR device_id = $1)
            ORDER BY recorded_at DESC, id DESC
            LIMIT $2
            """,
            device_id, limit,
        )
    )


async def list_anomalies(
    pool: asyncpg.Pool, acknowledged: Optional[bool], limit: int
) -> list[dict[str, Any]]:
    return _rows(
        await pool.fetch(
            """
            SELECT * FROM anomalies
            WHERE ($1::boolean IS NULL OR acknowledged = $1)
            ORDER BY detected_at DESC, id DESC
            LIMIT $2
            """,
            acknowledged, limit,
        )
    )


async def acknowledge_anomaly(
    pool: asyncpg.Pool, anomaly_id: int, by: str
) -> Optional[dict[str, Any]]:
    row = await pool.fetchrow(
        """
        UPDATE anomalies
        SET acknowledged = TRUE, acknowledged_at = now(), acknowledged_by = $2,
            -- une intrusion est un événement ponctuel : l'acquitter la clôt
            resolved_at = CASE WHEN condition_key = 'intrusion' THEN now() ELSE resolved_at END
        WHERE id = $1 AND NOT acknowledged
        RETURNING *
        """,
        anomaly_id, by,
    )
    return dict(row) if row else None
