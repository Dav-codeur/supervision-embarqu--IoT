# Contrat d'interface MQTT / JSON (v1.0)

## Topics

| Topic | Sens | QoS | Retain | Contenu |
|---|---|---|---|---|
| `iot/{device_id}/telemetry` | ESP32 → backend | 1 | non | mesures périodiques |
| `iot/{device_id}/event` | ESP32 → backend | 1 | non | événements ponctuels (badge RFID) |
| `iot/{device_id}/status` | ESP32 / broker → backend | 1 | oui | `online` à la connexion, `offline` via LWT |
| `iot/{device_id}/config` | backend → ESP32 | 1 | oui | paramètres distants (optionnel) |

## Règles communes

- `ts` : heure de la carte en secondes Unix UTC. La carte ne publie rien tant que SNTP n'est pas synchronisé.
- `boot_id` : entier aléatoire 32 bits (`esp_random()`) tiré à chaque démarrage.
- `seq` : compteur partagé entre télémétrie et événements, +1 à chaque trame, repart de 0 à chaque démarrage. Le backend détecte les pertes par `seq != last_seq + 1` pour un même `(device_id, boot_id)`.
- Une trame mise en tampon puis renvoyée garde son `ts` et son `seq` d'origine.
- Période d'échantillonnage par défaut : 5 s (le DHT11 ne supporte pas plus d'une lecture par seconde).

## Télémétrie : `iot/esp32-node-01/telemetry`

```json
{
  "device_id": "esp32-node-01",
  "boot_id": 2871364105,
  "seq": 1234,
  "ts": 1796650000,
  "uptime_s": 14520,
  "rssi_dbm": -62,
  "free_heap": 214000,
  "sensors": {
    "temperature_c": 24.0,
    "humidity_pct": 48.0,
    "soil_raw": 2310,
    "motion": 0
  },
  "sensor_status": {
    "dht11": "ok",
    "soil": "ok",
    "pir": "ok",
    "rfid": "ok"
  }
}
```

## Événement RFID : `iot/esp32-node-01/event`

```json
{
  "device_id": "esp32-node-01",
  "boot_id": 2871364105,
  "seq": 1235,
  "ts": 1796650012,
  "event_type": "rfid_scan",
  "data": { "badge_uid": "A4:7B:19:02" }
}
```

La carte envoie seulement l'UID. C'est le **backend** qui décide si le badge est autorisé (table `authorized_badges`) : on peut ainsi ajouter ou retirer un badge sans reflasher la carte.

## Statut : `iot/esp32-node-01/status`

Payload texte brut : `online` ou `offline`, publié en retain. `offline` est le message de testament (LWT) configuré à la connexion.

## Validation côté backend

| Champ | Contrôle |
|---|---|
| `device_id` | présent dans la table `devices` |
| `temperature_c` | nombre entre 0 et 50 (plage du DHT11) |
| `humidity_pct` | nombre entre 20 et 90 (plage du DHT11) |
| `soil_raw` | entier entre 0 et 4095 |
| `motion` | 0 ou 1 |
| `rssi_dbm` | entier entre -100 et 0 |
| `free_heap` | entier positif |
| `sensor_status.*` | `ok`, `timeout`, `out_of_range` ou `error` |
| `ts` | entier positif, pas dans le futur de plus de quelques minutes |

Une trame invalide est rejetée et journalisée, jamais stockée. Si un capteur a un statut différent de `ok`, sa valeur peut être `null` dans `sensors`.

## Config (optionnel) : `iot/esp32-node-01/config`

```json
{ "sample_period_s": 5 }
```
