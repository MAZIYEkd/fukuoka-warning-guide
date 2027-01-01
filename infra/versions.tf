terraform {
  required_version = "~> 1.17.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "8.12.0"
    }
  }

  # The bucket is given on the command line: terraform init -backend-config="bucket=..."
  backend "gcs" {
    prefix = "service"
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}
