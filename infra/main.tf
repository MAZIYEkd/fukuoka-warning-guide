# What has to exist before the first deployment (service accounts, permissions, image repository,
# the bucket of this state) is made by bootstrap/setup.sh.

locals {
  name = "warning-guide"

  # Cloud Run also assigns this address, and unlike the other one it is known beforehand. The
  # service needs it for its own settings.
  url = "https://${local.name}-${var.project_number}.${var.region}.run.app"

  runtime_account   = "runtime@${var.project_id}.iam.gserviceaccount.com"
  scheduler_account = "scheduler@${var.project_id}.iam.gserviceaccount.com"
}

resource "google_firestore_database" "state" {
  # The free quota belongs to the database with this name.
  name        = "(default)"
  location_id = var.region
  type        = "FIRESTORE_NATIVE"

  # Everything in it can be rebuilt from JMA's feeds, except the record of delays.
  deletion_policy = "DELETE"
}

resource "google_storage_bucket" "raw" {
  name                        = "${var.project_id}-raw"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = true

  # Otherwise deleted objects are kept, and paid for, for another week.
  soft_delete_policy {
    retention_duration_seconds = 0
  }

  lifecycle_rule {
    condition {
      age            = 90
      matches_prefix = ["telegrams/"]
    }
    action {
      type = "Delete"
    }
  }

  # 144 a day at about 100 KB each. They only matter while something is being investigated.
  lifecycle_rule {
    condition {
      age            = 3
      matches_prefix = ["aggregates/"]
    }
    action {
      type = "Delete"
    }
  }
}

resource "google_storage_bucket_iam_member" "runtime_writes_raw" {
  bucket = google_storage_bucket.raw.name
  role   = "roles/storage.objectCreator"
  member = "serviceAccount:${local.runtime_account}"
}

resource "google_cloud_run_v2_service" "site" {
  name                = local.name
  location            = var.region
  deletion_protection = false

  # The pages are for everyone. The poll endpoint checks its caller itself.
  invoker_iam_disabled = true

  template {
    service_account                  = local.runtime_account
    timeout                          = "60s"
    max_instance_request_concurrency = 40

    scaling {
      min_instance_count = 0
      max_instance_count = 2
    }

    containers {
      image = var.image

      resources {
        # Less than one CPU would allow only one request at a time.
        limits            = { cpu = "1", memory = "512Mi" }
        cpu_idle          = true
        startup_cpu_boost = true
      }

      dynamic "env" {
        for_each = {
          STORAGE       = "google"
          RAW_BUCKET    = google_storage_bucket.raw.name
          BASE_URL      = local.url
          POLL_AUDIENCE = local.url
          POLL_CALLER   = local.scheduler_account
        }
        content {
          name  = env.key
          value = env.value
        }
      }
    }
  }

  depends_on = [google_firestore_database.state, google_storage_bucket_iam_member.runtime_writes_raw]
}

resource "google_cloud_scheduler_job" "poll" {
  name             = "${local.name}-poll"
  region           = var.region
  schedule         = "* * * * *"
  time_zone        = "Asia/Tokyo"
  attempt_deadline = "55s"

  # The next minute is the retry.
  retry_config {
    retry_count = 0
  }

  http_target {
    http_method = "POST"
    uri         = "${local.url}/internal/poll"

    oidc_token {
      service_account_email = local.scheduler_account
      audience              = local.url
    }
  }

  depends_on = [google_cloud_run_v2_service.site]
}

output "url" {
  value = local.url
}
