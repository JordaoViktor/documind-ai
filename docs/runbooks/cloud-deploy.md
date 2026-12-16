# Cloud deployment runbook (optional — guarded, nothing provisioned by default)

> **Study-only guardrail:** this repo does not include any deploy/apply automation.
> CI only validates Terraform (`fmt`, `init -backend=false`, `validate`) without
> cloud credentials and builds Docker images locally without pushing. Do **not** run
> `terraform apply`, create cloud accounts/resources, or connect a paid Vercel/AWS/
> Supabase Cloud project unless you explicitly decide to pay. Keep everything local
> for study.

Prerequisites require explicit owner approval and accounts: Supabase Cloud project
(paid/free tier per provider), AWS account with credentials/OIDC, Vercel account.
No cloud resource is created by the repo, CI, or Terraform without running commands
manually. Do not put secrets in git, Vercel public env, or Terraform tfvars committed.

## 1. Supabase Cloud (Postgres + Auth + Storage)
1. Create a Supabase Cloud project (region close to users). Record project ref.
2. Apply migrations from `supabase/migrations` after review:
   `supabase link --project-ref <ref>` then `supabase db push` (approval required).
3. Configure Auth Site URL/Redirect URLs for the Vercel production and preview origins.
4. Storage bucket `documents` and its private policies are created by migration; keep
   it private. Do not expose service role key to the browser.
5. Auth tokens in hosted Supabase use asymmetric signing: set
   `SUPABASE_JWT_ISSUER=https://<ref>.supabase.co/auth/v1` and
   `SUPABASE_JWKS_URL=.../.well-known/jwks.json`; leave `SUPABASE_JWT_SECRET` empty.
6. DB access: create dedicated least-privilege roles for worker/dispatcher if possible
   and set `WORKER_DATABASE_URL` / `DISPATCHER_DATABASE_URL` accordingly (ssl mode
   require). Never reuse the postgres superuser for app tasks if avoidable.

## 2. AWS runtime (Terraform scaffold in `infra/terraform/aws`)
1. Review `infra/terraform/aws/README.md`, cost notes and `terraform.tfvars.example`.
2. Prefer remote encrypted state (`backend.tf.example`) and pass secrets via
   `TF_VAR_*`/secret manager, never commit `terraform.tfvars`/state.
3. `terraform init` (with backend), `terraform plan` — review every change and cost.
   Apply only after explicit approval.
4. Build and push API image with ML extras:
   `docker build --build-arg INSTALL_ML=true -f apps/api/Dockerfile -t <ecr>/documind-staging-api:<sha> .`
   Authenticate to ECR, push, and set `api_image` to the immutable digest.
5. Ensure `OLLAMA_BASE_URL` points to a reachable Ollama/approved server; no paid
   inference provider is configured by default.
6. Configure ALB TLS/ACM and restrict ingress before real users; scaffold ships HTTP
   only for validation.
7. Run a staging smoke (`/health/ready`, upload synthetic PDF, ask question) and
   verify logs/metrics. Roll back by redeploying previous task definition/image.

## 3. Vercel frontend previews
1. Import repo in Vercel; set root directory `apps/web` (pnpm workspace detected) or
   configure monorepo build with `pnpm --filter @documind/web build`. Add `vercel.json`
   only if needed; Next.js is auto-detected.
2. Environment variables (per Preview/Production scope):
   - public only: `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY`,
     `NEXT_PUBLIC_API_URL`
   - never in Vercel: service role key, worker/dispatcher DB URLs, JWT secret, Ollama
     internal credentials.
3. Preview guardrails:
   - Point Preview `NEXT_PUBLIC_API_URL` to a staging API, never production unless
     intentionally testing; use a separate Supabase staging project/branch where
     possible so previews cannot mutate production data.
   - Set staging API `WEB_ORIGIN` to the exact preview origin (Vercel preview URLs
     vary by branch; configure per environment or use a fixed staging alias). CORS is
     an allowlist and does not accept wildcards.
   - Enable Vercel Deployment Protection/Preview Authentication for private previews.
   - Only promote to production after CI is green and explicit human approval.
4. Rollback: Vercel instant rollback to prior deployment; rotate keys if leaked.
5. If demoing offline, keep the local path (Supabase local/Ollama) instead of cloud.

## Teardown
- `terraform destroy` after reviewing resources (Secrets Manager has a 7-day recovery
  window; ALB/NAT/ElastiCache/Fargate stop billing once destroyed).
- Remove Vercel project/envs and Supabase Cloud project only when data retention is
  not needed. Local `.env` stays ignored.
