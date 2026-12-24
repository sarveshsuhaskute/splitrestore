# PUBLIC style deployment of MedRoute. Applied only to the local emulator: see provider.tf.

locals {
  app_env = {
    SR_AWS_ENDPOINT = "http://floci:4566"
    SR_LEDGER_URL   = "http://ledger:8000"
    SR_RECORDER_URL = "http://recorder:8000"
    GENERATION      = "0"
  }
}

resource "aws_dynamodb_table" "store" {
  for_each     = toset(["medroute-orders", "medroute-sensors"])
  name         = each.key
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "pk"

  attribute {
    name = "pk"
    type = "S"
  }

  server_side_encryption {
    enabled = true
  }

  tags = { project = "splitrestore" }
}

resource "aws_s3_bucket" "store" {
  for_each      = toset(["medroute-files", "medroute-backups"])
  bucket        = each.key
  force_destroy = true
  tags          = { project = "splitrestore" }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "store" {
  for_each = aws_s3_bucket.store
  bucket   = each.value.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_sqs_queue" "work" {
  name                       = "medroute-work"
  sqs_managed_sse_enabled    = true
  visibility_timeout_seconds = 60
  tags                       = { project = "splitrestore" }
}

# Least privilege: the app may use its own stores, but it may neither read nor delete backups.
data "aws_iam_policy_document" "assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

data "aws_iam_policy_document" "app" {
  statement {
    actions   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:DeleteItem", "dynamodb:Scan"]
    resources = [for t in aws_dynamodb_table.store : t.arn]
  }
  statement {
    actions   = ["s3:GetObject", "s3:PutObject"]
    resources = ["${aws_s3_bucket.store["medroute-files"].arn}/*"]
  }
  statement {
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.store["medroute-files"].arn]
  }
  statement {
    actions   = ["sqs:SendMessage", "sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes", "sqs:GetQueueUrl"]
    resources = [aws_sqs_queue.work.arn]
  }
}

resource "aws_iam_role" "app" {
  name               = "medroute-app"
  assume_role_policy = data.aws_iam_policy_document.assume.json
}

resource "aws_iam_role_policy" "app" {
  name   = "medroute-app"
  role   = aws_iam_role.app.id
  policy = data.aws_iam_policy_document.app.json
}

resource "aws_lambda_function" "app" {
  for_each         = { api = "medroute.lambda_entry.api", worker = "medroute.lambda_entry.worker" }
  function_name    = "medroute-${each.key}"
  role             = aws_iam_role.app.arn
  runtime          = "python3.12"
  architectures    = ["arm64"]
  handler          = each.value
  filename         = var.package
  source_code_hash = filebase64sha256(var.package)
  timeout          = 30
  memory_size      = 256

  environment {
    variables = local.app_env
  }

  # The recovery procedure changes GENERATION to force a clean restart.
  lifecycle {
    ignore_changes = [environment]
  }
}

resource "aws_lambda_event_source_mapping" "work" {
  event_source_arn = aws_sqs_queue.work.arn
  function_name    = aws_lambda_function.app["worker"].arn
  batch_size       = 5
}

output "functions" {
  value = [for f in aws_lambda_function.app : f.function_name]
}
