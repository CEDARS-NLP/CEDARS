# Automatic deploy to cedars-dev (JFrog + TFC)

Mirrors CTDataHub's `deploy.yml`: test, build to JFrog, set TFC variables, auto-apply, wait.

## Scope
- Target: existing TFC workspace `APM0004784-aws-research-us-east-1-ctdatahubpoc` (org `mskcc`).
- Registry: `mskcc.jfrog.io`, repos `cedars-docker-dev-local` (push) and `cedars-docker-dev-virtual` (Docker Hub proxy for base images).
- Images: `cedars-backend` (also runs the arq worker) and `cedars-frontend`, linux/amd64, tagged `<sha>` and `latest`.
- Out of scope: TEST/PROD promotion, removing the ECR repos (follow-up once a JFrog deploy is green).

## Workflow `.github/workflows/deploy.yml`
- Triggers: push to `main` / `feature/v2-platform` (path-filtered to backend, frontend, infra, workflow), `workflow_dispatch`.
- Jobs: `setup` (tag = SHA) -> `test` (reuse `ci.yml` through `workflow_call`) -> `build` (matrix, JFrog login, buildx push) -> `deploy` (GitHub environment `dev`).
- `deploy` tars `infra/cedars-v2` (excluding state and tfvars), creates a TFC configuration version, uploads it, patches `backend_image`, `frontend_image`, `jfrog_cd_user`, `jfrog_cd_token` (sensitive), creates an auto-apply run, polls to `applied` or `planned_and_finished`.
- Concurrency group per ref, no cancel-in-progress.
- Secrets: `JF_USER`, `JF_ACCESS_TOKEN`, `TF_API_TOKEN`.

## Terraform (`infra/cedars-v2`)
- Replace `backend_image_tag` / `frontend_image_tag` with `backend_image` / `frontend_image` (full URIs).
- Add `jfrog_cd_user`, `jfrog_cd_token` (sensitive), a Secrets Manager secret holding `{username,password}`, `repositoryCredentials` on every container definition, and `secretsmanager:GetSecretValue` for it on the execution role.
- ECR repos stay for now (unused by the tasks).

## Repo
- Add `MSK-Staging/CEDARS` as a remote. No push without the user's go-ahead.

## Verification
- `terraform validate`, `actionlint` on the workflow, `control-cedars infra validate` and `parity check`.
- A dry run is a real deploy, so the first run is the user's call.
