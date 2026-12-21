locals {
  principals = merge({ for name in keys(local.sizes) : name => "ecs-tasks" }, { execution = "ecs-tasks", flow = "states", scheduler = "scheduler" })
  role       = { for name in keys(local.principals) : name => contains(keys(var.roles), name) ? var.roles[name] : aws_iam_role.service[name].arn }
  bucketarn  = "arn:aws:s3:::${var.bucket}"
  prefixes   = { bbc = "raw/english/bbc", nyt = "raw/english/newyork_times", guardian = "raw/english/theguardian", ahram = "raw/arabic/ahram", gomhuria = "raw/arabic/gomhuria", youm7 = "raw/arabic/youm7", arabic = "processed/arabic", english = "processed/english", loader = "processed" }
}
resource "aws_iam_role" "service" {
  for_each           = { for k, p in local.principals : k => p if !contains(keys(var.roles), k) }
  name               = "${local.n}-${each.key}"
  assume_role_policy = jsonencode({ Version = "2012-10-17", Statement = [{ Effect = "Allow", Action = "sts:AssumeRole", Principal = { Service = "${each.value}.amazonaws.com" } }] })
}
resource "aws_iam_role_policy" "s3" {
  for_each = { for k, p in local.prefixes : k => p if !contains(keys(var.roles), k) }
  role     = aws_iam_role.service[each.key].id
  policy = jsonencode({ Version = "2012-10-17", Statement = [
    { Effect = "Allow", Action = ["s3:ListBucket"], Resource = local.bucketarn },
    { Effect = "Allow", Action = each.key == "loader" ? ["s3:GetObject"] : ["s3:GetObject", "s3:PutObject"], Resource = "${local.bucketarn}/${each.value}/*" },
    { Effect = "Allow", Action = "s3:GetObject", Resource = "${local.bucketarn}/raw/${each.key}/*" }
  ] })
}
resource "aws_iam_role_policy" "execution" {
  count = contains(keys(var.roles), "execution") ? 0 : 1
  role  = aws_iam_role.service["execution"].id
  policy = jsonencode({ Version = "2012-10-17", Statement = [
    { Effect = "Allow", Action = "ecr:GetAuthorizationToken", Resource = "*" },
    { Effect = "Allow", Action = ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:BatchCheckLayerAvailability"], Resource = "arn:aws:ecr:${var.region}:${var.account}:repository/${local.n}/*" },
    { Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"], Resource = "${aws_cloudwatch_log_group.logs.arn}:*" },
    { Effect = "Allow", Action = "secretsmanager:GetSecretValue", Resource = [var.secret_arn, aws_db_instance.db.master_user_secret[0].secret_arn] }
  ] })
}
resource "aws_iam_role_policy" "flow" {
  count = contains(keys(var.roles), "flow") ? 0 : 1
  role  = aws_iam_role.service["flow"].id
  policy = jsonencode({ Version = "2012-10-17", Statement = [
    { Effect = "Allow", Action = "ecs:RunTask", Resource = [for k, t in aws_ecs_task_definition.job : t.arn if !contains(["web", "migrate"], k)] },
    { Effect = "Allow", Action = ["ecs:StopTask", "ecs:DescribeTasks"], Resource = "arn:aws:ecs:${var.region}:${var.account}:task/${local.n}/*" },
    { Effect = "Allow", Action = "iam:PassRole", Resource = [for k, v in local.role : v if !contains(["scheduler", "flow", "web", "migrate"], k)], Condition = { StringEquals = { "iam:PassedToService" = "ecs-tasks.amazonaws.com" } } },
    { Effect = "Allow", Action = ["events:PutTargets", "events:PutRule", "events:DescribeRule"], Resource = "arn:aws:events:${var.region}:${var.account}:rule/StepFunctionsGetEventsForECSTaskRule" },
    { Effect = "Allow", Action = "states:ListExecutions", Resource = "arn:aws:states:${var.region}:${var.account}:stateMachine:${local.n}" }
  ] })
}
resource "aws_iam_role_policy" "scheduler" {
  count  = contains(keys(var.roles), "scheduler") ? 0 : 1
  role   = aws_iam_role.service["scheduler"].id
  policy = jsonencode({ Version = "2012-10-17", Statement = [{ Effect = "Allow", Action = "states:StartExecution", Resource = aws_sfn_state_machine.flow.arn }] })
}
