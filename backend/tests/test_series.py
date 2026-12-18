"""Tests du regroupement des mesures pour les graphiques."""
from app.db import bucket_seconds


def test_courte_periode_reste_a_la_cadence_de_la_carte():
    # 15 min -> 2,25 s calculées, mais on ne descend jamais sous 5 s (cadence d'envoi)
    assert bucket_seconds(0.25) == 5.0


def test_24h_tient_en_environ_400_points():
    b = bucket_seconds(24)
    assert 24 * 3600 / b <= 400 + 1


def test_7_jours_tient_en_environ_400_points():
    b = bucket_seconds(168)
    assert 168 * 3600 / b <= 400 + 1
