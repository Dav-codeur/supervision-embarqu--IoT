-- Schéma PostgreSQL 16 - Supervision et diagnostic embarqué
-- Chargé automatiquement au premier démarrage du conteneur postgres
-- (monté dans /docker-entrypoint-initdb.d/).

CREATE TABLE devices (
    device_id     TEXT PRIMARY KEY,
    label         TEXT,
    status        TEXT NOT NULL DEFAULT 'offline'
                  CHECK (status IN ('online', 'offline')),
    boot_id       BIGINT,          -- dernier démarrage connu de la carte
    last_seq      BIGINT,          -- dernier numéro de séquence reçu
    last_seen_at  TIMESTAMPTZ
);

CREATE TABLE telemetry_data (
    id             BIGSERIAL PRIMARY KEY,
    device_id      TEXT NOT NULL REFERENCES devices(device_id),
    boot_id        BIGINT NOT NULL,
    seq            BIGINT NOT NULL,
    device_ts      TIMESTAMPTZ NOT NULL,                 -- heure de la carte (SNTP)
    recorded_at    TIMESTAMPTZ NOT NULL DEFAULT now(),   -- heure de réception serveur
    uptime_s       BIGINT,
    rssi_dbm       INTEGER,
    free_heap      INTEGER,
    sensors        JSONB NOT NULL,
    sensor_status  JSONB NOT NULL,
    anomaly_score  REAL,
    -- seq repart de 0 à chaque redémarrage : l'unicité porte sur (boot_id, seq)
    UNIQUE (device_id, boot_id, seq)
);
CREATE INDEX idx_telemetry_device_ts ON telemetry_data (device_id, device_ts DESC);
CREATE INDEX idx_telemetry_sensors   ON telemetry_data USING GIN (sensors);

CREATE TABLE authorized_badges (
    badge_uid   TEXT PRIMARY KEY,        -- ex. 'A4:7B:19:02'
    label       TEXT,
    active      BOOLEAN NOT NULL DEFAULT TRUE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE system_events (
    id           BIGSERIAL PRIMARY KEY,
    device_id    TEXT NOT NULL REFERENCES devices(device_id),
    boot_id      BIGINT,
    seq          BIGINT,
    device_ts    TIMESTAMPTZ,            -- NULL pour les événements générés côté serveur (LWT)
    recorded_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    event_type   TEXT NOT NULL,          -- rfid_scan, device_online, device_offline, boot...
    badge_uid    TEXT,
    authorized   BOOLEAN,                -- décidé par le backend (table authorized_badges)
    details      JSONB
);
CREATE INDEX idx_events_device_type_ts
    ON system_events (device_id, event_type, device_ts DESC);
-- Un même événement redélivré par le broker (QoS 1) n'est enregistré qu'une fois.
CREATE UNIQUE INDEX uq_events_device_boot_seq
    ON system_events (device_id, boot_id, seq);

CREATE TABLE anomalies (
    id               BIGSERIAL PRIMARY KEY,
    device_id        TEXT NOT NULL REFERENCES devices(device_id),
    detected_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    anomaly_type     TEXT NOT NULL
                     CHECK (anomaly_type IN
                       ('sensor_fault', 'intrusion', 'unknown_badge',
                        'ml_drift', 'device_offline', 'threshold')),
    severity         TEXT NOT NULL CHECK (severity IN ('warning', 'critical')),
    score            REAL,
    root_sensors     JSONB,              -- capteurs responsables, ex. ["temperature_c"]
    description      TEXT,
    acknowledged     BOOLEAN NOT NULL DEFAULT FALSE,
    acknowledged_at  TIMESTAMPTZ,
    acknowledged_by  TEXT,
    condition_key    TEXT,               -- problème suivi par les règles (ex. threshold:temperature_c)
    resolved_at      TIMESTAMPTZ         -- renseigné quand le problème a disparu
);
CREATE INDEX idx_anomalies_state ON anomalies (acknowledged, detected_at DESC);
CREATE INDEX idx_anomalies_open ON anomalies (device_id, condition_key) WHERE resolved_at IS NULL;

-- Équipement de départ
INSERT INTO devices (device_id, label) VALUES ('esp32-node-01', 'Noeud principal');
