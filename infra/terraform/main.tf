terraform {
  required_version = ">= 1.7.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.70"
    }
  }
}

# DPDP Act 2023: Strict India Data Residency (Mumbai ap-south-1)
provider "aws" {
  region = var.aws_region
  default_tags {
    tags = {
      Project        = "MediLink"
      Environment    = var.environment
      DataResidency  = "India-DPDP-2023"
      ManagedBy      = "Terraform"
    }
  }
}

data "aws_availability_zones" "available" {
  state = "available"
}

resource "aws_vpc" "medilink" {
  cidr_block           = var.vpc_cidr
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = { Name = "medilink-${var.environment}-vpc" }
}

resource "aws_internet_gateway" "igw" {
  vpc_id = aws_vpc.medilink.id
}

resource "aws_subnet" "public" {
  count                   = 2
  vpc_id                  = aws_vpc.medilink.id
  cidr_block              = cidrsubnet(var.vpc_cidr, 4, count.index)
  availability_zone       = data.aws_availability_zones.available.names[count.index]
  map_public_ip_on_launch = true
  tags                    = { Name = "medilink-public-${count.index}" }
}

resource "aws_subnet" "private" {
  count             = 2
  vpc_id            = aws_vpc.medilink.id
  cidr_block        = cidrsubnet(var.vpc_cidr, 4, count.index + 4)
  availability_zone = data.aws_availability_zones.available.names[count.index]
  tags              = { Name = "medilink-private-${count.index}" }
}

# KMS Customer Managed Key (automatic annual rotation, India ap-south-1)
resource "aws_kms_key" "reports" {
  description             = "MediLink envelope key & encryption-at-rest CMK (ap-south-1)"
  deletion_window_in_days = 30
  enable_key_rotation     = true
}

resource "aws_kms_alias" "reports" {
  name          = "alias/medilink-${var.environment}-reports"
  target_key_id = aws_kms_key.reports.key_id
}

# Encrypted AWS S3 Fallback Bucket in ap-south-1 (only when use_neon_platform = false)
resource "aws_s3_bucket" "reports" {
  count  = var.use_neon_platform ? 0 : 1
  bucket = "medilink-reports-${var.environment}-${var.aws_region}"
}

resource "aws_s3_bucket_versioning" "reports" {
  count  = var.use_neon_platform ? 0 : 1
  bucket = aws_s3_bucket.reports[0].id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "reports" {
  count  = var.use_neon_platform ? 0 : 1
  bucket = aws_s3_bucket.reports[0].id
  rule {
    apply_server_side_encryption_by_default {
      kms_master_key_id = aws_kms_key.reports.arn
      sse_algorithm     = "aws:kms"
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_public_access_block" "reports" {
  count                   = var.use_neon_platform ? 0 : 1
  bucket                  = aws_s3_bucket.reports[0].id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# Secrets Manager (Neon DATABASE_URL, Neon nak_/nsk_ Object Storage keys, Keycloak, ABDM, Besu)
resource "aws_secretsmanager_secret" "app" {
  name                    = "medilink/${var.environment}/app-secrets"
  kms_key_id              = aws_kms_key.reports.arn
  recovery_window_in_days = 30
}

# Security Groups
resource "aws_security_group" "alb" {
  name   = "medilink-${var.environment}-alb-sg"
  vpc_id = aws_vpc.medilink.id

  ingress {
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_security_group" "ecs" {
  name   = "medilink-${var.environment}-ecs-sg"
  vpc_id = aws_vpc.medilink.id

  ingress {
    from_port       = 8000
    to_port         = 8000
    protocol        = "tcp"
    security_groups = [aws_security_group.alb.id]
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_security_group" "data" {
  name   = "medilink-${var.environment}-data-sg"
  vpc_id = aws_vpc.medilink.id

  ingress {
    from_port       = 5432
    to_port         = 5432
    protocol        = "tcp"
    security_groups = [aws_security_group.ecs.id]
  }

  ingress {
    from_port       = 6379
    to_port         = 6379
    protocol        = "tcp"
    security_groups = [aws_security_group.ecs.id]
  }
}

# Optional AWS RDS PostgreSQL 16 (disabled by default in favor of Paid Neon Launch/Scale)
resource "aws_db_subnet_group" "postgres" {
  count      = var.use_neon_platform ? 0 : 1
  name       = "medilink-${var.environment}-pg-subnets"
  subnet_ids = aws_subnet.private[*].id
}

resource "aws_db_instance" "postgres" {
  count                       = var.use_neon_platform ? 0 : 1
  identifier                  = "medilink-${var.environment}-postgis"
  engine                      = "postgres"
  engine_version              = "16.4"
  instance_class              = var.db_instance_class
  allocated_storage           = 100
  max_allocated_storage       = 500
  storage_encrypted           = true
  kms_key_id                  = aws_kms_key.reports.arn
  db_name                     = "medilink"
  username                    = var.db_username
  manage_master_user_password = true
  multi_az                    = true
  publicly_accessible         = false
  db_subnet_group_name        = aws_db_subnet_group.postgres[0].name
  vpc_security_group_ids      = [aws_security_group.data.id]
  backup_retention_period     = 14
  deletion_protection         = var.environment == "production"
}

# ElastiCache Redis 7 (TLS in-transit + at-rest KMS encryption)
resource "aws_elasticache_subnet_group" "redis" {
  name       = "medilink-${var.environment}-redis-subnets"
  subnet_ids = aws_subnet.private[*].id
}

resource "aws_elasticache_replication_group" "redis" {
  replication_group_id       = "medilink-${var.environment}-redis"
  description                = "MediLink Celery broker, pubsub, and rate-limiter"
  engine                     = "redis"
  engine_version             = "7.1"
  node_type                  = var.redis_node_type
  num_cache_clusters         = 2
  automatic_failover_enabled = true
  at_rest_encryption_enabled = true
  transit_encryption_enabled = true
  kms_key_id                 = aws_kms_key.reports.arn
  subnet_group_name          = aws_elasticache_subnet_group.redis.name
  security_group_ids         = [aws_security_group.data.id]
}

# ECS Fargate Cluster & Service
resource "aws_ecs_cluster" "main" {
  name = "medilink-${var.environment}-cluster"
  setting {
    name  = "containerInsights"
    value = "enabled"
  }
}

resource "aws_cloudwatch_log_group" "api" {
  name              = "/ecs/medilink-${var.environment}-api"
  retention_in_days = 90
  kms_key_id        = aws_kms_key.reports.arn
}

resource "aws_iam_role" "ecs_task_execution" {
  name = "medilink-${var.environment}-ecs-exec"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action    = "sts:AssumeRole"
      Effect    = "Allow"
      Principal = { Service = "ecs-tasks.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "ecs_exec_policy" {
  role       = aws_iam_role.ecs_task_execution.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

resource "aws_iam_role_policy" "ecs_exec_secrets" {
  name = "medilink-${var.environment}-exec-secrets"
  role = aws_iam_role.ecs_task_execution.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["secretsmanager:GetSecretValue", "kms:Decrypt"]
      Resource = [aws_secretsmanager_secret.app.arn, aws_kms_key.reports.arn]
    }]
  })
}

resource "aws_iam_role" "ecs_task" {
  name = "medilink-${var.environment}-ecs-task"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action    = "sts:AssumeRole"
      Effect    = "Allow"
      Principal = { Service = "ecs-tasks.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "ecs_task_kms_secrets" {
  name = "medilink-${var.environment}-kms-secrets"
  role = aws_iam_role.ecs_task.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["kms:GenerateDataKey", "kms:Decrypt", "kms:DescribeKey"]
        Resource = aws_kms_key.reports.arn
      },
      {
        Effect   = "Allow"
        Action   = ["secretsmanager:GetSecretValue"]
        Resource = aws_secretsmanager_secret.app.arn
      }
    ]
  })
}

resource "aws_ecs_task_definition" "api" {
  family                   = "medilink-${var.environment}-api"
  network_mode             = "awsvpc"
  requires_compatibilities = ["FARGATE"]
  cpu                      = "1024"
  memory                   = "2048"
  execution_role_arn       = aws_iam_role.ecs_task_execution.arn
  task_role_arn            = aws_iam_role.ecs_task.arn

  container_definitions = jsonencode([{
    name      = "medilink-api"
    image     = var.api_image
    essential = true
    portMappings = [{
      containerPort = 8000
      protocol      = "tcp"
    }]
    environment = [
      { name = "APP_ENV", value = var.environment },
      { name = "DATA_RESIDENCY_REGION", value = var.aws_region },
      { name = "AWS_REGION", value = var.aws_region },
      { name = "STORAGE_PROVIDER", value = var.use_neon_platform ? "neon" : "s3" },
      { name = "NEON_PLAN", value = var.neon_plan },
      { name = "ALLOW_NEON_SINGAPORE_RESIDENCY", value = tostring(var.use_neon_platform) },
      { name = "AWS_ENDPOINT_URL_S3", value = var.use_neon_platform ? var.neon_s3_endpoint_url : "" },
      { name = "NEON_OBJECT_STORAGE_BUCKET", value = var.neon_s3_bucket },
      { name = "NEON_OBJECT_STORAGE_REGION", value = var.neon_object_storage_region },
      { name = "AWS_S3_BUCKET", value = var.use_neon_platform ? var.neon_s3_bucket : aws_s3_bucket.reports[0].bucket },
      { name = "AWS_KMS_KEY_ID", value = aws_kms_alias.reports.name },
      { name = "AWS_SECRETS_MANAGER_SECRET_ID", value = aws_secretsmanager_secret.app.name }
    ]
    secrets = [
      { name = "DATABASE_URL", valueFrom = "${aws_secretsmanager_secret.app.arn}:DATABASE_URL::" },
      { name = "NEON_ACCESS_KEY_ID", valueFrom = "${aws_secretsmanager_secret.app.arn}:NEON_ACCESS_KEY_ID::" },
      { name = "NEON_SECRET_ACCESS_KEY", valueFrom = "${aws_secretsmanager_secret.app.arn}:NEON_SECRET_ACCESS_KEY::" }
    ]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.api.name
        "awslogs-region"        = var.aws_region
        "awslogs-stream-prefix" = "api"
      }
    }
  }])
}

resource "aws_lb" "api" {
  name               = "medilink-${var.environment}-alb"
  internal           = false
  load_balancer_type = "application"
  security_groups    = [aws_security_group.alb.id]
  subnets            = aws_subnet.public[*].id
}

resource "aws_lb_target_group" "api" {
  name        = "medilink-${var.environment}-tg"
  port        = 8000
  protocol    = "HTTP"
  target_type = "ip"
  vpc_id      = aws_vpc.medilink.id

  health_check {
    path                = "/health"
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }
}

resource "aws_ecs_service" "api" {
  name            = "medilink-${var.environment}-api"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.api.arn
  desired_count   = var.ecs_desired_count
  launch_type     = "FARGATE"

  network_configuration {
    subnets          = aws_subnet.private[*].id
    security_groups  = [aws_security_group.ecs.id]
    assign_public_ip = false
  }

  load_balancer {
    target_group_arn = aws_lb_target_group.api.arn
    container_name   = "medilink-api"
    container_port   = 8000
  }
}
