# Moteur de règles (couche 1) - fichiers à copier

Extraire l'archive à la racine du projet (supervision-embarque-IoT\), en acceptant de remplacer.

Nouveaux : backend/app/rules.py, backend/app/alerts.py, backend/tests/test_rules.py
Remplacés : docker-compose.yml, backend/app/{config,db,ingest}.py, backend/db/schema.sql,
            backend/tools/simulate_device.py, frontend/app.js

Puis, à la racine :
    docker compose up -d --build api

La base existante est mise à jour automatiquement au démarrage (colonnes condition_key et
resolved_at, nouveau type d'alerte "threshold") : aucune donnée n'est perdue.

Réglage des seuils (optionnel) : ajouter une ligne dans .env, par exemple
    TEMP_WARN_MAX=32
puis : docker compose up -d api
Noms disponibles : TEMP_WARN_MIN/MAX, TEMP_CRIT_MIN/MAX, HUM_WARN_MIN/MAX, HUM_CRIT_MIN/MAX,
SOIL_DRY_WARN, SOIL_WET_WARN, SOIL_WET_CRIT, SOIL_DRY_REF, SOIL_WET_REF,
FAULT_WARN_FRAMES, FAULT_CRIT_FRAMES, INTRUSION_WINDOW_S.
