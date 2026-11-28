output "alb_dns_name" {
  value = aws_lb.api.dns_name
}

output "storage_provider" {
  value = var.use_neon_platform ? "neon" : "s3"
}

output "neon_plan" {
  value = var.use_neon_platform ? var.neon_plan : null
}

output "neon_s3_endpoint_url" {
  value = var.use_neon_platform ? var.neon_s3_endpoint_url : null
}

output "reports_bucket" {
  value = var.use_neon_platform ? var.neon_s3_bucket : aws_s3_bucket.reports[0].bucket
}

output "kms_key_arn" {
  value = aws_kms_key.reports.arn
}

output "rds_endpoint" {
  value = try(aws_db_instance.postgres[0].endpoint, "managed-via-neon-paid-platform")
}

output "redis_primary_endpoint" {
  value = aws_elasticache_replication_group.redis.primary_endpoint_address
}
