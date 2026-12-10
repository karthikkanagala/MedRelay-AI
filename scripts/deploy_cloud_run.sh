#!/usr/bin/env bash
# Run in Google Cloud Shell from the MedRelay checkout with the reviewed commit as argument.
set -euo pipefail
set +x
umask 077
export CLOUDSDK_CORE_DISABLE_PROMPTS=1
project=medrelay-ai-517300
number=72604966350
region=asia-south1
service=medrelay-ai
secret=medrelay-jwt-signing
jwt_key=MEDRELAY_JWT_SECRET
revision=${1:?Pass the full verified release SHA}
[[ "$revision" =~ ^[0-9a-f]{40}$ && "$(git rev-parse HEAD)" == "$revision" ]]
[[ "$(git remote get-url origin)" == https://github.com/karthikkanagala/MedRelay-AI.git ]]

gcloud auth list --filter=status:ACTIVE --format='table(status)'
gcloud config set project "$project"
gcloud config list --format='table(core.project)'
actual_number=$(gcloud projects describe "$project" --format='value(projectNumber)')
[[ "$actual_number" == "$number" ]]
billing=$(gcloud billing projects describe "$project" --format='value(billingEnabled)')
printf 'Project billing enabled: %s\n' "$billing"
gcloud billing accounts list --format='table(open)' || echo 'Billing account list unavailable to this identity.'
if [[ "${billing,,}" != true ]]; then
  echo 'Deployment stopped. Ask the organizer to arrange approved billing for this project.' >&2
  exit 1
fi
echo 'Confirm organizer coverage in Cloud Billing, including possible overages. Free allowances and instance limits do not cap charges.'
echo 'Approval covers a public source build, image storage, service traffic, logs, two scoped service identities and Secret Manager.'
read -r -p 'If funding and deployment are explicitly approved, type DEPLOY medrelay-ai-517300: ' approval </dev/tty
[[ "$approval" == "DEPLOY $project" ]] || exit 1

gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
    secretmanager.googleapis.com iam.googleapis.com --project="$project"
regions=$(gcloud run regions list --project="$project" --format='value(name.basename())')
grep -Fxq "$region" <<<"$regions" || { echo "Region unavailable: $region" >&2; exit 1; }

# Create project-specific identities only if absent. The running web app cannot build or deploy.
for id in medrelay-runtime medrelay-build; do
  email="$id@$project.iam.gserviceaccount.com"
  existing=$(gcloud iam service-accounts list --project="$project" --filter="email=$email" --format='value(email)')
  if [[ "$existing" != "$email" ]]; then
    gcloud iam service-accounts create "$id" --project="$project" --display-name="$id"
  fi
done
runtime="medrelay-runtime@$project.iam.gserviceaccount.com"
builder="medrelay-build@$project.iam.gserviceaccount.com"
gcloud projects add-iam-policy-binding "$project" --member="serviceAccount:$builder" \
    --role=roles/run.builder --condition=None --format=none

secrets=$(gcloud secrets list --project="$project" --format='value(name.basename())')
if ! grep -Fxq "$secret" <<<"$secrets"; then
  gcloud secrets create "$secret" --replication-policy=automatic --project="$project"
fi
versions=$(gcloud secrets versions list "$secret" --project="$project" --sort-by='~createTime' \
    --filter='state=ENABLED' --limit=1 --format='value(name.basename())')
if [[ -z "$versions" ]]; then
  python3 -c 'import secrets,sys; sys.stdout.write(secrets.token_urlsafe(48))' | \
      gcloud secrets versions add "$secret" --project="$project" --data-file=- --format=none
  versions=$(gcloud secrets versions list "$secret" --project="$project" --sort-by='~createTime' \
      --filter='state=ENABLED' --limit=1 --format='value(name.basename())')
fi
[[ "$versions" =~ ^[1-9][0-9]*$ ]]
gcloud secrets add-iam-policy-binding "$secret" --project="$project" \
    --member="serviceAccount:$runtime" --role=roles/secretmanager.secretAccessor --condition=None --format=none

# Upload only the reviewed Git tree. No working-directory files or local environment are included.
src=$(mktemp -d)
git archive "$revision" | tar -x -C "$src"
cd "$src"
test -f Dockerfile && test -f .gcloudignore && test ! -e .env
gcloud run deploy "$service" --project="$project" --region="$region" --source=. \
    --build-service-account="projects/$project/serviceAccounts/$builder" --service-account="$runtime" \
    --port=8080 --cpu=1 --memory=1Gi --min=0 --max=1 --concurrency=2 --timeout=300s \
    --cpu-throttling --ingress=all --allow-unauthenticated \
    --set-env-vars="MEDRELAY_ENV=production,MEDRELAY_SIMULATION_DATE=2026-12-08,MEDRELAY_DEMO_MODE_ENABLED=true,MEDRELAY_ADMIN_MAINTENANCE_ENABLED=false,MEDRELAY_RATE_LIMIT_ENABLED=true,MEDRELAY_ML_N_JOBS=1,OMP_NUM_THREADS=1,OPENBLAS_NUM_THREADS=1,MKL_NUM_THREADS=1,NUMEXPR_NUM_THREADS=1,MALLOC_ARENA_MAX=2" \
    --set-secrets="$jwt_key=$secret:$versions" --update-labels="source-commit=$revision"

url=$(gcloud run services describe "$service" --project="$project" --region="$region" --format='value(status.url)')
[[ "$url" == https://*.run.app ]]
curl -fsS "$url/" | python3 -c 'import sys; assert "MedRelay" in sys.stdin.read()'
curl -fsS "$url/api/health" | python3 -c 'import json,sys; h=json.load(sys.stdin); assert h["ready"] is True and h["environment"]=="production" and h["gemini_enabled"] is False and h["demo_mode_enabled"] is True and h["admin_maintenance_enabled"] is False; print("Production health passed")'
printf 'Public service URL: %s\n' "$url"
