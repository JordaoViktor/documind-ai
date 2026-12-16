# ADR 0005 — Optional cloud architecture (Supabase Cloud + AWS ECS + Vercel)

Status: proposed/scaffolded (nothing provisioned)

Decision: Keep Supabase as the single managed Postgres/Auth/Storage provider in cloud
(Supabase Cloud) to preserve RLS, Storage policies and migration source of truth. Host
FastAPI API, Celery worker, outbox dispatcher and lease reconciler on AWS ECS Fargate
behind an ALB, with private subnets and ElastiCache Redis (TLS) for the broker. Host
the Next.js app on Vercel with public env vars only and strict preview guardrails.
Ollama remains an external reachable endpoint (not provisioned by Terraform); no paid
inference provider is enabled by default.

Consequences: Terraform is isolated under `infra/terraform/aws` and easy to delete;
cloud has non-zero baseline cost (NAT, ALB, Fargate, Redis) and requires explicit
approval before apply. Sensitive values are referenced through Secrets Manager for
ECS tasks; JWT verification in cloud uses JWKS rather than a shared symmetric secret.
TLS/ACM, private ingress, shared rate limiter/metrics store, dedicated DB login roles
and remote state remain hardening items before production.
