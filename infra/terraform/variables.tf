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
  default = "production"
}

variable "use_neon_platform" {
  type        = bool
  description = "Use paid Neon Postgres + Neon Object Storage instead of AWS RDS + AWS S3"
  default     = true
}

variable "neon_plan" {
  type        = string
  description = "Paid Neon plan tier only (no free tier; scale-to-zero disabled)"
  default     = "scale"

  validation {
    condition     = contains(["launch", "scale"], var.neon_plan)
    error_message = "Production requires a paid Neon plan ('launch' or 'scale'); free tier is disallowed."
  }
}

variable "neon_object_storage_region" {
  type        = string
  description = "Neon Object Storage region (ap-southeast-1 is closest supported Neon region to India)"
  default     = "ap-southeast-1"

  validation {
    condition     = contains(["ap-southeast-1"], var.neon_object_storage_region)
    error_message = "Neon Object Storage must be provisioned in ap-southeast-1 for low-latency encrypted ciphertext storage near India."
  }
}

variable "neon_s3_endpoint_url" {
  type        = string
  description = "Neon branch-scoped S3 endpoint URL (AWS_ENDPOINT_URL_S3)"
  default     = "https://br-prod-main.storage.c-1.ap-southeast-1.aws.neon.tech"
}

variable "neon_s3_bucket" {
  type        = string
  description = "Neon Object Storage bucket name for AES-256-GCM encrypted report ciphertexts"
  default     = "medilink-reports-neon-ap-southeast-1"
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
