# MedRelay AI on Google Cloud Run

The release target is the existing project `medrelay-ai-517300` (project number `72604966350`), service `medrelay-ai`, region `asia-south1`. The production Dockerfile serves the React build and FastAPI at one HTTPS origin. It prepares the synthetic SQLite database and XGBoost model during the build. One non-root Uvicorn worker listens on port 8080. English and Latin-script Tesseract models run locally.

## Manual release

In Google Cloud Shell, clone the public repository into a fresh directory. Check out the full commit SHA from the release report, then run `bash scripts/deploy_cloud_run.sh "$release"` with that SHA stored in `release`. The script checks the project number and billing linkage and asks for explicit deployment approval before enabling APIs. Confirm with the funding administrator that the arrangement covers usage, storage and overages. The billing-enabled flag establishes only that the project is linked to a billing account.

The script archives the selected Git commit, builds its root Dockerfile with Cloud Build, and stores the image in Artifact Registry. It sets one vCPU, 1 GiB, automatic scaling from 0 to 1 instance, concurrency 2, a 300-second request timeout, public ingress and request-based billing. The application enforces JWT authentication and role checks on protected routes. Public demo mode and rate limits are enabled, maintenance is locked, Gemini is disabled, and the simulation date is 2026-12-08. Numerical thread pools remain bounded. [Google Cloud source deployments](https://docs.cloud.google.com/run/docs/deploying-source-code) · [Deployment flags](https://docs.cloud.google.com/sdk/gcloud/reference/run/deploy)

The script creates a project-specific build identity and runtime identity. It pipes a randomly generated JWT signing key directly into Secret Manager on first use, reuses an enabled version on subsequent releases, and pins that version on the revision. Only the runtime identity receives access to this secret. API activation, build minutes, stored images, secret versions and accesses, service traffic, logging and network transfer can involve costs. A one-instance maximum limits scale. Actual charges depend on usage, region and billing terms. [Runtime secrets](https://docs.cloud.google.com/run/docs/configuring/services/secrets) · [Cloud Run pricing](https://cloud.google.com/run/pricing)

## Access

| Operation | Required access |
| --- | --- |
| Source deployment | Cloud Run Source Developer and Service Usage Consumer on the project. Service Account User on the runtime and custom build identities. |
| Build | Cloud Run Builder (`roles/run.builder`) on the project for `medrelay-build`. |
| Public invocation | The deployer needs `run.services.setIamPolicy` on the service. The organization must permit public access. |
| Runtime secret | Secret Accessor on `medrelay-jwt-signing` for `medrelay-runtime`. |
| First-time provisioning | An authorized administrator enables the Run, Build, Artifact Registry, IAM and Secret Manager APIs, creates the two accounts and secret, and grants the scoped bindings. The deployment script performs these actions after approval. Binding the builder role requires permission to update project IAM. |

If a command fails, the script stops at that operation. Use the denied permission and resource in the error to have the project administrator perform the operation or grant scoped access. [Source deployment roles](https://docs.cloud.google.com/run/docs/deploying-source-code) · [Custom build identity](https://docs.cloud.google.com/run/docs/configuring/services/build-service-account) · [Public access](https://docs.cloud.google.com/run/docs/authenticating/public)

## Verification and updates

The script retrieves the service URL from Google, requests the public landing page and checks the production health response. Open the returned URL on desktop and mobile. Launch the interactive demo, visit the Command Centre, forecasts, expiry, redistribution, procurement and Copilot, and confirm that Copilot uses deterministic mode. Keep all uploads synthetic. F063 remains partial pending evaluation of human-written register photographs.

SQLite writes and demo sessions are local to the running instance. Restarts, scale-to-zero and revision changes can reset the synthetic ledger and end sessions. This storage model suits the disposable demo.

For an update, select the next verified SHA and run the same manual release against the same project, service and region. The service URL stays stable. To inspect revisions or deliberately restore traffic to a previously verified revision, use the following commands. Choose the revision from the listing before running the traffic change. Cloud Run retains existing revisions subject to its retention limits. [Traffic management and rollback](https://docs.cloud.google.com/run/docs/rollouts-rollbacks-traffic-migration)

```bash
gcloud run revisions list --service=medrelay-ai --region=asia-south1 --project=medrelay-ai-517300
read -r -p 'Verified revision to restore: ' revision
gcloud run services update-traffic medrelay-ai --to-revisions="$revision=100" \
    --region=asia-south1 --project=medrelay-ai-517300
```
