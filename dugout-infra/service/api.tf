resource "random_password" "origin" {
  length  = 40
  special = false
}

# 방문 경로 화면을 여는 키. 링크는 terraform output -raw visits_url 로 본다
resource "random_password" "stats" {
  length  = 32
  special = false
}

resource "aws_dynamodb_table" "main" {
  name         = local.name
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "pk"

  attribute {
    name = "pk"
    type = "S"
  }

  ttl {
    attribute_name = "ttl"
    enabled        = true
  }
}

# 값은 테라폼 밖에서 넣는다. 형식은 {"id": "...", "secret": "..."}
resource "aws_ssm_parameter" "naver" {
  name  = "/${local.name}/naver"
  type  = "SecureString"
  value = "unset"
  lifecycle { ignore_changes = [value] }
}

data "archive_file" "api" {
  type        = "zip"
  source_dir  = "${path.module}/../lambda"
  output_path = "${path.module}/.build/api.zip"
  excludes    = ["tests/**", "**/__pycache__/**", ".pytest_cache/**"]
}

data "aws_iam_policy_document" "assume_lambda" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "api" {
  name               = "${local.name}-api"
  assume_role_policy = data.aws_iam_policy_document.assume_lambda.json
}

locals {
  models = compact([var.model_id, var.fallback_model_id])
}

data "aws_iam_policy_document" "api" {
  statement {
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.api.arn}:*"]
  }
  statement {
    actions   = ["dynamodb:GetItem", "dynamodb:BatchGetItem", "dynamodb:PutItem", "dynamodb:UpdateItem"]
    resources = [aws_dynamodb_table.main.arn]
  }
  statement {
    actions   = ["ssm:GetParameter"]
    resources = [aws_ssm_parameter.naver.arn]
  }
  # global 프로필은 여러 리전의 같은 모델로 보내므로 프로필과 모델을 둘 다 허용해야 한다
  statement {
    actions = ["bedrock:InvokeModel"]
    resources = flatten([for m in local.models : [
      "arn:aws:bedrock:ap-northeast-2:${data.aws_caller_identity.me.account_id}:inference-profile/${m}",
      "arn:aws:bedrock:*::foundation-model/${replace(m, "/^(global|apac)\\./", "")}",
      "arn:aws:bedrock:::foundation-model/${replace(m, "/^(global|apac)\\./", "")}",
    ]])
  }
}

resource "aws_iam_role_policy" "api" {
  role   = aws_iam_role.api.id
  policy = data.aws_iam_policy_document.api.json
}

resource "aws_cloudwatch_log_group" "api" {
  name              = "/aws/lambda/${local.name}-api"
  retention_in_days = 14
}

resource "aws_lambda_function" "api" {
  function_name    = "${local.name}-api"
  role             = aws_iam_role.api.arn
  runtime          = "python3.13"
  architectures    = ["arm64"]
  handler          = "app.handler.handler"
  filename         = data.archive_file.api.output_path
  source_code_hash = data.archive_file.api.output_base64sha256
  memory_size      = 512
  timeout          = 29

  environment {
    variables = {
      TABLE_NAME        = aws_dynamodb_table.main.name
      MODEL_ID          = var.model_id
      FALLBACK_MODEL_ID = var.fallback_model_id
      CAP_CHAT          = var.daily_caps.chat
      CAP_RECOMMEND     = var.daily_caps.recommend
      CAP_REPORT        = var.daily_caps.report
      NAVER_PARAM       = aws_ssm_parameter.naver.name
      ORIGIN_SECRET     = random_password.origin.result
      STATS_KEY         = random_password.stats.result
    }
  }

  depends_on = [aws_cloudwatch_log_group.api, aws_iam_role_policy.api]
}

resource "aws_apigatewayv2_api" "api" {
  name          = "${local.name}-api"
  protocol_type = "HTTP"
}

resource "aws_apigatewayv2_integration" "api" {
  api_id                 = aws_apigatewayv2_api.api.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.api.invoke_arn
  payload_format_version = "2.0"
}

locals {
  ai_routes = [
    "POST /api/v1/chat",
    "POST /api/v1/fanexperience/match-team",
    "POST /api/v1/reports/{kind}/{id}",
  ]
  light_routes = [
    "GET /api/v1/news",
    "POST /api/v1/visits",
    "GET /api/v1/visits/today",
    "GET /api/v1/visits/stats",
  ]
}

resource "aws_apigatewayv2_route" "api" {
  for_each  = toset(concat(local.ai_routes, local.light_routes))
  api_id    = aws_apigatewayv2_api.api.id
  route_key = each.key
  target    = "integrations/${aws_apigatewayv2_integration.api.id}"
}

resource "aws_apigatewayv2_stage" "api" {
  api_id      = aws_apigatewayv2_api.api.id
  name        = "$default"
  auto_deploy = true

  default_route_settings {
    throttling_rate_limit  = 10
    throttling_burst_limit = 20
  }

  # AI를 부르는 경로는 더 좁게 막는다
  dynamic "route_settings" {
    for_each = toset(local.ai_routes)
    content {
      route_key              = route_settings.value
      throttling_rate_limit  = 1
      throttling_burst_limit = 5
    }
  }

  depends_on = [aws_apigatewayv2_route.api]
}

resource "aws_lambda_permission" "api" {
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.api.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.api.execution_arn}/*/*"
}
