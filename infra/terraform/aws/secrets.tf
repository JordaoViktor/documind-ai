locals {
  secret_prefix = "/${var.project_name}/${var.environment}"

  secret_values = {
    worker_database_url     = { name = "worker-database-url", value = var.worker_database_url }
    dispatcher_database_url = { name = "dispatcher-database-url", value = var.dispatcher_database_url }
    supabase_service_role   = { name = "supabase-service-role-key", value = var.supabase_service_role_key }
  }
}

resource "aws_secretsmanager_secret" "app" {
  for_each = local.secret_values

  name                    = "${local.secret_prefix}/${each.value.name}"
  recovery_window_in_days = 7
}

resource "aws_secretsmanager_secret_version" "app" {
  for_each = local.secret_values

  secret_id     = aws_secretsmanager_secret.app[each.key].id
  secret_string = each.value.value
}
