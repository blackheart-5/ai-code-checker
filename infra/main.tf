terraform {
  required_version = ">= 1.11"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.75"
    }
  }
  # the bucket's name is given to "terraform init", because it contains the account number
  backend "s3" {
    key          = "checker.tfstate"
    region       = "us-east-2"
    use_lockfile = true # stops two runs from changing things at once
    encrypt      = true
  }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = { project = local.name }
  }
}

locals {
  name = "ai-code-checker"
}
