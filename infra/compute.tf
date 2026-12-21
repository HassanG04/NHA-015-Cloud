resource "aws_ecs_cluster" "main" { name = local.n }
resource "aws_cloudwatch_log_group" "logs" {
  name              = "/ecs/${local.n}"
  retention_in_days = 14
}
locals {
  sizes = { bbc = [512, 1024], nyt = [512, 1024], guardian = [512, 1024], ahram = [1024, 2048], gomhuria = [1024, 2048], youm7 = [1024, 2048], arabic = [1024, 2048], english = [2048, 8192], loader = [1024, 2048], web = [512, 1024], migrate = [256, 512] }
  api   = { nyt = ["NYT_API_KEY"], guardian = ["GUARDIAN_API_KEY"], arabic = ["GEMINI_API_KEY"], migrate = ["READER_PASSWORD", "WRITER_PASSWORD"] }
  db    = { RDS_HOST = aws_db_instance.db.address, RDS_DB = "mokhber" }
  web   = { PUBLIC_ORIGIN = "https://${var.domain}", ALB_ARN = aws_lb.edge.arn, CLIENT_ID = aws_cognito_user_pool_client.client.id, ISSUER = "https://${aws_cognito_user_pool.readers.endpoint}", EXPORT_SOURCES = join(",", var.approved_sources) }
  env   = { for k, v in local.sizes : k => merge({ AWS_BUCKET_NAME = var.bucket }, contains(["web", "migrate", "loader"], k) ? local.db : {}, k == "web" ? local.web : {}, { RDS_USER = k == "web" ? "reader" : "writer" }) }
  secrets = { for k, v in local.sizes : k => concat(
    [for key in lookup(local.api, k, []) : { name = key, valueFrom = "${var.secret_arn}:${key}::" }],
  contains(["web", "loader", "migrate"], k) ? [{ name = "RDS_PASSWORD", valueFrom = k == "migrate" ? "${aws_db_instance.db.master_user_secret[0].secret_arn}:password::" : "${var.secret_arn}:${k == "web" ? "READER" : "WRITER"}_PASSWORD::" }] : []) }
}
resource "aws_ecs_task_definition" "job" {
  for_each                 = local.sizes
  family                   = "${local.n}-${each.key}"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = each.value[0]
  memory                   = each.value[1]
  execution_role_arn       = local.role["execution"]
  task_role_arn            = local.role[each.key]
  container_definitions = jsonencode([for container in(each.key == "web" ? ["web", "exports"] : [each.key]) : merge({
    name             = container
    image            = var.images[each.key == "migrate" ? "web" : each.key]
    essential        = true
    environment      = [for key, value in local.env[each.key] : { name = key, value = value }]
    secrets          = local.secrets[each.key]
    logConfiguration = { logDriver = "awslogs", options = { "awslogs-region" = var.region, "awslogs-group" = aws_cloudwatch_log_group.logs.name, "awslogs-stream-prefix" = each.key } }
    portMappings     = each.key == "web" ? [{ containerPort = container == "web" ? 8501 : 8080, protocol = "tcp" }] : []
  }, container == "exports" ? { command = ["gunicorn", "--bind", "0.0.0.0:8080", "--threads", "4", "exports_api:application"] } : {}, container == "migrate" ? { command = ["python", "migrate.py"] } : {})])
}
resource "aws_ecs_service" "web" {
  name                              = "${local.n}-web"
  cluster                           = aws_ecs_cluster.main.id
  task_definition                   = aws_ecs_task_definition.job["web"].arn
  desired_count                     = var.stage == "setup" ? 0 : 2
  launch_type                       = "FARGATE"
  wait_for_steady_state             = true
  health_check_grace_period_seconds = 90
  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }
  network_configuration {
    subnets          = local.private
    security_groups  = [aws_security_group.sg["web"].id]
    assign_public_ip = false
  }
  dynamic "load_balancer" {
    for_each = aws_lb_target_group.web
    content {
      target_group_arn = load_balancer.value.arn
      container_name   = load_balancer.key == "dashboard" ? "web" : "exports"
      container_port   = load_balancer.value.port
    }
  }
  depends_on = [aws_lb_listener_rule.exports, aws_route.private, aws_route.public]
}
resource "aws_appautoscaling_target" "web" {
  count              = var.stage == "setup" ? 0 : 1
  max_capacity       = 6
  min_capacity       = 2
  resource_id        = "service/${aws_ecs_cluster.main.name}/${aws_ecs_service.web.name}"
  scalable_dimension = "ecs:service:DesiredCount"
  service_namespace  = "ecs"
}
resource "aws_appautoscaling_policy" "cpu" {
  count              = length(aws_appautoscaling_target.web)
  name               = "${local.n}-cpu"
  policy_type        = "TargetTrackingScaling"
  resource_id        = aws_appautoscaling_target.web[0].resource_id
  scalable_dimension = aws_appautoscaling_target.web[0].scalable_dimension
  service_namespace  = "ecs"
  target_tracking_scaling_policy_configuration {
    target_value       = 60
    scale_in_cooldown  = 300
    scale_out_cooldown = 60
    predefined_metric_specification { predefined_metric_type = "ECSServiceAverageCPUUtilization" }
  }
}
output "runtime" {
  value = { cluster = aws_ecs_cluster.main.arn, subnets = local.private, sg = aws_security_group.sg["loader"].id, migrate = aws_ecs_task_definition.job["migrate"].arn, loader = aws_ecs_task_definition.job["loader"].arn, url = "https://${var.domain}", machine = aws_sfn_state_machine.flow.arn, service = aws_ecs_service.web.name, db = aws_db_instance.db.identifier }
}
