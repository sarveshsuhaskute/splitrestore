terraform {
  required_version = "~> 1.13"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "6.75.0"
    }
  }
}

variable "endpoint" {
  description = "Address of the local emulator"
  type        = string
  default     = "http://floci:4566"

  validation {
    condition     = can(regex("^http://(floci|localhost|127\\.0\\.0\\.1):[0-9]+$", var.endpoint))
    error_message = "This configuration may only be applied to the local emulator."
  }
}

variable "package" {
  description = "Path of the Lambda zip file"
  type        = string
  default     = "/work/build/medroute.zip"
}

provider "aws" {
  region                      = "us-east-1"
  access_key                  = "test" # dummy values: the emulator has no accounts
  secret_key                  = "test"
  skip_credentials_validation = true
  skip_metadata_api_check     = true
  skip_requesting_account_id  = true
  s3_use_path_style           = true

  endpoints {
    dynamodb = var.endpoint
    iam      = var.endpoint
    lambda   = var.endpoint
    s3       = var.endpoint
    sqs      = var.endpoint
    sts      = var.endpoint
  }
}
