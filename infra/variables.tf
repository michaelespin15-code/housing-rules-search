variable "region" {
  type        = string
  description = "The AWS Region for every resource. The workflow passes the AWS_REGION variable."

  validation {
    condition     = can(regex("^[a-z]{2}-[a-z]+-[0-9]$", var.region))
    error_message = "The Region looks like us-east-1."
  }
}

variable "daily_limit" {
  type        = number
  default     = 200
  description = "Questions answered per day in total, counted in New York time."

  validation {
    condition     = var.daily_limit >= 1 && var.daily_limit <= 1000 && var.daily_limit == floor(var.daily_limit)
    error_message = "The daily limit is a whole number from 1 to 1000."
  }
}

variable "package_path" {
  type        = string
  description = "The Lambda zip made by scripts/package.sh."
}
