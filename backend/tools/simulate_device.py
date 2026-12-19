"""Simulateur d'une carte : publie des trames conformes au contrat JSON.

Utilité : tester le backend (et plus tard la détection d'anomalies) sans carte
branchée, et produire des scénarios de panne reproductibles.

Exemples (depuis la racine du projet, avec le broker lancé) :
    python backend/tools/simulate_device.py --password MDP_ESP --count 20
    python backend/tools/simulate_device.py --password MDP_ESP --scenario overheat --count 40
    python backend/tools/simulate_device.py --password MDP_ESP --scenario intrusion
    python backend/tools/simulate_device.py --password MDP_ESP --scenario visit

Scénarios : overheat (température qui monte), leak (sol qui se mouille), sensor_fault
(DHT11 débranché), intrusion (mouvement + badge inconnu), visit (badge valide puis mouvement :
aucune alerte attendue). Pour "visit", le badge A4:7B:19:02 doit être autorisé en base :
    docker compose exec postgres psql -U <POSTGRES_USER> -d <POSTGRES_DB> -c "INSERT INTO authorized_badges (badge_uid, label) VALUES ('A4:7B:19:02', 'Badge test') ON CONFLICT DO NOTHING;"

Pour joindre le broker depuis ton PC, le port 1883 doit être publié (c'est le cas
dans docker-compose.yml). Installer la dépendance : pip install aiomqtt
"""
import argparse
import asyncio
import json
import math
import random
import time

import aiomqtt


def make_telemetry(args, boot_id: int, seq: int, started: float, i: int) -> dict:
    """Une trame "normale" : le DHT11 mesure au degré / au pour-cent près, avec un peu de bruit."""
    temp = 22 + 1.5 * math.sin(i / 20) + random.uniform(-0.4, 0.4)
    hum = 45 + 3 * math.sin(i / 30) + random.uniform(-1, 1)
    soil = 2300 + random.randint(-25, 25)
    motion = 1 if random.random() < 0.03 else 0
    rfid_scenario = args.scenario in ("intrusion", "visit")
    if rfid_scenario:
        motion = 0                         # pas de mouvement parasite : on contrôle le scénario
    dht_state, soil_state = "ok", "ok"

    if args.scenario == "overheat":        # dérive de température : +0,5 °C par trame
        temp += 0.5 * i
    elif args.scenario == "leak":          # fuite : le capteur de sol se mouille
        soil = max(900, soil - 40 * i)
    elif args.scenario in ("intrusion", "visit") and i == args.count // 2:
        motion = 1                         # quelqu'un passe devant le détecteur
    elif args.scenario == "sensor_fault":  # DHT11 débranché
        dht_state = "timeout"

    temperature_c = None if dht_state != "ok" else float(round(min(temp, 50)))
    humidity_pct = None if dht_state != "ok" else float(round(hum))
    return {
        "device_id": args.device,
        "boot_id": boot_id,
        "seq": seq,
        "ts": int(time.time()),
        "uptime_s": int(time.time() - started),
        "rssi_dbm": random.randint(-68, -58),
        "free_heap": 214000 + random.randint(-300, 300),
        "sensors": {
            "temperature_c": temperature_c,
            "humidity_pct": humidity_pct,
            "soil_raw": soil,
            "motion": motion,
        },
        "sensor_status": {"dht11": dht_state, "soil": soil_state, "pir": "ok",
                          # Ces scénarios simulent une carte DONT le lecteur RFID est branché
                          **({"rfid": "ok"} if rfid_scenario else {})},
    }


async def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--host", default="localhost")
    p.add_argument("--port", type=int, default=1883)
    p.add_argument("--user", default="esp32-node-01")
    p.add_argument("--password", required=True)
    p.add_argument("--device", default="esp32-node-01")
    p.add_argument("--period", type=float, default=1.0, help="secondes entre deux trames")
    p.add_argument("--count", type=int, default=20)
    p.add_argument("--scenario", default="normal",
                   choices=["normal", "overheat", "leak", "sensor_fault", "intrusion", "visit"])
    args = p.parse_args()

    boot_id = random.getrandbits(32)
    started = time.time()
    seq = 0
    base = f"iot/{args.device}"

    async with aiomqtt.Client(args.host, args.port, username=args.user, password=args.password,
                              identifier=f"sim-{args.device}") as client:
        await client.publish(f"{base}/status", "online", qos=1, retain=True)
        for i in range(args.count):
            if args.scenario == "visit" and i == args.count // 2:
                # Visiteur autorisé : il badge AVANT de passer devant le détecteur
                event = {"device_id": args.device, "boot_id": boot_id, "seq": seq,
                         "ts": int(time.time()), "event_type": "rfid_scan",
                         "data": {"badge_uid": "A4:7B:19:02"}}
                await client.publish(f"{base}/event", json.dumps(event), qos=1)
                seq += 1
            frame = make_telemetry(args, boot_id, seq, started, i)
            await client.publish(f"{base}/telemetry", json.dumps(frame), qos=1)
            seq += 1
            if args.scenario == "intrusion" and i == args.count // 2:
                # Mouvement + badge inconnu au milieu du scénario
                event = {"device_id": args.device, "boot_id": boot_id, "seq": seq,
                         "ts": int(time.time()), "event_type": "rfid_scan",
                         "data": {"badge_uid": "DE:AD:BE:EF"}}
                await client.publish(f"{base}/event", json.dumps(event), qos=1)
                seq += 1
            await asyncio.sleep(args.period)
    print(f"{args.count} trames envoyées (scénario {args.scenario}, boot_id {boot_id})")


if __name__ == "__main__":
    asyncio.run(main())
