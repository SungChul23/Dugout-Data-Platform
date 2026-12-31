terraform {
  required_version = ">= 1.11"

  required_providers {
    aws     = { source = "hashicorp/aws", version = "~> 6.0" }
    random  = { source = "hashicorp/random", version = "~> 3.6" }
    archive = { source = "hashicorp/archive", version = "~> 2.6" }
  }

  # 버킷 이름은 bootstrap 결과로 넣는다: terraform init -backend-config=backend.hcl
  backend "s3" {
    key          = "service/terraform.tfstate"
    region       = "ap-northeast-2"
    use_lockfile = true
    encrypt      = true
  }
}

provider "aws" {
  region = "ap-northeast-2"
  default_tags { tags = local.tags }
}

# CloudFront에 붙는 인증서, WAF, 요금제는 버지니아 북부에만 만들 수 있다
provider "aws" {
  alias  = "use1"
  region = "us-east-1"
  default_tags { tags = local.tags }
}

locals {
  name = "dugout"
  tags = { Project = "dugout", ManagedBy = "terraform" }
}

data "aws_caller_identity" "me" {}
