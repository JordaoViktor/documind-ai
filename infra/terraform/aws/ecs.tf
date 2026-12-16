locals {
  api_environment = [
    { name = "APP_ENV", value = var.environment },
    { name = "API_HOST", value = "0.0.0.0" },
    { name = "API_PORT", value = "8000" },
    { name = "WEB_ORIGIN", value = var.cors_web_origin },
    { name = "SUPABASE_URL", value = var.supabase_url },
    { name = "SUPABASE_PUBLISHABLE_KEY", value = var.supabase_publishable_key },
    { name = "SUPABASE_JWT_ISSUER", value = var.supabase_jwt_issuer },
    { name = "SUPABASE_JWKS_URL", value = var.supabase_jwks_url },
    { name = "LLM_PROVIDER", value = "ollama" },
    { name = "OLLAMA_BASE_URL", value = var.ollama_base_url },
    { name = "OLLAMA_MODEL", value = var.ollama_model },
    { name = "EMBEDDING_PROVIDER", value = "sentence_transformers" },
    { name = "EMBEDDING_MODEL", value = var.embedding_model },
    { name = "EMBEDDING_DIMENSION", value = "384" },
    { name = "EMBEDDING_REVISION", value = "main" },
    { name = "RETRIEVAL_MIN_SIMILARITY", value = "0.79" },
    { name = "RATE_LIMIT_ENABLED", value = "true" },
    { name = "METRICS_ENABLED", value = "true" },
    { name = "ALLOW_PAID_PROVIDERS", value = "false" },
    { name = "LOG_LEVEL", value = "INFO" },
  ]

  worker_environment = [
    { name = "APP_ENV", value = var.environment },
    { name = "SUPABASE_URL", value = var.supabase_url },
    { name = "SUPABASE_PUBLISHABLE_KEY", value = var.supabase_publishable_key },
    { name = "REDIS_URL", value = local.redis_url },
    { name = "EMBEDDING_PROVIDER", value = "sentence_transformers" },
    { name = "EMBEDDING_MODEL", value = var.embedding_model },
    { name = "EMBEDDING_DIMENSION", value = "384" },
    { name = "EMBEDDING_REVISION", value = "main" },
    { name = "ALLOW_PAID_PROVIDERS", value = "false" },
    { name = "LOG_LEVEL", value = "INFO" },
  ]

  dispatcher_environment = [
    { name = "APP_ENV", value = var.environment },
    { name = "REDIS_URL", value = local.redis_url },
    { name = "LOG_LEVEL", value = "INFO" },
  ]

  reconciler_environment = [
    { name = "APP_ENV", value = var.environment },
    { name = "LOG_LEVEL", value = "INFO" },
  ]
}

resource "aws_ecs_cluster" "main" {
  name = local.name

  setting {
    name  = "containerInsights"
    value = "enabled"
  }

  tags = { Name = local.name }
}

resource "aws_cloudwatch_log_group" "api" {
  name              = "/ecs/${local.name}/api"
  retention_in_days = var.log_retention_days
}

resource "aws_cloudwatch_log_group" "worker" {
  name              = "/ecs/${local.name}/worker"
  retention_in_days = var.log_retention_days
}

resource "aws_cloudwatch_log_group" "dispatcher" {
  name              = "/ecs/${local.name}/dispatcher"
  retention_in_days = var.log_retention_days
}

resource "aws_cloudwatch_log_group" "reconciler" {
  name              = "/ecs/${local.name}/reconciler"
  retention_in_days = var.log_retention_days
}

data "aws_iam_policy_document" "ecs_assume" {
  statement {
    effect = "Allow"
    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
    actions = ["sts:AssumeRole"]
  }
}

resource "aws_iam_role" "task_execution" {
  name               = "${local.name}-task-execution"
  assume_role_policy = data.aws_iam_policy_document.ecs_assume.json
}

resource "aws_iam_role_policy_attachment" "task_execution" {
  role       = aws_iam_role.task_execution.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

resource "aws_iam_role_policy" "task_execution_secrets" {
  name = "${local.name}-read-secrets"
  role = aws_iam_role.task_execution.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["secretsmanager:GetSecretValue"]
        Resource = [for secret in aws_secretsmanager_secret.app : secret.arn]
      }
    ]
  })
}

resource "aws_iam_role" "task" {
  name               = "${local.name}-task"
  assume_role_policy = data.aws_iam_policy_document.ecs_assume.json
}

resource "aws_lb" "api" {
  name               = "${local.name}-api"
  internal           = false
  load_balancer_type = "application"
  security_groups    = [aws_security_group.alb.id]
  subnets            = aws_subnet.public[*].id
}

resource "aws_lb_target_group" "api" {
  name        = "${local.name}-api"
  port        = 8000
  protocol    = "HTTP"
  target_type = "ip"
  vpc_id      = aws_vpc.main.id

  health_check {
    enabled             = true
    path                = "/health/live"
    protocol            = "HTTP"
    matcher             = "200"
    interval            = 30
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }

  deregistration_delay = 30
}

resource "aws_lb_listener" "http" {
  load_balancer_arn = aws_lb.api.arn
  port              = 80
  protocol          = "HTTP"

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.api.arn
  }
}

resource "aws_ecs_task_definition" "api" {
  family                   = "${local.name}-api"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = tostring(var.api_cpu)
  memory                   = tostring(var.api_memory)
  execution_role_arn       = aws_iam_role.task_execution.arn
  task_role_arn            = aws_iam_role.task.arn

  container_definitions = jsonencode([
    {
      name         = "api"
      image        = var.api_image
      essential    = true
      portMappings = [{ containerPort = 8000, protocol = "tcp" }]
      environment  = local.api_environment
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.api.name
          "awslogs-region"        = var.aws_region
          "awslogs-stream-prefix" = "api"
        }
      }
    }
  ])
}

resource "aws_ecs_service" "api" {
  name            = "${local.name}-api"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.api.arn
  desired_count   = var.api_desired_count
  launch_type     = "FARGATE"

  network_configuration {
    subnets          = aws_subnet.private[*].id
    security_groups  = [aws_security_group.api.id]
    assign_public_ip = false
  }

  load_balancer {
    target_group_arn = aws_lb_target_group.api.arn
    container_name   = "api"
    container_port   = 8000
  }

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  depends_on = [aws_lb_listener.http]
}

resource "aws_ecs_task_definition" "worker" {
  family                   = "${local.name}-worker"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = tostring(var.worker_cpu)
  memory                   = tostring(var.worker_memory)
  execution_role_arn       = aws_iam_role.task_execution.arn
  task_role_arn            = aws_iam_role.task.arn

  container_definitions = jsonencode([
    {
      name        = "worker"
      image       = var.api_image
      essential   = true
      command     = ["celery", "-A", "documind.workers.celery_app", "worker", "--pool=solo", "--concurrency=1", "-Q", "documind"]
      environment = local.worker_environment
      secrets = [
        { name = "SUPABASE_SERVICE_ROLE_KEY", valueFrom = aws_secretsmanager_secret.app["supabase_service_role"].arn },
        { name = "WORKER_DATABASE_URL", valueFrom = aws_secretsmanager_secret.app["worker_database_url"].arn },
      ]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.worker.name
          "awslogs-region"        = var.aws_region
          "awslogs-stream-prefix" = "worker"
        }
      }
    }
  ])
}

resource "aws_ecs_service" "worker" {
  name            = "${local.name}-worker"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.worker.arn
  desired_count   = var.worker_desired_count
  launch_type     = "FARGATE"

  network_configuration {
    subnets          = aws_subnet.private[*].id
    security_groups  = [aws_security_group.api.id]
    assign_public_ip = false
  }

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }
}

resource "aws_ecs_task_definition" "dispatcher" {
  family                   = "${local.name}-dispatcher"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = "256"
  memory                   = "512"
  execution_role_arn       = aws_iam_role.task_execution.arn
  task_role_arn            = aws_iam_role.task.arn

  container_definitions = jsonencode([
    {
      name        = "dispatcher"
      image       = var.api_image
      essential   = true
      command     = ["python", "-m", "documind.workers.dispatcher"]
      environment = local.dispatcher_environment
      secrets = [
        { name = "DISPATCHER_DATABASE_URL", valueFrom = aws_secretsmanager_secret.app["dispatcher_database_url"].arn },
      ]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.dispatcher.name
          "awslogs-region"        = var.aws_region
          "awslogs-stream-prefix" = "dispatcher"
        }
      }
    }
  ])
}

resource "aws_ecs_service" "dispatcher" {
  name            = "${local.name}-dispatcher"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.dispatcher.arn
  desired_count   = var.dispatcher_desired_count
  launch_type     = "FARGATE"

  network_configuration {
    subnets          = aws_subnet.private[*].id
    security_groups  = [aws_security_group.api.id]
    assign_public_ip = false
  }

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }
}

resource "aws_ecs_task_definition" "reconciler" {
  family                   = "${local.name}-reconciler"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = "256"
  memory                   = "512"
  execution_role_arn       = aws_iam_role.task_execution.arn
  task_role_arn            = aws_iam_role.task.arn

  container_definitions = jsonencode([
    {
      name        = "reconciler"
      image       = var.api_image
      essential   = true
      command     = ["python", "-m", "documind.workers.reconciler"]
      environment = local.reconciler_environment
      secrets = [
        { name = "DISPATCHER_DATABASE_URL", valueFrom = aws_secretsmanager_secret.app["dispatcher_database_url"].arn },
      ]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.reconciler.name
          "awslogs-region"        = var.aws_region
          "awslogs-stream-prefix" = "reconciler"
        }
      }
    }
  ])
}

resource "aws_ecs_service" "reconciler" {
  name            = "${local.name}-reconciler"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.reconciler.arn
  desired_count   = var.reconciler_desired_count
  launch_type     = "FARGATE"

  network_configuration {
    subnets          = aws_subnet.private[*].id
    security_groups  = [aws_security_group.api.id]
    assign_public_ip = false
  }

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }
}
