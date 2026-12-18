"""Application FastAPI : lance l'ingestion MQTT en tâche de fond et expose une API REST.

FastAPI est un framework web Python : on déclare des "routes" (une adresse + une
fonction) et il s'occupe du protocole HTTP, de la validation des paramètres et de
la documentation automatique (page /docs).
"""
import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.staticfiles import StaticFiles

from . import db
from .config import settings
from .ingest import Ingestor
from .models import AcknowledgeRequest

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s : %(message)s")
log = logging.getLogger("main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Démarrage : base de données, puis ingestion MQTT en tâche de fond.
    pool = await db.create_pool(settings)
    await db.migrate(pool)
    ingestor = Ingestor(pool, settings)
    task = asyncio.create_task(ingestor.run())
    app.state.pool = pool
    app.state.ingestor = ingestor
    log.info("Backend prêt")
    yield
    # Arrêt propre
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
    await pool.close()


app = FastAPI(title="Supervision embarquée - API", version="1.0", lifespan=lifespan)


@app.get("/health")
async def health(request: Request):
    """État du service : à consulter en premier quand quelque chose ne va pas."""
    try:
        await request.app.state.pool.fetchval("SELECT 1")
        db_ok = True
    except Exception:
        db_ok = False
    ing: Ingestor = request.app.state.ingestor
    return {
        "status": "ok" if db_ok and ing.connected else "degraded",
        "database": db_ok,
        "mqtt_connected": ing.connected,
        "counters": dict(ing.counters),
    }


@app.get("/api/devices")
async def get_devices(request: Request):
    return await db.list_devices(request.app.state.pool)


@app.get("/api/telemetry")
async def get_telemetry(
    request: Request,
    device_id: Optional[str] = None,
    limit: int = Query(100, ge=1, le=5000),
):
    """Dernières mesures, de la plus récente à la plus ancienne."""
    return await db.list_telemetry(request.app.state.pool, device_id, limit)


@app.get("/api/telemetry/series")
async def get_series(
    request: Request,
    device_id: str,
    hours: float = Query(1, gt=0, le=168),
):
    """Mesures regroupées par tranches de temps, pour les graphiques (jusqu'à 7 jours)."""
    return await db.telemetry_series(request.app.state.pool, device_id, hours)


@app.get("/api/events")
async def get_events(
    request: Request,
    device_id: Optional[str] = None,
    limit: int = Query(100, ge=1, le=1000),
):
    return await db.list_events(request.app.state.pool, device_id, limit)


@app.get("/api/anomalies")
async def get_anomalies(
    request: Request,
    acknowledged: Optional[bool] = None,
    limit: int = Query(100, ge=1, le=1000),
):
    """Alertes. Avec ?acknowledged=false : seulement celles qui attendent un opérateur."""
    return await db.list_anomalies(request.app.state.pool, acknowledged, limit)


@app.post("/api/anomalies/{anomaly_id}/acknowledge")
async def acknowledge(request: Request, anomaly_id: int, body: AcknowledgeRequest):
    """L'opérateur prend en compte une alerte."""
    row = await db.acknowledge_anomaly(request.app.state.pool, anomaly_id, body.acknowledged_by)
    if row is None:
        raise HTTPException(status_code=404, detail="Alerte introuvable ou déjà acquittée")
    return row


# Interface web : les fichiers du dossier frontend/ sont servis à la racine (http://localhost:8000/).
# Ce montage doit rester EN DERNIER : il répond à toutes les adresses non reconnues avant lui,
# donc il ne doit pas masquer /api/... ni /health.
_frontend = Path(settings.frontend_dir)
if _frontend.is_dir():
    app.mount("/", StaticFiles(directory=_frontend, html=True), name="frontend")
else:
    log.warning("Dossier frontend introuvable (%s) : l'interface web est désactivée", _frontend)
