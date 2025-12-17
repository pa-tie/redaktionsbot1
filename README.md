# Redaktionsbot (Cloud Run)
Flask-Microservice, der einmal täglich (oder nach Bedarf) Statusübergänge aus dem Data Warehouse holt und eine Slack-Nachricht verschickt. Dieses README deckt lokalen Test, ein erstes manuelles Cloud-Run-Deployment sowie den automatischen Weg über Cloud Build, Artifact Registry, Secret Manager und Cloud Scheduler ab.

## 1. Voraussetzungen
- gcloud CLI ≥ 470, ein aktives Google-Cloud-Projekt mit Billing.
- Folgende APIs einmalig aktivieren:
  ```bash
  gcloud services enable run.googleapis.com \
    cloudscheduler.googleapis.com \
    artifactregistry.googleapis.com \
    secretmanager.googleapis.com
  ```
- Postgres-Lesezugang und ein Slack Incoming Webhook.

## 2. Lokale Entwicklung
```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
# lokale Variablen setzen (siehe .env.example) – alternativ dotenv nutzen:
cp .env.example .env  # bearbeiten, dann ...
export $(grep -v '^#' .env | xargs)  # oder mit tools wie direnv
python main.py  # http://127.0.0.1:8080
```
Ohne `SLACK_WEBHOOK` liefert `POST /` ein JSON-Preview anstatt Slack aufzurufen.

### Bot-Ordnerstruktur & Endpoints
- Alle Bots leben im Package `bots/`. Beispiel: `bots/redaktion.py` implementiert den Wochenvergleich.
- `main.py` registriert jeden Bot unter `/bots/<slug>`. GET `/` zeigt die verfügbaren Bots, `POST /bots/redaktion` löst den bestehenden Bot aus. `POST /` ruft weiterhin den in `DEFAULT_BOT` hinterlegten Bot (Default `redaktion`) auf.
- Für neue Bots einfach eine weitere Datei `bots/<name>.py` mit einer `run()`-Funktion ergänzen und in `bots/__init__.py` registrieren.
- Secrets laufen per Env-Variablen, idealerweise mit Präfix: `REDAKTIONSBOT_DB_DSN`, `REDAKTIONSBOT_SLACK_WEBHOOK`, … Die Module fallen automatisch auf die unpräfixte Variante zurück, falls das Präfix fehlt (praktisch für lokale Tests).

## 3. Erstes Deployment (schnell, ohne Pipeline)
```bash
gcloud run deploy redaktionsbot \
  --source . \
  --region europe-west3 \
  --allow-unauthenticated \
  --set-env-vars DB_DSN="postgresql://user:pwd@host:5432/dbname" \
  --set-env-vars SLACK_WEBHOOK="https://hooks.slack.com/services/..." \
  --set-env-vars STATUS_LIMIT=10
```
Für private Services `--no-allow-unauthenticated` setzen und später Cloud Scheduler bzw. API-Gateways mit IAM absichern.

## 4. Secrets vorbereiten
1. Secret Manager Einträge anlegen:
   ```bash
   gcloud secrets create redaktionsbot-db --replication-policy="automatic"
   printf '%s' "$DB_DSN" | gcloud secrets versions add redaktionsbot-db --data-file=-

   gcloud secrets create redaktionsbot-slack --replication-policy="automatic"
   printf '%s' "$SLACK_WEBHOOK" | gcloud secrets versions add redaktionsbot-slack --data-file=-
   ```
2. Dem Cloud-Build-Service-Account (`$PROJECT_NUMBER@cloudbuild.gserviceaccount.com`) Rollen erteilen:
   - `roles/run.admin`
   - `roles/artifactregistry.admin`
   - `roles/secretmanager.secretAccessor`

## 5. Artifact Registry & Cloud Build
### Repository anlegen
```bash
gcloud artifacts repositories create redaktionsbots \
  --repository-format=DOCKER \
  --location=europe-west3
```

### Pipeline ausführen
Die Parameter (`_...`) werden bei jedem Build gesetzt – so können mehrere Bots das gleiche `cloudbuild.yaml` nutzen.

```bash
gcloud builds submit \
  --config cloudbuild.yaml \
  --substitutions=_REGION=europe-west3, \
                 _SERVICE=redaktionsbot, \
                 _ARTIFACT_REPO=redaktionsbots, \
                 _STATUS_LIMIT=10, \
                 _DB_SECRET=projects/$PROJECT_NUMBER/secrets/redaktionsbot-db, \
                 _WEBHOOK_SECRET=projects/$PROJECT_NUMBER/secrets/redaktionsbot-slack
```

### Was muss angepasst werden?
- `_REGION`: Cloud-Run-Region (muss zu Artifact Registry passen).
- `_SERVICE`: Name des Cloud-Run-Services (z. B. `redaktionsbot`).
- `_ARTIFACT_REPO`: Name des Artifact-Registry-Repos, das Docker-Images speichert.
- `_STATUS_LIMIT`: Zahl der Statuszeilen in der Slack-Nachricht.
- `_DB_SECRET` / `_WEBHOOK_SECRET`: Vollständige Secret-IDs inkl. Projekt-Nummer.

Der Build läuft in vier Schritten:
1. **Test:** installiert Dependencies und `compileall main.py` als schneller Syntax-Check.
2. **Build image:** Docker build → Image.
3. **Push image:** Upload in Artifact Registry.
4. **Deploy:** `gcloud run deploy` mit Secret-Mounts (`--set-secrets`) und `STATUS_LIMIT` als Env.

## 6. Cloud Scheduler (HTTP-Trigger)
Hole zuerst die Service-URL:  
```bash
gcloud run services describe redaktionsbot \
  --region europe-west3 \
  --format='value(status.url)'
```

### Service privat
Falls `--no-allow-unauthenticated` aktiv war: Service Account mit `roles/run.invoker` erstellen oder vorhandenen (z. B. `scheduler-invoker@…`) verwenden und beim Job `--oauth-service-account-email` setzen.

### Beispiele
Täglicher Trigger (09:00 Berlin):
```bash
gcloud scheduler jobs create http redaktionsbot-daily \
  --schedule="0 9 * * *" \
  --time-zone="Europe/Berlin" \
  --uri="https://<cloud-run-url>/bots/redaktion" \
  --http-method=POST \
  --oauth-service-account-email="scheduler-invoker@${GOOGLE_CLOUD_PROJECT}.iam.gserviceaccount.com"
```

Einmaliger Trigger (17.11.2025 09:30 Berlin):
```bash
gcloud scheduler jobs create http redaktionsbot-once \
  --schedule="30 9 17 11 *" \
  --time-zone="Europe/Berlin" \
  --uri="https://<cloud-run-url>/bots/redaktion" \
  --http-method=POST \
  --oauth-service-account-email="scheduler-invoker@${GOOGLE_CLOUD_PROJECT}.iam.gserviceaccount.com"
```

Manuell auslösen (sofortiger zusätzlicher Lauf):
```bash
gcloud scheduler jobs run redaktionsbot-once
```

## 7. Nächste Schritte / Monitoring
- Cloud Logging & Error Reporting prüfen (`gcloud logs read --service redaktionsbot`).
- Alerts in Cloud Monitoring anlegen (z. B. Fehlerquote & Scheduler-Fehlschläge).
- Für weitere Bots lediglich Code + Secrets + Substitutions duplizieren; Cloud Build und README bleiben identisch.
# redaktionsbot
# redaktionsbot
# redaktionsbot1
