# Recette de fabrication de l'image Docker du backend.
# Une image est un "modèle" figé (système + Python + ton code) à partir duquel
# Docker lance des conteneurs identiques sur n'importe quelle machine.

FROM python:3.13-slim

# Les logs apparaissent tout de suite dans "docker compose logs" (pas de mise en mémoire tampon)
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

WORKDIR /srv

# On copie d'abord la liste des dépendances : Docker met cette étape en cache,
# donc un changement dans ton code ne réinstalle pas tout à chaque fois.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
