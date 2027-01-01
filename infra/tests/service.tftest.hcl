# Runs without an account: terraform test

mock_provider "google" {}

variables {
  project_id     = "some-project"
  project_number = "123456789012"
  image          = "asia-northeast1-docker.pkg.dev/some-project/service/site@sha256:0000000000000000000000000000000000000000000000000000000000000000"
}

run "the_scheduler_is_the_caller_the_service_expects" {
  command = apply

  assert {
    condition = alltrue([
      for name, value in {
        POLL_AUDIENCE = google_cloud_scheduler_job.poll.http_target[0].oidc_token[0].audience
        POLL_CALLER   = google_cloud_scheduler_job.poll.http_target[0].oidc_token[0].service_account_email
        } : contains([
          for env in google_cloud_run_v2_service.site.template[0].containers[0].env :
          env.value if env.name == name
      ], value)
    ])
    error_message = "Every poll would be refused."
  }

  assert {
    condition     = length(google_monitoring_notification_channel.email) == 0
    error_message = "There is no address to send to."
  }
}

run "alerts_reach_the_address" {
  command = apply

  variables {
    alert_email = "someone@example.com"
  }

  assert {
    condition = alltrue([
      length(google_monitoring_alert_policy.stale.notification_channels) == 1,
      length(google_monitoring_alert_policy.errors.notification_channels) == 1,
    ])
    error_message = "An alert has no recipient."
  }
}

run "a_tag_is_not_accepted" {
  command = plan

  variables {
    image = "asia-northeast1-docker.pkg.dev/some-project/service/site:latest"
  }

  expect_failures = [var.image]
}
