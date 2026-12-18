# Interface web - fichiers à copier

Racine du projet = supervision-embarque-IoT\

| Fichier de l'archive              | Action                                   |
|-----------------------------------|------------------------------------------|
| docker-compose.yml                | remplace celui de la racine              |
| backend/app/main.py, db.py, config.py | remplacent ceux de backend/app/      |
| backend/tests/test_series.py      | nouveau                                  |
| frontend/ (index.html, style.css, app.js, vendor/) | copier dans le dossier frontend/ existant |

Puis, à la racine :
    docker compose up -d --build api
Ouvrir http://localhost:8000
