variable "domain" {
  type    = string
  default = "dugout27.cloud"
}

variable "connect_domain" {
  description = "false면 CloudFront 임시 주소로만 열린다. 확인이 끝나면 true로 바꿔 도메인을 연결한다."
  type        = bool
  default     = false
}

variable "alert_email" {
  description = "예산 알림을 받을 메일. terraform.tfvars에만 적고 커밋하지 않는다."
  type        = string
}

variable "monthly_budget_usd" {
  type    = number
  default = 5
}

variable "model_id" {
  description = "Haiku 5.5(global.anthropic.claude-haiku-5-5)는 이 계정에서 AWS 영업팀 승인이 있어야 열린다. 열리면 이 값만 바꾼다."
  type        = string
  default     = "global.amazon.nova-2-lite-v1:0"
}

variable "fallback_model_id" {
  description = "앞 모델이 막히면 쓰는 모델. 빈 값이면 넘어가지 않는다."
  type        = string
  default     = ""
}

variable "daily_caps" {
  description = "기능별 하루 AI 호출 한도"
  type        = object({ chat = number, recommend = number, report = number })
  default     = { chat = 200, recommend = 50, report = 50 }
}
