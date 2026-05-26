#!/usr/bin/env bash
set -euo pipefail

echo "🚀 DevOps War Room — Demo Mode"
echo "Setting up demo environment..."

cd "$(dirname "$0")/.."

if [[ -f .env ]]; then
  export $(cat .env | xargs)
fi

python3 scripts/seed_github_prs.py
echo "✓ GitHub PRs seeded"

python3 scripts/seed_sentry_errors.py
echo "✓ Sentry errors seeded"

python3 scripts/seed_slack_messages.py
echo "✓ Slack messages seeded"

echo "Waiting 5 seconds for data to propagate..."
sleep 5

python3 -m uvicorn dashboard.server:app --reload --port 8000 &
DASHBOARD_PID=$!
trap 'kill "$DASHBOARD_PID" 2>/dev/null || true' EXIT
echo "✓ Dashboard server started at http://localhost:8000"

echo "Triggering PagerDuty incident..."
curl -fsS -X POST "https://events.pagerduty.com/v2/enqueue" \
  -H "Content-Type: application/json" \
  -d "{
    \"routing_key\": \"${PAGERDUTY_PAYMENT_SERVICE_INTEGRATION_KEY}\",
    \"event_action\": \"trigger\",
    \"payload\": {
      \"summary\": \"Payment service returning 503 errors\",
      \"source\": \"devops-war-room-demo\",
      \"severity\": \"critical\",
      \"component\": \"payment-service\",
      \"group\": \"payments\",
      \"class\": \"availability\"
    }
  }" >/dev/null
echo "✓ Incident triggered"

echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "Demo is live!"
echo "Dashboard: http://localhost:8000"
echo "Agent will investigate in ~30 seconds"
echo "Watch #incidents in Slack for the report"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

python3 agent/main.py
