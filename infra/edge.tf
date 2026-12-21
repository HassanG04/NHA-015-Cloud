resource "aws_lb" "edge" {
  name                       = local.n
  subnets                    = local.public
  security_groups            = [aws_security_group.sg["edge"].id]
  idle_timeout               = 300
  drop_invalid_header_fields = true
  depends_on                 = [aws_internet_gateway.igw]
}
resource "aws_route53_record" "web" {
  zone_id = var.zone_id
  name    = var.domain
  type    = "A"
  alias {
    name                   = aws_lb.edge.dns_name
    zone_id                = aws_lb.edge.zone_id
    evaluate_target_health = true
  }
}
resource "aws_lb_target_group" "web" {
  for_each             = { dashboard = 8501, exports = 8080 }
  name                 = "${local.n}-${each.key}"
  target_type          = "ip"
  vpc_id               = aws_vpc.main.id
  port                 = each.value
  protocol             = "HTTP"
  deregistration_delay = 30
  health_check {
    path              = each.key == "dashboard" ? "/_stcore/health" : "/health"
    healthy_threshold = 2
    interval          = 20
  }
  stickiness {
    type            = "lb_cookie"
    enabled         = true
    cookie_duration = 3600
  }
}
resource "aws_cognito_user_pool" "readers" {
  name                     = local.n
  username_attributes      = ["email"]
  auto_verified_attributes = ["email"]
  verification_message_template { default_email_option = "CONFIRM_WITH_CODE" }
}
resource "aws_cognito_user_pool_domain" "auth" {
  domain       = "${local.n}-${var.account}"
  user_pool_id = aws_cognito_user_pool.readers.id
}
resource "aws_cognito_user_pool_client" "client" {
  name                                 = local.n
  user_pool_id                         = aws_cognito_user_pool.readers.id
  generate_secret                      = true
  supported_identity_providers         = ["COGNITO"]
  allowed_oauth_flows_user_pool_client = true
  allowed_oauth_flows                  = ["code"]
  allowed_oauth_scopes                 = ["openid", "email"]
  callback_urls                        = ["https://${var.domain}/oauth2/idpresponse"]
}
resource "aws_lb_listener" "redirect" {
  load_balancer_arn = aws_lb.edge.arn
  port              = 80
  protocol          = "HTTP"
  default_action {
    type = "redirect"
    redirect {
      port        = "443"
      protocol    = "HTTPS"
      status_code = "HTTP_301"
    }
  }
}
resource "aws_lb_listener" "tls" {
  load_balancer_arn = aws_lb.edge.arn
  port              = 443
  protocol          = "HTTPS"
  certificate_arn   = var.certificate_arn
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.web["dashboard"].arn
  }
}
resource "aws_lb_listener_rule" "exports" {
  listener_arn = aws_lb_listener.tls.arn
  priority     = 10
  condition {
    path_pattern { values = ["/exports", "/exports/*"] }
  }
  action {
    type  = "authenticate-cognito"
    order = 1
    authenticate_cognito {
      user_pool_arn       = aws_cognito_user_pool.readers.arn
      user_pool_client_id = aws_cognito_user_pool_client.client.id
      user_pool_domain    = aws_cognito_user_pool_domain.auth.domain
      scope               = "openid email"
    }
  }
  action {
    type             = "forward"
    order            = 2
    target_group_arn = aws_lb_target_group.web["exports"].arn
  }
}
