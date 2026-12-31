# 카페24에서 산 도메인을 이 영역으로 위임한다. 출력값 name_servers 4개를 카페24에 네임서버로 입력한다.
resource "aws_route53_zone" "main" {
  name    = var.domain
  comment = "Dugout"
}

resource "aws_acm_certificate" "site" {
  count                     = var.connect_domain ? 1 : 0
  provider                  = aws.use1
  domain_name               = var.domain
  subject_alternative_names = ["www.${var.domain}"]
  validation_method         = "DNS"
  lifecycle { create_before_destroy = true }
}

resource "aws_route53_record" "cert" {
  for_each = var.connect_domain ? toset([var.domain, "www.${var.domain}"]) : toset([])

  zone_id = aws_route53_zone.main.zone_id
  name    = one([for o in aws_acm_certificate.site[0].domain_validation_options : o.resource_record_name if o.domain_name == each.key])
  type    = one([for o in aws_acm_certificate.site[0].domain_validation_options : o.resource_record_type if o.domain_name == each.key])
  records = [one([for o in aws_acm_certificate.site[0].domain_validation_options : o.resource_record_value if o.domain_name == each.key])]
  ttl     = 300
}

resource "aws_acm_certificate_validation" "site" {
  count                   = var.connect_domain ? 1 : 0
  provider                = aws.use1
  certificate_arn         = aws_acm_certificate.site[0].arn
  validation_record_fqdns = [for r in aws_route53_record.cert : r.fqdn]
}

resource "aws_route53_record" "site" {
  for_each = var.connect_domain ? { for p in setproduct([var.domain, "www.${var.domain}"], ["A", "AAAA"]) : "${p[0]} ${p[1]}" => p } : {}

  zone_id = aws_route53_zone.main.zone_id
  name    = each.value[0]
  type    = each.value[1]
  alias {
    name                   = aws_cloudfront_distribution.site.domain_name
    zone_id                = aws_cloudfront_distribution.site.hosted_zone_id
    evaluate_target_health = false
  }
}
