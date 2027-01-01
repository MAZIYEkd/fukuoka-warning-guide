variable "project_id" {
  type = string
}

variable "project_number" {
  description = "Part of the address Cloud Run gives to the service"
  type        = string
}

variable "region" {
  type    = string
  default = "asia-northeast1"
}

variable "image" {
  description = "Container image with its digest"
  type        = string

  validation {
    condition     = can(regex("@sha256:[0-9a-f]{64}$", var.image))
    error_message = "Name the image by digest, so that it is clear which build runs."
  }
}

variable "alert_email" {
  description = "Receives the alerts. Without it they are only visible in the console."
  type        = string
  default     = ""
  sensitive   = true
}
