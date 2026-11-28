output "alb_dns_name" {
  value = aws_lb.api.dns_name
}

output "s3_reports_bucket" {
  value = aws_s3_bucket.reports.bucket
}

output "kms_key_arn" {
  value = aws_kms_key.reports.arn
}

output "rds_endpoint" {
  value = aws_db_instance.postgres.endpoint
}

output "redis_primary_endpoint" {
  value = aws_elasticache_replication_group.redis.primary_endpoint_address
}
