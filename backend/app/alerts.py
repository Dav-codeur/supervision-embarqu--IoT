"""Branche les règles (rules.py) sur la base : crée, aggrave et résout les alertes.

Principe : une alerte par PROBLÈME, pas une par trame. Chaque problème a une clé
(condition_key, ex. "threshold:temperature_c") :
  - apparition        -> une alerte est créée ;
  - aggravation       -> avertissement devenu critique : la même alerte passe en critique
                         et redevient "à traiter" même si elle avait été acquittée ;
  - problème persistant -> rien de plus (pas de doublon, même après acquittement) ;
  - disparition       -> l'alerte est "résolue" (resolved_at renseigné) ; si le problème
                         revient plus tard, une nouvelle alerte est créée.
Les alertes d'intrusion sont des événements ponctuels : elles ne se résolvent pas toutes
seules (voir db.acknowledge_anomaly et db.ingest_event).

Tout se passe dans la transaction d'ingestion de la trame : trame, état de la carte et
alertes sont enregistrés ensemble ou pas du tout.
"""
import json
from typing import Any

import asyncpg

from .config import Settings
from .models import Telemetry
from .rules import (SEVERITY_RANK, Evaluation, Finding, check_faults, check_intrusion,
                    check_thresholds)


async def evaluate_frame(conn: asyncpg.Connection, t: Telemetry, cfg: Settings) -> int:
    """Applique toutes les règles à la trame t (déjà insérée). Renvoie le nombre d'alertes créées ou aggravées."""
    sensors = t.sensors.model_dump()
    status_now = t.sensor_status.model_dump(exclude_none=True)

    ev = check_thresholds(sensors, cfg)

    # Historique des états des capteurs (la trame courante est incluse, elle vient d'être insérée)
    rows = await conn.fetch(
        """
        SELECT sensor_status FROM telemetry_data
        WHERE device_id = $1
        ORDER BY device_ts DESC, id DESC
        LIMIT $2
        """,
        t.device_id, cfg.fault_crit_frames,
    )
    history = [r["sensor_status"] for r in rows] or [status_now]
    faults = check_faults(history, cfg)
    ev.findings += faults.findings
    ev.evaluated |= faults.evaluated

    # Intrusion : badge valide lu récemment ?
    rfid_declared = "rfid" in status_now
    valid_badge = False
    if sensors.get("motion") and rfid_declared:
        valid_badge = await conn.fetchval(
            """
            SELECT EXISTS (
                SELECT 1 FROM system_events
                WHERE device_id = $1 AND event_type = 'rfid_scan' AND authorized
                  AND device_ts BETWEEN to_timestamp($2::double precision) - make_interval(secs => $3::float8)
                                    AND to_timestamp($2::double precision) + interval '2 seconds'
            )
            """,
            t.device_id, float(t.ts), float(cfg.intrusion_window_s),
        )
    intrusion = check_intrusion(sensors.get("motion"), rfid_declared, bool(valid_badge), cfg)
    if intrusion:
        ev.findings.append(intrusion)

    return await _reconcile(conn, t.device_id, float(t.ts), ev)


async def _reconcile(conn: asyncpg.Connection, device_id: str, frame_ts: float, ev: Evaluation) -> int:
    open_rows = await conn.fetch(
        """
        SELECT id, condition_key, severity FROM anomalies
        WHERE device_id = $1 AND resolved_at IS NULL AND condition_key IS NOT NULL
        """,
        device_id,
    )
    open_by_key: dict[str, Any] = {r["condition_key"]: r for r in open_rows}
    changed = 0

    for f in ev.findings:
        cur = open_by_key.get(f.key)
        if cur is None:
            await _create(conn, device_id, frame_ts, f)
            changed += 1
        elif SEVERITY_RANK[f.severity] > SEVERITY_RANK[cur["severity"]]:
            await conn.execute(
                """
                UPDATE anomalies
                SET severity = $2, description = $3,
                    acknowledged = FALSE, acknowledged_at = NULL, acknowledged_by = NULL
                WHERE id = $1
                """,
                cur["id"], f.severity, f.description,
            )
            changed += 1

    active = {f.key for f in ev.findings}
    for key in ev.evaluated - active:
        cur = open_by_key.get(key)
        if cur is not None:
            await conn.execute("UPDATE anomalies SET resolved_at = now() WHERE id = $1", cur["id"])
    return changed


async def _create(conn: asyncpg.Connection, device_id: str, frame_ts: float, f: Finding) -> None:
    # detected_at = heure de la trame (et non de réception) : si la carte renvoie des trames
    # mises en tampon après une coupure, l'alerte porte l'heure réelle du problème.
    await conn.execute(
        """
        INSERT INTO anomalies
            (device_id, detected_at, anomaly_type, severity, root_sensors, description, condition_key)
        VALUES ($1, to_timestamp($2::double precision), $3, $4, $5, $6, $7)
        """,
        device_id, frame_ts, f.anomaly_type, f.severity, f.root_sensors, f.description, f.key,
    )
