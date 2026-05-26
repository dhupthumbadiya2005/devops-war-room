import os
import time
import ssl
import certifi
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError
from dotenv import load_dotenv

load_dotenv()

ssl_context = ssl.create_default_context(cafile=certifi.where())
slack_token = os.getenv("SLACK_TOKEN")
if not slack_token:
    raise RuntimeError("SLACK_TOKEN is not set in .env or environment")

client = WebClient(token=slack_token, ssl=ssl_context)

def get_channel_id(channel_name):
    """Return the Slack channel ID for a channel name."""
    response = client.conversations_list()
    for channel in response["channels"]:
        if channel["name"] == channel_name:
            return channel["id"]
    raise Exception(f"Channel #{channel_name} not found. Make sure the bot is invited to it.")

def post_message(channel_id, text):
    """Post one message to Slack and pause briefly for rate limits."""
    client.chat_postMessage(channel=channel_id, text=text)
    time.sleep(1)

print("Fetching channel IDs...")
incidents_id = get_channel_id("incidents")
alerts_id = get_channel_id("alerts")
deploys_id = get_channel_id("deploys")
print("Channels found.")

# Seed #deploys first (background context)
print("\nPosting to #deploys...")
deploy_messages = [
    "🚀 Deploy started: payment-service v2.4.1 → production by @alex.dev",
    "✅ Deploy complete: payment-service v2.4.1 live on all nodes",
    "📝 PR merged: 'Refactor payment gateway timeout config' by @alex.dev",
    "📝 PR merged: 'Upgrade stripe-python SDK from 5.4 to 7.0' by @alex.dev",
]
for msg in deploy_messages:
    post_message(deploys_id, msg)
    print(f"  Posted: {msg[:60]}...")

# Seed #alerts (automated monitoring alerts)
print("\nPosting to #alerts...")
alert_messages = [
    "🔴 ALERT: payment-service health check FAILING — /health returning 503",
    "🔴 ALERT: payment-service error rate 47% — threshold is 5%",
    "🔴 ALERT: payment-service P99 latency 8400ms — threshold is 2000ms",
    "🔴 ALERT: payment-service connection pool exhausted — 0 available connections",
]
for msg in alert_messages:
    post_message(alerts_id, msg)
    print(f"  Posted: {msg[:60]}...")

# Seed #incidents (human response conversation)
print("\nPosting to #incidents...")
incident_messages = [
    "🚨 PagerDuty incident opened: payment-service returning 503 errors — severity critical",
    "Looking into it now — pulling up Datadog metrics",
    "Seeing a massive spike in connection timeout errors starting around 14:32 UTC",
    "Error rate jumped from 0.2% to 47% in under 2 minutes — this is not a gradual rollout issue",
    "Checking recent deploys — payment-service had a deploy at 14:18 UTC, 14 minutes before incident",
    "PR merged at 14:18: 'Refactor payment gateway timeout config' — changed timeout from 30s to 5s",
    "That is almost certainly it — 5s timeout is way too low for Stripe gateway under load",
    "Initiating rollback of PR #2847 now",
    "Rollback deployed at 14:54 UTC — monitoring error rate",
    "✅ Error rate dropping — back to 0.3% — rollback successful",
    "Incident resolved. Post-mortem scheduled for tomorrow 10am UTC.",
]
for msg in incident_messages:
    post_message(incidents_id, msg)
    print(f"  Posted: {msg[:60]}...")

print("\n✅ All messages posted. Check your Slack workspace.")
