# Optional AWS scaffold (not provisioned by default)

This directory defines an **optional staging cloud runtime** for the DocuMind AI API,
worker, dispatcher and reconciler on AWS ECS Fargate, plus ElastiCache Redis and an
ALB. It does **not** create Supabase resources: the app remains anchored on Supabase
(Auth + PostgreSQL/pgvector + private Storage), consistent with ADR 0002. Ollama is
an external reachable endpoint (not provisioned here; no paid inference is enabled).
The Next.js frontend is intended for Vercel (see `docs/runbooks/cloud-deploy.md`).

Nothing is applied automatically. Run `terraform plan` first and review cost/security.

## What it creates
- Dedicated VPC (2 AZs, public ALB subnets, private task/Redis subnets, one NAT EIP/gateway)
- ECR repository (`documind-<env>-api`) with scan-on-push and 10-image lifecycle
- ECS Fargate cluster, services and task definitions for `api`, `worker`, `dispatcher`, `reconciler`
- ALB HTTP :80 → API :8000 (add ACM/HTTPS before production)
- ElastiCache Redis 7.1 single node, TLS in transit + at-rest encryption, private SG
- Secrets Manager entries for worker/dispatcher DB URLs and Supabase service role key
- CloudWatch log groups with 14-day default retention
- Least-privilege ECS execution role (only listed secrets) and empty task role

## Variables / secrets
Copy `terraform.tfvars.example` to `terraform.tfvars` (gitignored) or pass `TF_VAR_*`
from CI/secret storage. Required: `api_image`, Supabase URL/publishable key/JWKS
issuer/JWKS URL, `cors_web_origin`, and the three sensitive secrets
(`supabase_service_role_key`, `worker_database_url`, `dispatcher_database_url`).
Sensitive values are stored in Terraform state even when marked sensitive: use a
remote encrypted backend (`backend.tf.example`) with restricted access and do not
commit state/tfvars. Prefer dedicated least-privilege Supabase DB roles for
worker/dispatcher. Do not pass a symmetric JWT secret in cloud; configure JWKS.

Build the image with ML extras for real embeddings:
`docker build --build-arg INSTALL_ML=true -f apps/api/Dockerfile -t <ecr>/documind-staging-api:<sha> .`
then push by immutable digest and set `api_image` to that digest. Without
`INSTALL_ML=true` the API/worker lack sentence-transformers and should only be used
for fake-provider CI.

## Rough monthly cost (us-east-1, verify current AWS pricing)
- NAT Gateway + EIP + data: ~$33+
- ALB: ~$18+ (LCU varies)
- Fargate api 0.5 vCPU/1 GiB + worker 1 vCPU/2 GiB + dispatcher/reconciler small: ~$50-90
- ElastiCache cache.t4g.micro single: ~$12-15
- ECR/CloudWatch/Secrets Manager: a few dollars at low volume
- Supabase Cloud project and Vercel plan are separate (free/paid tiers vary)
Total baseline is materially non-zero; this is why nothing is provisioned by default.

## Guardrails
- TLS/ACM on ALB is not configured here; restrict `allowed_ingress_cidrs` or terminate
  TLS before exposing to real users.
- Supabase Cloud migrations must be applied separately (`supabase link` + `supabase db
  push`) after reviewing; run `CREATE EXTENSION IF NOT EXISTS vector` is already in the
  migration.
- TODO hardening: private ALB/VPN, WAF, shared Redis auth token, dedicated DB login
  roles, remote state with locking, image signing, multi-AZ Redis.
- Teardown: `terraform destroy` (review state/secrets retention first).
