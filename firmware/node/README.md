# Firmware du nœud de supervision (ESP32-S3)

Lit le DHT11, le capteur d'humidité du sol et le PIR, puis publie des trames JSON
sur MQTT (QoS 1) en suivant `docs/contrat_json.md`.

## Mise en route

Dans un terminal ESP-IDF, depuis `firmware/node` :

```
idf.py set-target esp32s3
idf.py menuconfig          # menu "Node configuration" : Wi-Fi, broker MQTT, mots de passe
idf.py build flash monitor
```

Dans `menuconfig`, renseigner au minimum : SSID et mot de passe Wi-Fi (réseau 2,4 GHz),
URI du broker (`mqtt://<IP du PC>:1883`), mot de passe MQTT du compte `esp32-node-01`.

Les mots de passe sont enregistrés dans `sdkconfig`, qui ne doit jamais être versionné.

## Vérification côté serveur

```
docker exec -it mosquitto mosquitto_sub -u backend -P <mot de passe backend> -t "iot/#" -v
```

## Fichiers

| Fichier | Rôle |
|---|---|
| `main/main.c` | démarrage, tâche d'échantillonnage, construction des trames |
| `main/wifi_sta.*` | connexion Wi-Fi et reconnexion automatique |
| `main/time_sync.*` | mise à l'heure SNTP |
| `main/mqtt_link.*` | client MQTT, testament, numérotation, tampon circulaire |
| `main/sensors.*` | DHT11, sol (ADC), PIR (interruption) |
| `main/rfid.*` | interface RFID (code du RC522 à intégrer) |
| `main/Kconfig.projbuild` | options visibles dans menuconfig |
| `sdkconfig.defaults` | réglages par défaut versionnés |
