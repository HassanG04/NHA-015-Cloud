mock_provider "aws" {
  mock_data "aws_availability_zones" {
    defaults = { names = ["us-east-1a", "us-east-1b"] }
  }
}
variables {
  account         = "123456789012"
  domain          = "news.example.com"
  zone_id         = "Z0123456789ABC"
  certificate_arn = "arn:aws:acm:us-east-1:123456789012:certificate/00000000-0000-0000-0000-000000000001"
  secret_arn      = "arn:aws:secretsmanager:us-east-1:123456789012:secret:lab-AbC123"
  bucket          = "mock-news-test"
  alert_email     = "test@example.com"
  images          = { for n in ["web", "bbc", "guardian", "nyt", "ahram", "gomhuria", "youm7", "english", "arabic", "loader"] : n => "123456789012.dkr.ecr.us-east-1.amazonaws.com/test@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa" }
}
run "safe_setup" {
  command = plan
  assert {
    condition     = aws_scheduler_schedule.quarter_hour.state == "DISABLED" && aws_ecs_service.web.desired_count == 0
    error_message = "Migrate before serving."
  }
}
run "active" {
  command = plan
  variables { stage = "active" }
  assert {
    condition     = length(aws_subnet.net) == 6 && length(aws_nat_gateway.nat) == 2 && aws_db_instance.db.multi_az && !aws_db_instance.db.publicly_accessible
    error_message = "Two zones with private DB required."
  }
  assert {
    condition     = aws_appautoscaling_target.web[0].min_capacity == 2 && aws_ecs_service.web.desired_count == 2 && !aws_ecs_service.web.network_configuration[0].assign_public_ip && aws_scheduler_schedule.quarter_hour.state == "ENABLED"
    error_message = "Expected private scalable dashboard and active pipeline."
  }
}
