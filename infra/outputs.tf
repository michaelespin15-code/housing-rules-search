output "site_bucket" {
  description = "The bucket the page files are uploaded to."
  value       = aws_s3_bucket.site.bucket
}

output "distribution_id" {
  description = "The CloudFront distribution to invalidate after an upload."
  value       = aws_cloudfront_distribution.site.id
}

output "site_address" {
  description = "The default CloudFront address of the page."
  value       = aws_cloudfront_distribution.site.domain_name
}

output "distribution_arn" {
  description = "Hidden from logs because the ARN holds the account id."
  value       = aws_cloudfront_distribution.site.arn
  sensitive   = true
}

output "function_arn" {
  description = "Hidden from logs because the ARN holds the account id."
  value       = aws_lambda_function.ask.arn
  sensitive   = true
}
