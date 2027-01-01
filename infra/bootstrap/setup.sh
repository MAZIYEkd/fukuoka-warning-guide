#!/usr/bin/env bash
# Prepares a Google Cloud project for this service. Run it once in Cloud Shell:
#
#   infra/bootstrap/setup.sh PROJECT_ID
#
# If there is no project with this id, the script creates it and connects it to your billing
# account. Use one that holds nothing else. Running the script again does no harm. It creates no key: GitHub Actions proves with a token of its own that a run
# belongs to the main branch of this repository, and may then act as the "deploy" account.
set -euo pipefail

project=${1:?usage: $0 PROJECT_ID}
region=asia-northeast1
github_repository=MAZIYEkd/fukuoka-warning-guide
# The numbers stay the same if the repository is renamed, and nobody can register them again.
github_repository_id=1520128712
github_owner_id=286371362

step() { printf '\n== %s\n' "$*"; }
exists() { "$@" >/dev/null 2>&1; }
# A new account is not visible everywhere at once.
retry() {
  local try
  for try in 1 2 3 4 5; do
    "$@" >/dev/null && return
    sleep $((try * 3))
  done
  echo "failed: $*" >&2
  return 1
}

step "Project"
exists gcloud projects describe "$project" || gcloud projects create "$project" --name="Warning guide"
gcloud config set project "$project" --quiet
if [[ $(gcloud billing projects describe "$project" --format='value(billingEnabled)') != True ]]; then
  mapfile -t accounts < <(gcloud billing accounts list --filter=open=true --format='value(name.basename())')
  if ((${#accounts[@]} != 1)); then
    echo "Found ${#accounts[@]} open billing accounts. Connect one to $project, then run this again:" >&2
    echo "https://console.cloud.google.com/billing/linkedaccount?project=$project" >&2
    exit 1
  fi
  gcloud billing projects link "$project" --billing-account="${accounts[0]}"
fi
number=$(gcloud projects describe "$project" --format='value(projectNumber)')

step "APIs"
gcloud services enable --project="$project" \
  artifactregistry.googleapis.com \
  billingbudgets.googleapis.com \
  cloudbilling.googleapis.com \
  cloudresourcemanager.googleapis.com \
  cloudscheduler.googleapis.com \
  firestore.googleapis.com \
  iam.googleapis.com \
  iamcredentials.googleapis.com \
  monitoring.googleapis.com \
  run.googleapis.com \
  storage.googleapis.com \
  sts.googleapis.com

step "Service accounts"
account() {
  local email="$1@$project.iam.gserviceaccount.com"
  exists gcloud iam service-accounts describe "$email" --project="$project" ||
    gcloud iam service-accounts create "$1" --project="$project" --display-name="$2"
}
account runtime "The running service"
account scheduler "Calls the poll endpoint. Has no permissions."
account deploy "GitHub Actions on the main branch"
runtime=runtime@$project.iam.gserviceaccount.com
scheduler=scheduler@$project.iam.gserviceaccount.com
deploy=deploy@$project.iam.gserviceaccount.com

step "Permissions"
project_role() {
  echo "$2: $1"
  retry gcloud projects add-iam-policy-binding "$project" \
    --member="serviceAccount:$2" --role="$1" --condition=None --quiet
}
# Writing to the bucket for raw telegrams is granted on the bucket itself, by Terraform.
project_role roles/datastore.user "$runtime"
for role in \
  roles/run.admin \
  roles/cloudscheduler.admin \
  roles/datastore.owner \
  roles/storage.admin \
  roles/monitoring.alertPolicyEditor \
  roles/monitoring.notificationChannelEditor \
  roles/monitoring.uptimeCheckConfigEditor \
  roles/logging.configWriter; do
  project_role "$role" "$deploy"
done
# To start the service and the scheduler job under these accounts.
for target in "$runtime" "$scheduler"; do
  retry gcloud iam service-accounts add-iam-policy-binding "$target" --project="$project" \
    --member="serviceAccount:$deploy" --role=roles/iam.serviceAccountUser --quiet
done

step "Sign-in for GitHub Actions"
exists gcloud iam workload-identity-pools describe github --project="$project" --location=global ||
  gcloud iam workload-identity-pools create github --project="$project" --location=global \
    --display-name="GitHub Actions"
exists gcloud iam workload-identity-pools providers describe github --project="$project" \
  --location=global --workload-identity-pool=github ||
  gcloud iam workload-identity-pools providers create-oidc github --project="$project" \
    --location=global --workload-identity-pool=github \
    --issuer-uri=https://token.actions.githubusercontent.com \
    --attribute-mapping=google.subject=assertion.sub,attribute.repository_id=assertion.repository_id \
    --attribute-condition="assertion.repository_id == '$github_repository_id' && assertion.repository_owner_id == '$github_owner_id' && assertion.ref == 'refs/heads/main'"
pool=projects/$number/locations/global/workloadIdentityPools/github
retry gcloud iam service-accounts add-iam-policy-binding "$deploy" --project="$project" \
  --member="principalSet://iam.googleapis.com/$pool/attribute.repository_id/$github_repository_id" \
  --role=roles/iam.workloadIdentityUser --quiet

step "Bucket for the Terraform state"
state=gs://$project-tfstate
exists gcloud storage buckets describe "$state" --project="$project" ||
  gcloud storage buckets create "$state" --project="$project" --location=$region \
    --uniform-bucket-level-access --public-access-prevention
gcloud storage buckets update "$state" --project="$project" --versioning

step "Repository for container images"
exists gcloud artifacts repositories describe service --project="$project" --location=$region ||
  gcloud artifacts repositories create service --project="$project" --location=$region \
    --repository-format=docker --disable-vulnerability-scanning
retry gcloud artifacts repositories add-iam-policy-binding service --project="$project" \
  --location=$region --member="serviceAccount:$deploy" --role=roles/artifactregistry.writer --quiet
# Three images stay, the running one and two to go back to. That is within the free 0.5 GB.
policy=$(mktemp)
cat >"$policy" <<'JSON'
[
  {"name": "delete-old", "action": {"type": "Delete"}, "condition": {"tagState": "any", "olderThan": "1d"}},
  {"name": "keep-recent", "action": {"type": "Keep"}, "mostRecentVersions": {"keepCount": 3}}
]
JSON
gcloud artifacts repositories set-cleanup-policies service --project="$project" \
  --location=$region --policy="$policy" --no-dry-run --quiet
rm "$policy"

step "Budget"
budget() {
  local billing existing currency amount
  billing=$(gcloud billing projects describe "$project" --format='value(billingAccountName.basename())')
  if [[ -z $billing ]]; then
    echo "The project has no billing account. Cloud Run needs one." >&2
    return 1
  fi
  existing=$(gcloud billing budgets list --billing-account="$billing" --billing-project="$project" \
    --filter="displayName='$project'" --format='value(name)')
  [[ -n $existing ]] && return
  currency=$(gcloud billing accounts describe "$billing" --format='value(currencyCode)')
  amount=2
  [[ $currency == JPY ]] && amount=300
  # A budget does not stop anything. It sends mail to the administrators of the billing account.
  gcloud billing budgets create --billing-account="$billing" --billing-project="$project" \
    --display-name="$project" --budget-amount="$amount$currency" \
    --filter-projects="projects/$project" \
    --threshold-rule=percent=0.5 --threshold-rule=percent=1.0 \
    --threshold-rule=percent=1.0,basis=forecasted-spend
}
budget || echo "No budget was created. Please make one by hand:
https://console.cloud.google.com/billing/budgets" >&2

cat <<EOF

Done. Two values have to be stored in the repository. They are not secret.

  https://github.com/$github_repository/settings/variables/actions

  GCP_PROJECT_ID      $project
  GCP_PROJECT_NUMBER  $number

To get mail when the data is out of date, add a secret named ALERT_EMAIL with the address:

  https://github.com/$github_repository/settings/secrets/actions

Then start the "Deploy" workflow, or push to main.
EOF
