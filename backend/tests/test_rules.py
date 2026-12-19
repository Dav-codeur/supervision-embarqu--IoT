"""Tests de la couche de règles (fonctions pures, sans base de données)."""
from app.config import Settings
from app.rules import CRITICAL, WARNING, check_faults, check_intrusion, check_thresholds, soil_percent

CFG = Settings()   # seuils par défaut : température 20-30 °C, etc.


def sev(ev, key):
    return {f.key: f.severity for f in ev.findings}.get(key)


# ---- seuils -------------------------------------------------------------------------
def test_valeurs_normales_aucune_alerte():
    ev = check_thresholds({"temperature_c": 24, "humidity_pct": 45, "soil_raw": 2300}, CFG)
    assert ev.findings == []
    assert ev.evaluated == {"threshold:temperature_c", "threshold:humidity_pct", "threshold:soil_raw"}


def test_bornes_incluses_sont_normales():
    ev = check_thresholds({"temperature_c": 30, "humidity_pct": 75, "soil_raw": 1500 + 1}, CFG)
    assert ev.findings == []
    assert check_thresholds({"temperature_c": 20}, CFG).findings == []


def test_temperature_avertissement_puis_critique():
    assert sev(check_thresholds({"temperature_c": 31}, CFG), "threshold:temperature_c") == WARNING
    assert sev(check_thresholds({"temperature_c": 19}, CFG), "threshold:temperature_c") == WARNING
    assert sev(check_thresholds({"temperature_c": 41}, CFG), "threshold:temperature_c") == CRITICAL
    assert sev(check_thresholds({"temperature_c": 4}, CFG), "threshold:temperature_c") == CRITICAL


def test_humidite_air():
    assert sev(check_thresholds({"humidity_pct": 80}, CFG), "threshold:humidity_pct") == WARNING
    assert sev(check_thresholds({"humidity_pct": 92}, CFG), "threshold:humidity_pct") == CRITICAL
    assert sev(check_thresholds({"humidity_pct": 22}, CFG), "threshold:humidity_pct") == WARNING


def test_sol_trop_mouille_et_trop_sec():
    assert sev(check_thresholds({"soil_raw": 1500}, CFG), "threshold:soil_raw") == WARNING
    assert sev(check_thresholds({"soil_raw": 1200}, CFG), "threshold:soil_raw") == CRITICAL
    assert sev(check_thresholds({"soil_raw": 1070}, CFG), "threshold:soil_raw") == CRITICAL
    assert sev(check_thresholds({"soil_raw": 2850}, CFG), "threshold:soil_raw") == WARNING
    assert sev(check_thresholds({"soil_raw": 2960}, CFG), "threshold:soil_raw") == WARNING


def test_capteur_sans_valeur_nest_pas_evalue():
    ev = check_thresholds({"temperature_c": None, "humidity_pct": None, "soil_raw": 2300}, CFG)
    assert "threshold:temperature_c" not in ev.evaluated      # alerte existante : ni créée ni résolue
    assert "threshold:humidity_pct" not in ev.evaluated
    assert "threshold:soil_raw" in ev.evaluated


def test_pourcentage_sol_calibration():
    assert soil_percent(2960, CFG) == 0
    assert soil_percent(1070, CFG) == 100
    assert soil_percent(5000, CFG) == 0       # borné
    assert soil_percent(0, CFG) == 100
    assert 45 <= soil_percent(2015, CFG) <= 55


def test_message_contient_la_valeur_mesuree():
    f = check_thresholds({"temperature_c": 33}, CFG).findings[0]
    assert "33" in f.description and f.root_sensors == ["temperature_c"]


# ---- capteur défaillant -------------------------------------------------------------
def hist(n_bad, n_ok=0, key="dht11", state="timeout", extra=None):
    base = {"dht11": "ok", "soil": "ok", "pir": "ok", **(extra or {})}
    bad = {**base, key: state}
    return [bad] * n_bad + [base] * n_ok


def test_erreur_isolee_ignoree():
    assert check_faults(hist(1, 11), CFG).findings == []
    assert check_faults(hist(2, 10), CFG).findings == []


def test_defaillance_avertissement_puis_critique():
    f = check_faults(hist(3, 9), CFG).findings
    assert [(x.key, x.severity) for x in f] == [("fault:dht11", WARNING)]
    assert f[0].root_sensors == ["temperature_c", "humidity_pct"]
    assert check_faults(hist(12), CFG).findings[0].severity == CRITICAL


def test_retour_a_la_normale_marque_la_cle_comme_evaluee_sans_alerte():
    ev = check_faults(hist(0, 12), CFG)
    assert ev.findings == [] and "fault:dht11" in ev.evaluated


def test_une_trame_ok_recente_interrompt_la_serie():
    h = [{"dht11": "ok", "soil": "ok", "pir": "ok"}] + hist(11)
    assert check_faults(h, CFG).findings == []


def test_capteur_non_declare_ignore():
    ev = check_faults(hist(0, 12), CFG)
    assert "fault:rfid" not in ev.evaluated           # RFID absent de sensor_status


def test_rfid_declare_et_en_erreur():
    h = hist(3, 9, key="rfid", state="error", extra={"rfid": "ok"})
    f = check_faults(h, CFG).findings
    assert [x.key for x in f] == ["fault:rfid"]


def test_historique_vide():
    assert check_faults([], CFG).findings == []


# ---- intrusion ----------------------------------------------------------------------
def test_intrusion_mouvement_sans_badge():
    f = check_intrusion(1, True, False, CFG)
    assert f is not None and f.severity == CRITICAL and f.anomaly_type == "intrusion"


def test_pas_dintrusion_si_badge_recent_ou_pas_de_mouvement_ou_pas_de_lecteur():
    assert check_intrusion(1, True, True, CFG) is None
    assert check_intrusion(0, True, False, CFG) is None
    assert check_intrusion(1, False, False, CFG) is None     # lecteur RFID absent : règle désactivée
    assert check_intrusion(None, True, False, CFG) is None
