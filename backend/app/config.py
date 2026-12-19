"""Configuration du backend, lue dans les variables d'environnement.

En production (Docker), ces variables sont fournies par docker-compose.yml, qui
les lit lui-même dans ton fichier .env. Aucun mot de passe n'est écrit dans le code.
"""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # pydantic-settings fait correspondre POSTGRES_HOST (variable d'environnement)
    # à postgres_host (attribut), sans tenir compte des majuscules.
    model_config = SettingsConfigDict(extra="ignore")

    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_user: str = "supervision"
    postgres_password: str = ""
    postgres_db: str = "supervision"

    mqtt_host: str = "localhost"
    mqtt_port: int = 1883
    mqtt_user: str = "backend"
    mqtt_password: str = ""
    # Identifiant fixe + session persistante : si le backend est arrêté quelques
    # minutes, le broker garde les messages QoS 1 et les lui remet au retour.
    mqtt_client_id: str = "backend-ingest"

    # Dossier de l'interface web (dans le conteneur : monté depuis ./frontend)
    frontend_dir: str = "/srv/frontend"

    # --- Règles d'alerte (couche 1 du moteur d'anomalies) --------------------------
    # Chaque valeur peut être changée dans le fichier .env (ex. TEMP_WARN_MAX=32),
    # puis : docker compose up -d api
    # Température (°C) : hors de [warn_min, warn_max] = avertissement,
    # hors de [crit_min, crit_max] = critique.
    temp_warn_min: float = 20
    temp_warn_max: float = 30
    temp_crit_min: float = 5
    temp_crit_max: float = 40
    # Humidité de l'air (%)
    hum_warn_min: float = 25
    hum_warn_max: float = 75
    hum_crit_min: float = 15
    hum_crit_max: float = 90
    # Capteur de sol HW-390 (valeur brute ADC : plus bas = plus humide).
    # *_ref = mesures de calibration (sec en l'air / trempé dans l'eau) ; elles ne servent
    # qu'à exprimer la valeur en pourcentage dans les messages.
    soil_dry_ref: int = 2960
    soil_wet_ref: int = 1070
    soil_dry_warn: int = 2850   # au-dessus : capteur sorti de terre ou sol sec
    soil_wet_warn: int = 1500   # en dessous : très mouillé (risque de fuite)
    soil_wet_crit: int = 1200   # en dessous : quasiment dans l'eau
    # Capteur défaillant : nombre de trames consécutives en erreur
    fault_warn_frames: int = 3
    fault_crit_frames: int = 12
    # Intrusion : un mouvement est "justifié" si un badge valide a été lu dans les N s avant
    intrusion_window_s: int = 30

    # Tolérance sur l'horodatage envoyé par la carte (secondes dans le futur)
    max_future_skew_s: int = 300


settings = Settings()
