variable "project_name" {
  description = "Short lowercase project identifier used in resource names."
  type        = string
  default     = "documind"
  validation {
    condition     = can(regex("^[a-z0-9-]+$", var.project_name)) && length(var.project_name) <= 24
    error_message = "project_name must be lowercase alphanumeric/hyphen and <= 24 chars."
  }
}

variable "environment" {
  description = "Deployment environment name."
  type        = string
  default     = "staging"
  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be dev, staging or prod."
  }
}

variable "aws_region" {
  description = "AWS region for the optional API/worker runtime."
  type        = string
  default     = "us-east-1"
}

variable "vpc_cidr" {
  description = "CIDR block for the dedicated VPC."
  type        = string
  default     = "10.20.0.0/16"
}

variable "allowed_ingress_cidrs" {
  description = "CIDRs allowed to reach the public HTTP listener. Restrict before production."
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

variable "api_image" {
  description = "Container image URI for API/worker/dispatcher/reconciler (ECR). Build with INSTALL_ML=true for sentence-transformers."
  type        = string
}

variable "api_cpu" {
  description = "Fargate CPU units for the API task."
  type        = number
  default     = 512
}

variable "api_memory" {
  description = "Fargate memory (MiB) for the API task."
  type        = number
  default     = 1024
}

variable "worker_cpu" {
  description = "Fargate CPU units for the ingestion worker (embedding model memory needs)."
  type        = number
  default     = 1024
}

variable "worker_memory" {
  description = "Fargate memory (MiB) for the ingestion worker."
  type        = number
  default     = 2048
}

variable "api_desired_count" {
  description = "Desired API task count."
  type        = number
  default     = 1
  validation {
    condition     = var.api_desired_count >= 0 && var.api_desired_count <= 10
    error_message = "api_desired_count must be between 0 and 10."
  }
}

variable "worker_desired_count" {
  description = "Desired ingestion worker count."
  type        = number
  default     = 1
  validation {
    condition     = var.worker_desired_count >= 0 && var.worker_desired_count <= 10
    error_message = "worker_desired_count must be between 0 and 10."
  }
}

variable "dispatcher_desired_count" {
  description = "Desired outbox dispatcher count."
  type        = number
  default     = 1
  validation {
    condition     = var.dispatcher_desired_count >= 0 && var.dispatcher_desired_count <= 5
    error_message = "dispatcher_desired_count must be between 0 and 5."
  }
}

variable "reconciler_desired_count" {
  description = "Desired stale-lease reconciler count."
  type        = number
  default     = 1
  validation {
    condition     = var.reconciler_desired_count >= 0 && var.reconciler_desired_count <= 5
    error_message = "reconciler_desired_count must be between 0 and 5."
  }
}

variable "redis_node_type" {
  description = "ElastiCache Redis node type."
  type        = string
  default     = "cache.t4g.micro"
}

variable "log_retention_days" {
  description = "CloudWatch log retention in days."
  type        = number
  default     = 14
  validation {
    condition     = contains([1, 3, 5, 7, 14, 30, 60, 90, 120, 150, 180, 365], var.log_retention_days)
    error_message = "log_retention_days must be a supported CloudWatch retention value."
  }
}

variable "supabase_url" {
  description = "Supabase Cloud project URL (managed Postgres/Auth/Storage)."
  type        = string
}

variable "supabase_publishable_key" {
  description = "Supabase publishable/anon key (public)."
  type        = string
}

variable "supabase_jwt_issuer" {
  description = "Expected JWT issuer, e.g. https://<project>.supabase.co/auth/v1."
  type        = string
}

variable "supabase_jwks_url" {
  description = "JWKS URL for asymmetric Supabase Cloud JWT verification."
  type        = string
}

variable "supabase_service_role_key" {
  description = "Supabase service role key (server/worker only; never expose to web)."
  type        = string
  sensitive   = true
}

variable "worker_database_url" {
  description = "Worker Postgres connection URL (Supabase Cloud; least-privilege role recommended)."
  type        = string
  sensitive   = true
}

variable "dispatcher_database_url" {
  description = "Dispatcher/reconciler Postgres connection URL."
  type        = string
  sensitive   = true
}

variable "ollama_base_url" {
  description = "Reachable Ollama endpoint for API generation (external to this scaffold)."
  type        = string
  default     = "http://ollama.internal:11434"
}

variable "ollama_model" {
  description = "Ollama model name."
  type        = string
  default     = "qwen3:4b"
}

variable "embedding_model" {
  description = "Sentence Transformers embedding model."
  type        = string
  default     = "intfloat/multilingual-e5-small"
}

variable "cors_web_origin" {
  description = "Exact web origin allowed by FastAPI CORS (Vercel production or preview origin)."
  type        = string
}

variable "tags" {
  description = "Additional tags merged into default tags."
  type        = map(string)
  default     = {}
}
