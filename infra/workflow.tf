locals {
  collectors = ["bbc", "guardian", "nyt", "ahram", "gomhuria", "youm7"]
  jobs = { for k, t in aws_ecs_task_definition.job : k => {
    Type           = "Task", Resource = "arn:aws:states:::ecs:runTask.sync", TimeoutSeconds = 1800,
    Parameters     = { Cluster = aws_ecs_cluster.main.arn, TaskDefinition = t.arn, LaunchType = "FARGATE", NetworkConfiguration = { AwsvpcConfiguration = { Subnets = local.private, SecurityGroups = [aws_security_group.sg[k == "loader" ? "loader" : "worker"].id], AssignPublicIp = "DISABLED" } } },
    ResultSelector = { "code.$" = "$.Containers[0].ExitCode" },
    Retry          = [{ ErrorEquals = ["States.TaskFailed"], IntervalSeconds = 20, MaxAttempts = 2, BackoffRate = 2 }],
    Next           = "Check"
  } if !contains(["web", "migrate"], k) }
  branch = { for k, t in local.jobs : k => { StartAt = k, States = {
    (k)   = merge(t, { Catch = [{ ErrorEquals = ["States.ALL"], Next = "Error" }] }),
    Check = { Type = "Choice", Choices = [{ Variable = "$.code", NumericEquals = 0, Next = "OK" }], Default = "Error" },
    OK    = { Type = "Pass", Result = "ok", End = true },
    Error = { Type = "Pass", Result = "failed", End = true }
  } } }
}
resource "aws_sfn_state_machine" "flow" {
  name       = local.n
  role_arn   = local.role.flow
  depends_on = [aws_iam_role_policy.flow]
  definition = jsonencode({ StartAt = "Running", TimeoutSeconds = 6400, States = {
    Running = { Type = "Task", Resource = "arn:aws:states:::aws-sdk:sfn:listExecutions", Parameters = { "StateMachineArn.$" = "$$.StateMachine.Id", StatusFilter = "RUNNING", MaxResults = 2 }, Next = "Busy" },
    Busy    = { Type = "Choice", Choices = [{ Variable = "$.Executions[1]", IsPresent = true, Next = "Overlap" }], Default = "Collect" },
    Overlap = { Type = "Fail", Error = "PreviousCycleRunning" },
    Collect = { Type = "Parallel", Branches = [for k in local.collectors : local.branch[k]], ResultPath = "$.scrapers", Next = "Enrich" },
    Enrich  = { Type = "Parallel", Branches = [local.branch.arabic, local.branch.english], ResultPath = "$.processors", Next = "Load" },
    Load    = { Type = "Parallel", Branches = [local.branch.loader], ResultPath = "$.loader", Next = "Inspect" },
    Inspect = { Type = "Choice", Choices = [{ Or = flatten([for field, n in { scrapers = 6, processors = 2, loader = 1 } : [for i in range(n) : { Variable = "$.${field}[${i}]", StringEquals = "failed" }]]), Next = "Failed" }], Default = "Done" },
    Done    = { Type = "Succeed" },
    Failed  = { Type = "Fail", Error = "IncompletePipeline" }
  } })
}
resource "aws_scheduler_schedule" "quarter_hour" {
  name                = local.n
  state               = var.stage == "active" ? "ENABLED" : "DISABLED"
  schedule_expression = "rate(15 minutes)"
  flexible_time_window { mode = "OFF" }
  target {
    arn      = aws_sfn_state_machine.flow.arn
    role_arn = local.role.scheduler
    retry_policy {
      maximum_retry_attempts       = 1
      maximum_event_age_in_seconds = 300
    }
  }
  depends_on = [aws_iam_role_policy.scheduler, aws_ecs_service.web]
}
resource "aws_sns_topic" "alerts" { name = "${local.n}-alerts" }
resource "aws_sns_topic_subscription" "operator" {
  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = var.alert_email
}
locals {
  alarms = {
    failure     = ["AWS/States", "ExecutionsFailed", "Sum", 1, { StateMachineArn = aws_sfn_state_machine.flow.arn }],
    unhealthy   = ["AWS/ApplicationELB", "UnHealthyHostCount", "Maximum", 1, { TargetGroup = aws_lb_target_group.web["dashboard"].arn_suffix, LoadBalancer = aws_lb.edge.arn_suffix }],
    errors      = ["AWS/ApplicationELB", "HTTPCode_Target_5XX_Count", "Sum", 5, { LoadBalancer = aws_lb.edge.arn_suffix }],
    connections = ["AWS/RDS", "DatabaseConnections", "Maximum", 75, { DBInstanceIdentifier = aws_db_instance.db.identifier }],
    space       = ["AWS/RDS", "FreeStorageSpace", "Minimum", 5368709120, { DBInstanceIdentifier = aws_db_instance.db.identifier }],
    stale       = ["AWS/States", "ExecutionsSucceeded", "Sum", 1, { StateMachineArn = aws_sfn_state_machine.flow.arn }]
  }
}
resource "aws_cloudwatch_metric_alarm" "alerts" {
  for_each            = local.alarms
  alarm_name          = "${local.n}-${each.key}"
  namespace           = each.value[0]
  metric_name         = each.value[1]
  statistic           = each.value[2]
  threshold           = each.value[3]
  dimensions          = each.value[4]
  period              = each.key == "stale" ? 1800 : 300
  comparison_operator = contains(["stale", "space"], each.key) ? "LessThanThreshold" : "GreaterThanOrEqualToThreshold"
  evaluation_periods  = 1
  treat_missing_data  = each.key == "stale" ? "breaching" : "notBreaching"
  alarm_actions       = [aws_sns_topic.alerts.arn]
  actions_enabled     = var.stage == "active"
}
