locals {
  channels = [for channel in google_monitoring_notification_channel.email : channel.id]
}

resource "google_monitoring_notification_channel" "email" {
  # Whether there is an address is no secret.
  count = nonsensitive(var.alert_email != "") ? 1 : 0

  display_name = "Operator"
  type         = "email"
  labels       = { email_address = var.alert_email }
}

# /health answers 503 as soon as the pages say that their data is old. One check therefore covers a
# stopped scheduler, a failing poll, a frozen feed and a service that is down.
resource "google_monitoring_uptime_check_config" "health" {
  display_name = "${local.name} health"
  period       = "300s"
  timeout      = "10s"

  http_check {
    path         = "/health"
    port         = 443
    use_ssl      = true
    validate_ssl = true
  }

  monitored_resource {
    type = "uptime_url"
    labels = {
      project_id = var.project_id
      host       = trimprefix(local.url, "https://")
    }
  }

  depends_on = [google_cloud_run_v2_service.site]
}

resource "google_monitoring_alert_policy" "stale" {
  display_name          = "${local.name}: data out of date or service down"
  combiner              = "OR"
  notification_channels = local.channels

  conditions {
    display_name = "Health check fails from more than one place"

    condition_threshold {
      filter = join(" AND ", [
        "metric.type = \"monitoring.googleapis.com/uptime_check/check_passed\"",
        "metric.label.check_id = \"${google_monitoring_uptime_check_config.health.uptime_check_id}\"",
        "resource.type = \"uptime_url\"",
      ])
      comparison      = "COMPARISON_GT"
      threshold_value = 1
      duration        = "300s"

      aggregations {
        alignment_period     = "600s"
        per_series_aligner   = "ALIGN_NEXT_OLDER"
        cross_series_reducer = "REDUCE_COUNT_FALSE"
        group_by_fields      = ["resource.label.host"]
      }
    }
  }

  documentation {
    mime_type = "text/markdown"
    content   = "${local.url}/api/v1/status says when the last good poll was. The log of the service has one line for each poll."
  }
}

# Errors of the service itself: an unknown warning code, a telegram that cannot be read, a
# difference to JMA's page. The pages stay up in these cases, but somebody has to look.
resource "google_monitoring_alert_policy" "errors" {
  display_name          = "${local.name}: error in the log"
  combiner              = "OR"
  notification_channels = local.channels

  conditions {
    display_name = "Error logged by the service"

    condition_matched_log {
      filter = join(" AND ", [
        "resource.type = \"cloud_run_revision\"",
        "resource.labels.service_name = \"${google_cloud_run_v2_service.site.name}\"",
        "jsonPayload.logger =~ \"^warning_guide\"",
        "severity >= ERROR",
      ])
    }
  }

  alert_strategy {
    notification_rate_limit {
      period = "3600s"
    }
    auto_close = "86400s"
  }
}
