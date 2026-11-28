variable "aws_region" {
  type        = string
  description = "AWS region pinned to India for DPDP Act 2023 compliance"
  default     = "ap-south-1"

  validation {
    condition     = contains(["ap-south-1", "ap-south-2"], var.aws_region)
    error_message = "DPDP Act 2023 requires deployment strictly inside India (ap-south-1 or ap-south-2)."
  }
}

variable "environment" {
  type    = string
  default = "staging"
}

variable "vpc_cidr" {
  type    = string
  default = "10.20.0.0/16"
}

variable "db_instance_class" {
  type    = string
  default = "db.t4g.medium"
}

variable "db_username" {
  type    = string
  default = "medilink_admin"
}

variable "redis_node_type" {
  type    = string
  default = "cache.t4g.small"
}

variable "api_image" {
  type        = string
  description = "ECR image URI for MediLink FastAPI container"
  default     = "000000000000.dkr.ecr.ap-south-1.amazonaws.com/medilink-api:latest"
}

variable "ecs_desired_count" {
  type    = number
  default = 2
}
