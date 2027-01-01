output "url" {
  value = var.connect_domain ? "https://${var.domain}" : "https://${aws_cloudfront_distribution.site.domain_name}"
}

output "visits_url" {
  description = "방문 경로를 보는 나만의 링크. 이 주소를 아는 사람은 누구나 볼 수 있다"
  value       = "${var.connect_domain ? "https://${var.domain}" : "https://${aws_cloudfront_distribution.site.domain_name}"}/#visits=${random_password.stats.result}"
  sensitive   = true
}

output "site_bucket" {
  value = aws_s3_bucket.site.bucket
}

output "distribution_id" {
  value = aws_cloudfront_distribution.site.id
}

output "naver_parameter" {
  value = aws_ssm_parameter.naver.name
}

output "name_servers" {
  description = "카페24 도메인 설정에 입력할 네임서버"
  value       = aws_route53_zone.main.name_servers
}
