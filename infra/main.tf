terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  backend "s3" {
    key          = "state/housing.tfstate"
    use_lockfile = true
    encrypt      = true
  }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      project = "housing"
    }
  }
}

data "aws_caller_identity" "current" {}

data "aws_partition" "current" {}

locals {
  function_name = "housing-ask"
  key_param     = "/housing-search/openai-key"
  salt_param    = "/housing-search/salt"
  account_id    = data.aws_caller_identity.current.account_id
  partition     = data.aws_partition.current.partition
  parameter_arn = "arn:${local.partition}:ssm:${var.region}:${local.account_id}:parameter"
  csp           = "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
  api_domain    = trimsuffix(trimprefix(aws_lambda_function_url.ask.function_url, "https://"), "/")

  caching_disabled  = "4135ea2d-6df8-44a3-9df3-4b5a84be39ad"
  caching_optimized = "658327ea-f89d-4fab-a63d-7e88639e58f6"
}

resource "aws_s3_bucket" "site" {
  # checkov:skip=CKV_AWS_18:Access logs would record every visit with its address, and the only visitor record is a hashed address in the counter table, kept about two days.
  # checkov:skip=CKV_AWS_21:The page files are rebuilt from git on every deploy, so old versions add cost and no recovery.
  # checkov:skip=CKV_AWS_144:One Region is enough for files that a deploy rebuilds in a minute.
  # checkov:skip=CKV_AWS_145:The S3 managed key protects public page files. A customer key adds a monthly fee and protects nothing private.
  # checkov:skip=CKV2_AWS_61:The bucket holds a few files that are replaced on each deploy. There is nothing to expire.
  # checkov:skip=CKV2_AWS_62:Nothing listens for events from this bucket.
  bucket_prefix = "housing-site-"
}

resource "aws_s3_bucket_public_access_block" "site" {
  bucket                  = aws_s3_bucket.site.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "site" {
  bucket = aws_s3_bucket.site.id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "site" {
  bucket = aws_s3_bucket.site.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

data "aws_iam_policy_document" "site_bucket" {
  statement {
    sid       = "ReadFromThisDistributionOnly"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.site.arn}/*"]

    principals {
      type        = "Service"
      identifiers = ["cloudfront.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "AWS:SourceArn"
      values   = [aws_cloudfront_distribution.site.arn]
    }
  }

  statement {
    sid       = "RefuseUnencryptedTransport"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.site.arn, "${aws_s3_bucket.site.arn}/*"]

    principals {
      type        = "AWS"
      identifiers = ["*"]
    }

    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "site" {
  bucket = aws_s3_bucket.site.id
  policy = data.aws_iam_policy_document.site_bucket.json

  depends_on = [aws_s3_bucket_public_access_block.site]
}

resource "aws_dynamodb_table" "limits" {
  # checkov:skip=CKV_AWS_28:The table holds day counters that expire after two days. A restore point protects nothing worth restoring.
  # checkov:skip=CKV2_AWS_16:Capacity is fixed at 5 and 5 on purpose, so the table cannot scale itself into a bill.
  # checkov:skip=CKV_AWS_119:Encrypted with the AWS owned key. The table holds hashed counters, and a customer key adds a monthly fee.
  name           = "housing-limits"
  billing_mode   = "PROVISIONED"
  read_capacity  = 5
  write_capacity = 5
  hash_key       = "pk"

  attribute {
    name = "pk"
    type = "S"
  }

  ttl {
    attribute_name = "expires"
    enabled        = true
  }
}

resource "aws_cloudwatch_log_group" "ask" {
  # checkov:skip=CKV_AWS_158:The log holds one JSON line per request with a status and a time. It holds no question text, so a customer key adds a fee and protects nothing.
  # checkov:skip=CKV_AWS_338:Logs are kept 14 days, and a year would hold more request lines than anyone reads.
  name              = "/aws/lambda/${local.function_name}"
  retention_in_days = 14
}

data "aws_iam_policy_document" "lambda_trust" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

data "aws_iam_policy_document" "runtime" {
  statement {
    sid       = "ReadTheTwoSettings"
    actions   = ["ssm:GetParameter"]
    resources = ["${local.parameter_arn}${local.key_param}", "${local.parameter_arn}${local.salt_param}"]
  }

  statement {
    sid       = "CountQuestions"
    actions   = ["dynamodb:UpdateItem"]
    resources = [aws_dynamodb_table.limits.arn]
  }

  statement {
    sid       = "WriteOwnLog"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.ask.arn}:*"]
  }
}

resource "aws_iam_role" "runtime" {
  name                 = "housing-ask-runtime"
  assume_role_policy   = data.aws_iam_policy_document.lambda_trust.json
  permissions_boundary = "arn:${local.partition}:iam::${local.account_id}:policy/housing-boundary"
}

resource "aws_iam_role_policy" "runtime" {
  name   = "housing-ask-runtime"
  role   = aws_iam_role.runtime.id
  policy = data.aws_iam_policy_document.runtime.json
}

resource "aws_lambda_function" "ask" {
  # checkov:skip=CKV_AWS_50:Tracing adds a per-request fee, and the one JSON log line already records each request.
  # checkov:skip=CKV_AWS_115:A new account may allow no reserved concurrency. The daily counter inside the function caps the work.
  # checkov:skip=CKV_AWS_116:Only a signed web request starts the function. Nothing starts it asynchronously, so no failed event is ever left to catch.
  # checkov:skip=CKV_AWS_117:A private network needs a NAT gateway that costs more than the page, and the function reaches only AWS and the model API.
  # checkov:skip=CKV_AWS_173:The settings hold only the names of the two secrets, never their values.
  # checkov:skip=CKV_AWS_272:Code signing needs a signing profile and a pipeline that this single-function page does not have.
  function_name    = local.function_name
  role             = aws_iam_role.runtime.arn
  runtime          = "python3.13"
  architectures    = ["arm64"]
  handler          = "housing_search.web.handler"
  memory_size      = 512
  timeout          = 30
  filename         = var.package_path
  source_code_hash = filebase64sha256(var.package_path)

  environment {
    variables = {
      HOUSING_SEARCH_DATA = "/var/task"
      TABLE               = aws_dynamodb_table.limits.name
      OPENAI_KEY_PARAM    = local.key_param
      SALT_PARAM          = local.salt_param
      DAILY_LIMIT         = tostring(var.daily_limit)
    }
  }

  logging_config {
    log_format            = "JSON"
    system_log_level      = "WARN"
    application_log_level = "INFO"
    log_group             = aws_cloudwatch_log_group.ask.name
  }

  depends_on = [aws_cloudwatch_log_group.ask, aws_iam_role_policy.runtime]
}

resource "aws_lambda_function_url" "ask" {
  function_name      = aws_lambda_function.ask.function_name
  authorization_type = "AWS_IAM"
}

resource "aws_cloudfront_origin_access_control" "site" {
  name                              = "housing-site"
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

resource "aws_cloudfront_origin_access_control" "api" {
  name                              = "housing-api"
  origin_access_control_origin_type = "lambda"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

resource "aws_cloudfront_origin_request_policy" "api" {
  name = "housing-api-origin"

  cookies_config {
    cookie_behavior = "none"
  }

  headers_config {
    header_behavior = "whitelist"

    headers {
      items = ["CloudFront-Viewer-Address"]
    }
  }

  query_strings_config {
    query_string_behavior = "none"
  }
}

resource "aws_cloudfront_response_headers_policy" "security" {
  # checkov:skip=CKV_AWS_259:Preload is a promise made for a whole domain, and cloudfront.net belongs to AWS. The header sets a one year max age and nothing more.
  name = "housing-security-headers"

  security_headers_config {
    content_security_policy {
      content_security_policy = local.csp
      override                = true
    }

    content_type_options {
      override = true
    }

    referrer_policy {
      referrer_policy = "no-referrer"
      override        = true
    }

    strict_transport_security {
      access_control_max_age_sec = 31536000
      include_subdomains         = false
      preload                    = false
      override                   = true
    }
  }
}

resource "aws_cloudfront_distribution" "site" {
  # checkov:skip=CKV_AWS_68:A web firewall costs more each month than the whole page. The daily counter inside the function caps the paid work.
  # checkov:skip=CKV_AWS_86:Access logs would keep every visitor address and request path, and the page promises only that questions are not stored.
  # checkov:skip=CKV_AWS_174:The default cloudfront.net certificate fixes the minimum TLS version at TLS 1.0 and AWS allows no change without a custom domain.
  # checkov:skip=CKV_AWS_374:The page is public and meant for anyone who asks about New York City housing rules, wherever they are.
  # checkov:skip=CKV2_AWS_42:A custom certificate needs a domain name the page does not have. The default cloudfront.net certificate carries it.
  # checkov:skip=CKV_AWS_310:There is one origin for each path, so there is nothing to fail over to.
  # checkov:skip=CKV2_AWS_47:There is no web firewall, so there is no rule set to carry the Log4j protection.
  enabled             = true
  is_ipv6_enabled     = true
  http_version        = "http2and3"
  price_class         = "PriceClass_100"
  default_root_object = "index.html"
  comment             = "housing question page"

  origin {
    origin_id                = "site"
    domain_name              = aws_s3_bucket.site.bucket_regional_domain_name
    origin_access_control_id = aws_cloudfront_origin_access_control.site.id
  }

  origin {
    origin_id                = "api"
    domain_name              = local.api_domain
    origin_access_control_id = aws_cloudfront_origin_access_control.api.id

    custom_origin_config {
      http_port              = 80
      https_port             = 443
      origin_protocol_policy = "https-only"
      origin_ssl_protocols   = ["TLSv1.2"]
    }
  }

  default_cache_behavior {
    target_origin_id           = "site"
    viewer_protocol_policy     = "redirect-to-https"
    allowed_methods            = ["GET", "HEAD"]
    cached_methods             = ["GET", "HEAD"]
    cache_policy_id            = local.caching_optimized
    response_headers_policy_id = aws_cloudfront_response_headers_policy.security.id
    compress                   = true
  }

  ordered_cache_behavior {
    path_pattern               = "/api/*"
    target_origin_id           = "api"
    viewer_protocol_policy     = "https-only"
    allowed_methods            = ["GET", "HEAD", "OPTIONS", "PUT", "POST", "PATCH", "DELETE"]
    cached_methods             = ["GET", "HEAD"]
    cache_policy_id            = local.caching_disabled
    origin_request_policy_id   = aws_cloudfront_origin_request_policy.api.id
    response_headers_policy_id = aws_cloudfront_response_headers_policy.security.id
    compress                   = false
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  viewer_certificate {
    cloudfront_default_certificate = true
  }
}

resource "aws_lambda_permission" "cloudfront_url" {
  statement_id           = "AllowCloudFrontInvokeUrl"
  action                 = "lambda:InvokeFunctionUrl"
  function_name          = aws_lambda_function.ask.function_name
  principal              = "cloudfront.amazonaws.com"
  source_arn             = aws_cloudfront_distribution.site.arn
  function_url_auth_type = "AWS_IAM"
}

resource "aws_lambda_permission" "cloudfront_invoke" {
  statement_id  = "AllowCloudFrontInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.ask.function_name
  principal     = "cloudfront.amazonaws.com"
  source_arn    = aws_cloudfront_distribution.site.arn
}
