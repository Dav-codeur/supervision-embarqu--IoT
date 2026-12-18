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

    # Tolérance sur l'horodatage envoyé par la carte (secondes dans le futur)
    max_future_skew_s: int = 300


settings = Settings()
