variable "account" { type = string }
variable "region" {
  default = "us-east-1"
}
variable "name" {
  default = "mokhber-lab"
  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{2,18}$", var.name))
    error_message = "Use a short lower-case environment name."
  }
}
variable "production" { default = false }
variable "domain" { type = string }
variable "zone_id" { type = string }
variable "certificate_arn" { type = string }
variable "secret_arn" { type = string }
variable "bucket" { type = string }
variable "images" {
  type = map(string)
  validation {
    condition     = alltrue([for image in values(var.images) : can(regex("@sha256:[a-f0-9]{64}$", image))])
    error_message = "Supply ECR image digests."
  }
}
variable "approved_sources" {
  type    = list(string)
  default = []
}
variable "roles" {
  type    = map(string)
  default = {}
}
variable "stage" {
  default = "setup"
  validation {
    condition     = contains(["setup", "ready", "active"], var.stage)
    error_message = "Use setup, ready or active."
  }
}
variable "alert_email" { type = string }
provider "aws" {
  region              = var.region
  allowed_account_ids = [var.account]
  default_tags {
    tags = { Project = "Mokhber", Environment = var.name }
  }
}
data "aws_availability_zones" "available" { state = "available" }
locals {
  n       = var.name
  azs     = slice(data.aws_availability_zones.available.names, 0, 2)
  tiers   = merge([for tier, offset in { public = 0, task = 10, db = 20 } : { for i, az in local.azs : "${tier}${i}" => { az = az, index = i, tier = tier, num = offset + i } }]...)
  public  = [for i in [0, 1] : aws_subnet.net["public${i}"].id]
  private = [for i in [0, 1] : aws_subnet.net["task${i}"].id]
}
resource "aws_vpc" "main" {
  cidr_block           = "10.20.0.0/16"
  enable_dns_hostnames = true
}
resource "aws_subnet" "net" {
  for_each          = local.tiers
  vpc_id            = aws_vpc.main.id
  availability_zone = each.value.az
  cidr_block        = cidrsubnet(aws_vpc.main.cidr_block, 8, each.value.num)
  tags              = { Name = "${local.n}-${each.key}" }
}
resource "aws_internet_gateway" "igw" { vpc_id = aws_vpc.main.id }
resource "aws_eip" "nat" {
  count  = 2
  domain = "vpc"
}
resource "aws_nat_gateway" "nat" {
  count         = 2
  allocation_id = aws_eip.nat[count.index].id
  subnet_id     = local.public[count.index]
  depends_on    = [aws_internet_gateway.igw]
}
resource "aws_route_table" "rt" {
  for_each = local.tiers
  vpc_id   = aws_vpc.main.id
}
resource "aws_route_table_association" "net" {
  for_each       = local.tiers
  subnet_id      = aws_subnet.net[each.key].id
  route_table_id = aws_route_table.rt[each.key].id
}
resource "aws_route" "public" {
  count                  = 2
  route_table_id         = aws_route_table.rt["public${count.index}"].id
  destination_cidr_block = "0.0.0.0/0"
  gateway_id             = aws_internet_gateway.igw.id
}
resource "aws_route" "private" {
  count                  = 2
  route_table_id         = aws_route_table.rt["task${count.index}"].id
  destination_cidr_block = "0.0.0.0/0"
  nat_gateway_id         = aws_nat_gateway.nat[count.index].id
}
resource "aws_vpc_endpoint" "s3" {
  vpc_id          = aws_vpc.main.id
  service_name    = "com.amazonaws.${var.region}.s3"
  route_table_ids = [for i in [0, 1] : aws_route_table.rt["task${i}"].id]
}
resource "aws_security_group" "sg" {
  for_each = toset(["edge", "web", "worker", "loader", "database"])
  name     = "${local.n}-${each.key}"
  vpc_id   = aws_vpc.main.id
}
resource "aws_vpc_security_group_ingress_rule" "internet" {
  for_each          = toset(["80", "443"])
  security_group_id = aws_security_group.sg["edge"].id
  cidr_ipv4         = "0.0.0.0/0"
  from_port         = tonumber(each.key)
  to_port           = tonumber(each.key)
  ip_protocol       = "tcp"
}
locals {
  links = { dashboard = ["edge", "web", 8501], export = ["edge", "web", 8080], query = ["web", "database", 5432], insert = ["loader", "database", 5432] }
}
resource "aws_vpc_security_group_ingress_rule" "link" {
  for_each                     = local.links
  security_group_id            = aws_security_group.sg[each.value[1]].id
  referenced_security_group_id = aws_security_group.sg[each.value[0]].id
  from_port                    = each.value[2]
  to_port                      = each.value[2]
  ip_protocol                  = "tcp"
}
resource "aws_vpc_security_group_egress_rule" "link" {
  for_each                     = local.links
  security_group_id            = aws_security_group.sg[each.value[0]].id
  referenced_security_group_id = aws_security_group.sg[each.value[1]].id
  from_port                    = each.value[2]
  to_port                      = each.value[2]
  ip_protocol                  = "tcp"
}
resource "aws_vpc_security_group_egress_rule" "https" {
  for_each          = toset(["edge", "web", "worker", "loader"])
  security_group_id = aws_security_group.sg[each.key].id
  cidr_ipv4         = "0.0.0.0/0"
  from_port         = 443
  to_port           = 443
  ip_protocol       = "tcp"
}
resource "aws_db_subnet_group" "db" {
  name       = local.n
  subnet_ids = [for i in [0, 1] : aws_subnet.net["db${i}"].id]
}
resource "aws_db_instance" "db" {
  identifier                  = local.n
  engine                      = "postgres"
  engine_version              = "16"
  instance_class              = "db.t4g.medium"
  db_name                     = "mokhber"
  username                    = "dbadmin"
  manage_master_user_password = true
  storage_encrypted           = true
  storage_type                = "gp3"
  allocated_storage           = 50
  backup_retention_period     = var.production ? 14 : 1
  deletion_protection         = var.production
  skip_final_snapshot         = !var.production
  final_snapshot_identifier   = "${local.n}-final"
  multi_az                    = true
  publicly_accessible         = false
  db_subnet_group_name        = aws_db_subnet_group.db.name
  vpc_security_group_ids      = [aws_security_group.sg["database"].id]
}
