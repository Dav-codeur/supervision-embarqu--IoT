"""Couche 1 du moteur d'anomalies : les règles.

Une règle est une condition écrite à la main ("la température dépasse 30 °C").
Contrairement au machine learning, elle est prévisible et explicable : quand elle
se déclenche, on sait exactement pourquoi. C'est la base de la détection ; les
couches suivantes (z-score, Isolation Forest) repèrent ce que les règles ne
prévoient pas.

Ce fichier ne contient que de la logique pure : des fonctions qui reçoivent des
valeurs et renvoient des résultats, sans accès à la base ni au réseau. On peut donc
les tester très simplement (tests/test_rules.py). Le branchement sur la base est
dans alerts.py.
"""
from dataclasses import dataclass, field
from typing import Optional

from .config import Settings

WARNING, CRITICAL = "warning", "critical"
SEVERITY_RANK = {WARNING: 1, CRITICAL: 2}

# Capteurs surveillés pour la défaillance : état dans sensor_status -> grandeurs concernées
FAULT_SENSORS: dict[str, tuple[str, list[str]]] = {
    "dht11": ("DHT11 (température et humidité de l'air)", ["temperature_c", "humidity_pct"]),
    "soil": ("Capteur d'humidité du sol", ["soil_raw"]),
    "pir": ("Détecteur de mouvement", ["motion"]),
    "rfid": ("Lecteur de badge", ["rfid"]),
}
STATE_FR = {"timeout": "ne répond pas", "out_of_range": "valeur aberrante", "error": "en erreur"}


@dataclass(frozen=True)
class Finding:
    """Une condition anormale constatée."""
    key: str                 # identifie le problème (ex. "threshold:temperature_c")
    anomaly_type: str        # threshold | sensor_fault | intrusion
    severity: str            # warning | critical
    root_sensors: list[str]
    description: str


@dataclass
class Evaluation:
    findings: list[Finding] = field(default_factory=list)
    # Clés dont la condition a pu être vérifiée sur cette trame. Une alerte ouverte dont la clé
    # est vérifiée et qui n'apparaît plus dans findings est résolue (le problème a disparu).
    # Si le capteur est en panne, la clé n'est pas vérifiée : l'alerte reste ouverte.
    evaluated: set[str] = field(default_factory=set)


def _range_severity(v: float, warn_min: float, warn_max: float,
                    crit_min: float, crit_max: float) -> Optional[str]:
    # On teste d'abord le niveau critique, plus large en gravité.
    if v < crit_min or v > crit_max:
        return CRITICAL
    if v < warn_min or v > warn_max:
        return WARNING
    return None


def soil_percent(raw: int, cfg: Settings) -> int:
    """Convertit la valeur brute en % d'humidité, d'après la calibration (borné 0-100)."""
    span = cfg.soil_dry_ref - cfg.soil_wet_ref
    pct = (cfg.soil_dry_ref - raw) / span * 100
    return int(round(max(0, min(100, pct))))


def check_thresholds(sensors: dict, cfg: Settings) -> Evaluation:
    """Seuils sur les valeurs mesurées. Une valeur absente (None) n'est pas évaluée."""
    ev = Evaluation()

    t = sensors.get("temperature_c")
    if t is not None:
        ev.evaluated.add("threshold:temperature_c")
        sev = _range_severity(t, cfg.temp_warn_min, cfg.temp_warn_max, cfg.temp_crit_min, cfg.temp_crit_max)
        if sev:
            ev.findings.append(Finding(
                "threshold:temperature_c", "threshold", sev, ["temperature_c"],
                f"Température de {t:g} °C (plage normale : {cfg.temp_warn_min:g} à {cfg.temp_warn_max:g} °C)"))

    h = sensors.get("humidity_pct")
    if h is not None:
        ev.evaluated.add("threshold:humidity_pct")
        sev = _range_severity(h, cfg.hum_warn_min, cfg.hum_warn_max, cfg.hum_crit_min, cfg.hum_crit_max)
        if sev:
            ev.findings.append(Finding(
                "threshold:humidity_pct", "threshold", sev, ["humidity_pct"],
                f"Humidité de l'air de {h:g} % (plage normale : {cfg.hum_warn_min:g} à {cfg.hum_warn_max:g} %)"))

    s = sensors.get("soil_raw")
    if s is not None:
        ev.evaluated.add("threshold:soil_raw")
        pct = soil_percent(s, cfg)
        if s <= cfg.soil_wet_crit:
            ev.findings.append(Finding(
                "threshold:soil_raw", "threshold", CRITICAL, ["soil_raw"],
                f"Sol quasiment immergé (valeur {s}, environ {pct} % d'humidité) : fuite probable"))
        elif s <= cfg.soil_wet_warn:
            ev.findings.append(Finding(
                "threshold:soil_raw", "threshold", WARNING, ["soil_raw"],
                f"Sol très mouillé (valeur {s}, environ {pct} % d'humidité) : risque de fuite"))
        elif s >= cfg.soil_dry_warn:
            ev.findings.append(Finding(
                "threshold:soil_raw", "threshold", WARNING, ["soil_raw"],
                f"Sol très sec ou capteur sorti de terre (valeur {s}, environ {pct} % d'humidité)"))
    return ev


def check_faults(history: list[dict], cfg: Settings) -> Evaluation:
    """Capteur défaillant : état différent de "ok" sur plusieurs trames de suite.

    `history` = les sensor_status des dernières trames, de la plus récente à la plus
    ancienne. On exige plusieurs trames d'affilée car un DHT11 rate parfois une lecture
    isolée sans que ce soit une panne.
    """
    ev = Evaluation()
    if not history:
        return ev
    latest = history[0]
    for key, (label, roots) in FAULT_SENSORS.items():
        if key not in latest:        # capteur non déclaré (ex. RFID désactivé) : rien à surveiller
            continue
        fkey = f"fault:{key}"
        ev.evaluated.add(fkey)
        n = 0
        for st in history:
            if st.get(key, "ok") == "ok":
                break
            n += 1
        if n >= cfg.fault_crit_frames:
            sev = CRITICAL
        elif n >= cfg.fault_warn_frames:
            sev = WARNING
        else:
            continue
        ev.findings.append(Finding(
            fkey, "sensor_fault", sev, list(roots),
            f"{label} {STATE_FR.get(latest[key], latest[key])} depuis {n} trames consécutives"))
    return ev


def check_intrusion(motion: Optional[int], rfid_declared: bool,
                    valid_badge_recent: bool, cfg: Settings) -> Optional[Finding]:
    """Mouvement sans badge valide récent.

    Active seulement si la carte déclare un lecteur RFID : sans lecteur, impossible de
    distinguer une personne autorisée d'un intrus, et chaque mouvement serait une fausse alerte.
    """
    if not motion or not rfid_declared or valid_badge_recent:
        return None
    return Finding(
        "intrusion", "intrusion", CRITICAL, ["motion"],
        f"Mouvement détecté sans badge valide dans les {cfg.intrusion_window_s} s précédentes")
