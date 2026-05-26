import os
import re
import ssl
import subprocess
import time
from datetime import UTC, datetime

import certifi
import requests
from dotenv import load_dotenv
from groq import Groq
from slack_sdk import WebClient

load_dotenv()

# ── Clients ────────────────────────────────────────────────────────────────
groq_client = Groq(api_key=os.getenv("GROQ_API_KEY"))
ssl_context = ssl.create_default_context(cafile=certifi.where())
slack_client = WebClient(token=os.getenv("SLACK_TOKEN"), ssl=ssl_context)

# ── Config ─────────────────────────────────────────────────────────────────
GITHUB_USERNAME = os.getenv("GITHUB_USERNAME", "")
GITHUB_REPO = os.getenv("GITHUB_REPO", "")
SLACK_CHANNEL = os.getenv("SLACK_CHANNEL", "incidents")
GROQ_MODEL = "llama-3.3-70b-versatile"
REPORT_SECTIONS = [
    "INCIDENT SUMMARY",
    "ROOT CAUSE ANALYSIS",
    "CORROBORATING EVIDENCE",
    "THIRD-PARTY STATUS",
    "RECOMMENDED ACTIONS",
    "CONFIDENCE LEVEL",
]

# ── Runtime-discovered source schema (populated at startup) ────────────────
SLACK_TABLE = "channels"
SLACK_CHANNEL_COL = "name"
SENTRY_ORG_COL = "project"
GRAFANA_TITLE_COL = "title"
GRAFANA_STATE_FILTER = "no_data_state != 'OK' OR exec_err_state != 'OK'"

# ── Slack channel IDs — looked up once, hardcoded for performance ────────
# Run: coral sql "SELECT id, name FROM slack.channels"
# to get updated IDs if workspace changes
SLACK_CHANNEL_IDS: dict[str, str] = {
    "incidents": "C0B5WAQU8UW",
    "alerts": "C0B621BD0TE",
    "deploys": "C0B621GA3A8",
}


def utc_now() -> datetime:
    """Return the current timezone-aware UTC timestamp."""
    return datetime.now(UTC)


def truncate_for_slack(value: str, limit: int = 3000) -> str:
    """Trim text to Slack's per-section text limit."""
    clean_value = value.strip()
    if len(clean_value) <= limit:
        return clean_value
    return clean_value[: limit - 3].rstrip() + "..."


def normalize_report_text(report: str) -> str:
    """Remove common markdown markers from model output before parsing."""
    cleaned = report.replace("**", "").replace("__", "")
    cleaned = re.sub(r"^#+\s*", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"\*\*(.*?)\*\*", r"\1", cleaned)
    cleaned = re.sub(r"\*(.*?)\*", r"\1", cleaned)
    cleaned = re.sub(r"_(.*?)_", r"\1", cleaned)
    cleaned = re.sub(r"`(.*?)`", r"\1", cleaned)
    return cleaned.strip()


def parse_report_sections(report: str) -> dict[str, str]:
    """Extract the six expected incident-report sections from plain text."""
    cleaned = normalize_report_text(report)
    section_pattern = "|".join(re.escape(section) for section in REPORT_SECTIONS)
    matches = list(
        re.finditer(
            rf"(?im)^\s*(?:\d+\.\s*)?({section_pattern})\s*:?\s*$",
            cleaned,
        )
    )
    sections = {section: "" for section in REPORT_SECTIONS}

    for index, match in enumerate(matches):
        heading = match.group(1).upper()
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(cleaned)
        sections[heading] = cleaned[start:end].strip(" \n:-")

    if not any(sections.values()):
        sections["INCIDENT SUMMARY"] = cleaned

    return sections


def build_slack_blocks(incident: dict, report: str) -> list[dict]:
    """Build the Slack Block Kit payload for an incident report."""
    sections = parse_report_sections(report)
    urgency = incident.get("urgency", "unknown").upper()
    generated = utc_now().strftime("%Y-%m-%d %H:%M:%S UTC")
    blocks = [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": "🚨 INCIDENT REPORT — AUTO-GENERATED",
                "emoji": True,
            },
        },
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": f"*Incident:* {truncate_for_slack(incident.get('title', 'Unknown incident'), 250)}",
                },
                {"type": "mrkdwn", "text": f"*Urgency:* {urgency}"},
                {"type": "mrkdwn", "text": f"*Generated:* {generated}"},
            ],
        },
        {"type": "divider"},
    ]

    for heading in REPORT_SECTIONS:
        content = sections.get(heading) or "No details provided."
        blocks.append(
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": truncate_for_slack(f"*{heading}*\n{content}"),
                },
            }
        )

    blocks.extend(
        [
            {"type": "divider"},
            {
                "type": "context",
                "elements": [
                    {
                        "type": "mrkdwn",
                        "text": (
                            "Powered by Coral SQL cross-source JOIN across "
                            "PagerDuty · GitHub · Sentry · Slack · Grafana · Statuspage"
                        ),
                    }
                ],
            },
        ]
    )
    return blocks


def fetch_active_incidents() -> list[dict]:
    """Fetch active triggered incidents from PagerDuty.

    Returns an empty list on any failure — never crashes the agent loop.
    """
    try:
        response = requests.get(
            "https://api.pagerduty.com/incidents",
            headers={
                "Authorization": f"Token token={os.getenv('PAGERDUTY_API_TOKEN')}",
                "Accept": "application/vnd.pagerduty+json;version=2",
            },
            params={"statuses[]": "triggered", "limit": 5},
            timeout=20,
        )
        if response.status_code != 200:
            print(f"[ERROR] PagerDuty returned status {response.status_code}: {response.text[:200]}")
            return []
        try:
            data = response.json()
        except ValueError as exc:
            print(f"[ERROR] Failed to parse PagerDuty JSON response: {exc}")
            return []
        return data.get("incidents", [])
    except requests.exceptions.Timeout:
        print("[ERROR] PagerDuty request timed out after 20s")
        return []
    except requests.exceptions.ConnectionError:
        print("[ERROR] Could not connect to PagerDuty — check network")
        return []
    except Exception as exc:
        print(f"[ERROR] Failed to fetch PagerDuty incidents: {exc}")
        return []


def run_coral_query(sql: str, timeout: int = 30) -> str:
    """Run a Coral SQL query through the CLI and return stdout or an error string."""
    try:
        result = subprocess.run(
            ["coral", "sql", sql],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except Exception as exc:
        return f"Query error: {exc}"

    if result.returncode != 0:
        return f"Query error: {result.stderr.strip()}"
    return result.stdout.strip()


def fetch_slack_channel(channel_name: str, limit: int = 10) -> str:
    """Fetch recent messages from a Slack channel using Coral's
    slack.messages() table function. Requires channel ID not name.
    Returns formatted string of messages or error description.
    """
    channel_id = SLACK_CHANNEL_IDS.get(channel_name)
    if not channel_id:
        return f"#{channel_name}: channel ID not configured"

    sql = f"""
    SELECT text, ts
    FROM slack.messages(channel => '{channel_id}')
    ORDER BY ts DESC
    LIMIT {limit}
    """
    result = run_coral_query(sql)

    if "error" in result.lower() or "Error" in result:
        return f"#{channel_name}: {result}"

    return f"#{channel_name}:\n{result}"


def fetch_all_slack_context() -> str:
    """Fetch recent messages from all incident-relevant Slack channels.
    Returns combined formatted string for AI context.
    #deploys is most important — recent deploys are the most
    common root cause of production incidents.
    """
    try:
        deploys = fetch_slack_channel("deploys", limit=10)
        incidents = fetch_slack_channel("incidents", limit=10)
        alerts = fetch_slack_channel("alerts", limit=5)

        return (
            "SLACK CONTEXT\n"
            "=============\n\n"
            f"DEPLOYS (check for recent deploys near incident time):\n"
            f"{deploys}\n\n"
            f"INCIDENTS (human responder observations):\n"
            f"{incidents}\n\n"
            f"ALERTS (automated monitoring messages):\n"
            f"{alerts}"
        )
    except Exception as exc:
        return f"SLACK CONTEXT: Failed to fetch — {exc}"


def discover_source_columns() -> None:
    """Discover correct table and column names from Coral at startup.

    This makes the agent self-healing — if Coral updates a source spec and
    renames a column or table, the agent discovers it automatically on next
    startup instead of silently failing with wrong column names.
    """
    global SLACK_TABLE, SLACK_CHANNEL_COL, SENTRY_ORG_COL
    global GRAFANA_TITLE_COL, GRAFANA_STATE_FILTER

    print("\nDiscovering source schemas from Coral...")

    # Discover Slack table name (should be 'channels')
    print("  → Checking Slack tables...")
    output = run_coral_query("SELECT table_name FROM coral.tables WHERE schema_name = 'slack'")
    if not output.startswith("Query error:"):
        tables = [line.strip() for line in output.split("\n") if line.strip() and "table_name" not in line and "---" not in line]
        if tables:
            SLACK_TABLE = tables[0].strip()
            print(f"    Slack table: {SLACK_TABLE}")

    # Discover Slack channel column (should be 'name')
    print("  → Checking Slack columns...")
    output = run_coral_query(
        f"SELECT column_name FROM coral.columns WHERE schema_name = 'slack' AND table_name = '{SLACK_TABLE}'"
    )
    if not output.startswith("Query error:"):
        columns = [line.strip() for line in output.split("\n") if line.strip() and "column_name" not in line and "---" not in line]
        for col in columns:
            if col.strip().lower() in ("name", "channel_name"):
                SLACK_CHANNEL_COL = col.strip()
                print(f"    Slack channel column: {SLACK_CHANNEL_COL}")
                break

    # Discover Sentry org/project column (should be 'project')
    print("  → Checking Sentry columns...")
    output = run_coral_query(
        "SELECT column_name FROM coral.columns WHERE schema_name = 'sentry' AND table_name = 'issues'"
    )
    if not output.startswith("Query error:"):
        columns = [line.strip() for line in output.split("\n") if line.strip() and "column_name" not in line and "---" not in line]
        for col in columns:
            if col.strip().lower() in ("project", "project_slug", "org_slug"):
                SENTRY_ORG_COL = col.strip()
                print(f"    Sentry org column: {SENTRY_ORG_COL}")
                break

    # Discover Grafana columns (title exists, state columns are no_data_state + exec_err_state)
    print("  → Checking Grafana columns...")
    output = run_coral_query(
        "SELECT column_name FROM coral.columns WHERE schema_name = 'grafana' AND table_name = 'alert_rules'"
    )
    if not output.startswith("Query error:"):
        columns = [line.strip() for line in output.split("\n") if line.strip() and "column_name" not in line and "---" not in line]
        col_lower = [c.strip().lower() for c in columns]
        if "title" in col_lower:
            GRAFANA_TITLE_COL = "title"
            print(f"    Grafana title column: title")

        # Build state filter based on available columns
        has_no_data = "no_data_state" in col_lower
        has_exec_err = "exec_err_state" in col_lower
        if has_no_data and has_exec_err:
            GRAFANA_STATE_FILTER = "no_data_state != 'OK' OR exec_err_state != 'OK'"
        elif has_no_data:
            GRAFANA_STATE_FILTER = "no_data_state != 'OK'"
        elif has_exec_err:
            GRAFANA_STATE_FILTER = "exec_err_state != 'OK'"
        print(f"    Grafana state filter: {GRAFANA_STATE_FILTER}")

    print("\n  Discovered schema:")
    print(f"    Slack   : {SLACK_TABLE}.{SLACK_CHANNEL_COL}")
    print(f"    Sentry  : issues.{SENTRY_ORG_COL}")
    print(f"    Grafana : alert_rules.{GRAFANA_TITLE_COL}, filter={GRAFANA_STATE_FILTER}")
    print()


def inspect_github_tables() -> str:
    """Print the GitHub tables Coral currently exposes."""
    print("\nInspecting GitHub Coral tables...")
    query = "SELECT table_name FROM coral.tables WHERE schema_name = 'github' ORDER BY table_name"
    output = run_coral_query(query)
    print(output)
    return output


def build_correlation_queries(incident_id: str, incident_created_at: str) -> list[tuple[str, str]]:
    """Build sequential queries for each source, returning (label, query) pairs.

    Instead of one giant JOIN that fails on HTTP-backed sources, this builds
    separate queries for each source that run independently. Results are
    combined into a single context string for the AI.
    """
    three_hours_before = incident_created_at  # Coral handles interval math in WHERE

    queries = [
        (
            "PAGERDUTY DATA",
            f"""SELECT id, title, urgency, status, created_at
FROM pagerduty.incidents
WHERE id = '{incident_id}'
LIMIT 5"""
        ),
        (
            "GITHUB RECENT PRs (last 3 hours)",
            f"""SELECT title, merged_at, user__login, html_url
FROM github.pulls
WHERE owner = '{GITHUB_USERNAME}'
  AND repo = '{GITHUB_REPO}'
  AND merged_at >= '{three_hours_before}' - interval '3 hours'
ORDER BY merged_at DESC
LIMIT 10"""
        ),
        (
            "SENTRY ERRORS",
            f"""SELECT title, status, first_seen, times_seen
FROM sentry.issues
WHERE {SENTRY_ORG_COL} = 'payment-service'
ORDER BY first_seen DESC
LIMIT 10"""
        ),
        (
            "GRAFANA ALERTS",
            f"""SELECT {GRAFANA_TITLE_COL}, no_data_state, exec_err_state
FROM grafana.alert_rules
WHERE {GRAFANA_STATE_FILTER}
LIMIT 10"""
        ),
    ]
    return queries


def run_correlation_queries(incident_id: str, incident_created_at: str) -> tuple[str, list[str]]:
    """Run all correlation queries sequentially and combine results.

    Returns (combined_data_string, list_of_query_strings).
    Slack is fetched separately via fetch_all_slack_context().
    """
    queries = build_correlation_queries(incident_id, incident_created_at)
    results = []
    query_strings = []

    for label, query in queries:
        print(f"  → {label}...", end=" ", flush=True)
        output = run_coral_query(query)
        query_strings.append(f"-- {label}\n{query.strip()}")
        results.append(f"{label}:\n{output}")
        print("Done")

    combined = "\n\n".join(results)
    return combined, query_strings


def check_third_party_status() -> str:
    """Query the custom Statuspage source for third-party health context."""
    queries = {
        "Overall health": "SELECT indicator, description FROM statuspage.status",
        "Degraded components": (
            "SELECT name, status FROM statuspage.components "
            "WHERE status != 'operational'"
        ),
        "Active incidents": (
            "SELECT name, impact, status, shortlink FROM statuspage.active_incidents"
        ),
        "Active maintenance": (
            "SELECT name, status, scheduled_for FROM statuspage.active_maintenances"
        ),
    }
    results = []
    for label, query in queries.items():
        output = run_coral_query(query)
        results.append(f"{label}:\n{output}")
    return "\n\n".join(results)


def generate_report(incident: dict, correlation_data: str, statuspage_data: str) -> str:
    """Generate a structured plain-text incident report with Groq."""
    prompt = f"""
Do not use markdown formatting. Do not use **bold**, *italic*, or any markdown syntax.
Use plain text only. Use ALL CAPS for section headers exactly as specified.

You are an autonomous incident commander. A production incident has fired.
Analyze the correlated data from 5 monitoring sources and produce a structured
incident report with root cause analysis.

INCIDENT DETAILS
----------------
ID       : {incident['id']}
Title    : {incident['title']}
Urgency  : {incident['urgency']}
Status   : {incident['status']}
Service  : {incident.get('service', {}).get('summary', 'unknown')}
Started  : {incident.get('created_at', 'unknown')}

CORRELATED DATA FROM 5 SOURCES (PagerDuty + GitHub + Sentry + Slack + Grafana)
--------------------------------------------------------------------------------
{correlation_data}

WHAT YOU ARE RECEIVING:
- Slack messages from THREE channels:
  * #deploys: deployment announcements — if this shows a deploy
    of the affected service within 2 hours of the incident,
    that deploy is your PRIMARY root cause suspect
  * #incidents: human responder observations and commentary
  * #alerts: automated monitoring alert messages

CRITICAL RULE: If #deploys shows a recent deploy and Sentry
shows errors that started at the same time, the deploy IS the
root cause. State this directly. Do not hedge with "possibly"
or "may have". Name the exact deploy, the engineer who pushed
it, and the PR title if visible.

THIRD-PARTY VENDOR STATUS (Statuspage)
--------------------------------------
{statuspage_data}

Write a structured incident report with these exact sections:

INCIDENT SUMMARY:
One paragraph explaining what happened, when, and what is affected.

ROOT CAUSE ANALYSIS:
Most likely cause based on the data. Be specific. Name the exact PR, error
message, component, or signal responsible. If multiple causes are possible,
rank them.

CORROBORATING EVIDENCE:
Use simple dash (-) bullets only. List evidence from each source that supports
the root cause conclusion.

THIRD-PARTY STATUS:
State whether any vendor outage is contributing or whether this is internal.

RECOMMENDED ACTIONS:
Use numbered lines. Most urgent first. Include exact commands where possible.

CONFIDENCE LEVEL:
High / Medium / Low, followed by one sentence explaining why.

Be direct and specific. Avoid generic advice. Time is critical.
"""

    response = groq_client.chat.completions.create(
        model=GROQ_MODEL,
        messages=[
            {
                "role": "system",
                "content": (
                    "You are an expert site reliability engineer and incident commander. "
                    "You analyze production incidents using correlated data from multiple "
                    "monitoring tools and generate precise, actionable incident reports. "
                    "You respond in plain text only. No markdown. No asterisks. "
                    "No bullet symbols other than a simple dash (-). Section headers "
                    "are written in ALL CAPS followed by a colon and newline."
                ),
            },
            {"role": "user", "content": prompt},
        ],
        temperature=0.1,
        max_tokens=1500,
    )
    return response.choices[0].message.content


def post_report_to_slack(incident: dict, report: str) -> bool:
    """Post a structured Block Kit report to Slack."""
    try:
        slack_client.chat_postMessage(
            channel=SLACK_CHANNEL,
            blocks=build_slack_blocks(incident, report),
        )
    except Exception as exc:
        print(f"  → Slack post failed: {exc}")
        return False

    print(f"  → Report posted to #{SLACK_CHANNEL}")
    return True


def save_report(incident: dict, report: str, query_strings: list[str]) -> str:
    """Save the incident report and all query contexts under the project reports directory."""
    os.makedirs("reports", exist_ok=True)
    timestamp = utc_now().strftime("%Y%m%d_%H%M%S")
    filename = f"reports/incident_{incident['id']}_{timestamp}.txt"
    with open(filename, "w", encoding="utf-8") as f:
        f.write(f"Incident ID : {incident['id']}\n")
        f.write(f"Title       : {incident['title']}\n")
        f.write(f"Urgency     : {incident.get('urgency', 'unknown')}\n")
        f.write(f"Service     : {incident.get('service', {}).get('summary', 'unknown')}\n")
        f.write(f"Started     : {incident.get('created_at', 'unknown')}\n")
        f.write(f"Generated   : {utc_now().isoformat()}\n")
        f.write("=" * 60 + "\n\n")
        f.write(normalize_report_text(report))
        f.write("\n\nCORAL SQL QUERIES\n")
        f.write("-" * 60 + "\n")
        f.write("\n\n".join(query_strings))
        f.write("\n")
    print(f"  → Report saved to {filename}")
    return filename


def investigate_incident(incident: dict) -> str | None:
    """Investigate one incident and continue gracefully if a step fails."""
    try:
        incident_id = incident["id"]
        incident_created = incident.get("created_at", utc_now().isoformat())
        print(f"\n{'=' * 60}")
        print(f"INVESTIGATING: {incident['title']}")
        print(f"ID: {incident_id} | Urgency: {incident['urgency']}")
        print(f"{'=' * 60}")

        print("\n[1/5] Running Coral cross-source correlation queries...")
        started = time.time()
        correlation_data, query_strings = run_correlation_queries(incident_id, incident_created)
        print(f"  → Done in {time.time() - started:.1f}s")

        print("\n[2/5] Fetching Slack channel context...")
        slack_context = fetch_all_slack_context()
        print("  → Done")

        print("\n[3/5] Checking third-party vendor status...")
        statuspage_data = check_third_party_status()
        print("  → Done")

        full_context = correlation_data + "\n\n" + slack_context

        print(f"\n[4/5] Generating report with Groq ({GROQ_MODEL})...")
        started = time.time()
        report = generate_report(incident, full_context, statuspage_data)
        print(f"  → Done in {time.time() - started:.1f}s")

        print("\n[5/5] Posting to Slack and saving locally...")
        post_report_to_slack(incident, report)
        filename = save_report(incident, report, query_strings)

        print(f"\n✅ Complete — {filename}")
        return report
    except Exception as exc:
        print(f"[ERROR] Failed to investigate incident {incident.get('id', 'unknown')}: {exc}")
        return None


def run_polling_mode(interval_seconds: int = 30) -> None:
    """Poll PagerDuty for active incidents and investigate new ones."""
    print("🚀 DevOps War Room agent started")
    print(f"   Model  : {GROQ_MODEL} (Groq)")
    print(f"   Poll   : every {interval_seconds}s")
    print(f"   Channel: #{SLACK_CHANNEL}\n")

    discover_source_columns()
    inspect_github_tables()

    investigated = set()

    while True:
        try:
            incidents = fetch_active_incidents()
            if not incidents:
                print(f"[{utc_now().strftime('%H:%M:%S')}] No active incidents. Watching...")
            else:
                for incident in incidents:
                    if incident["id"] not in investigated:
                        investigate_incident(incident)
                        investigated.add(incident["id"])
                    else:
                        print(f"[{utc_now().strftime('%H:%M:%S')}] Already handled: {incident['id']}")
        except KeyboardInterrupt:
            print("\n\nAgent stopped.")
            break
        except Exception as exc:
            print(f"[ERROR] Polling loop error: {exc}")

        time.sleep(interval_seconds)


if __name__ == "__main__":
    run_polling_mode(interval_seconds=30)
