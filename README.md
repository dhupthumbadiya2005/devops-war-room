![Hackathon](https://img.shields.io/badge/Pirates_of_the_Coral--bean-2025-blue)
![License](https://img.shields.io/badge/license-MIT-green)
![Coral](https://img.shields.io/badge/powered_by-Coral_SQL-orange)

# DevOps War Room — Autonomous Incident Commander

## What it does

DevOps War Room detects production alerts from PagerDuty automatically, runs one Coral SQL cross-source JOIN across 5 sources simultaneously, generates a structured root-cause report in under 30 seconds, posts the report to Slack, and displays it in a web dashboard. It also checks third-party vendor status through a custom Statuspage source spec so responders can quickly separate internal regressions from external vendor outages.

## Architecture

```text
Production Alert (PagerDuty)
         ↓
   Agent detects trigger
         ↓
   Coral SQL JOIN query
   ┌─────┴──────┐
   │  5 sources │
   │  in one    │
   │  query     │
   └─────┬──────┘
PagerDuty │ GitHub │ Sentry │ Slack │ Grafana
         ↓
  Unified result table
         ↓
  + Statuspage check
  (custom source spec)
         ↓
  Groq llama-3.3-70b
  generates report
         ↓
  Slack + Dashboard
```

## Sources

| Source | Type | What it provides | Auth required |
|--------|------|------------------|---------------|
| PagerDuty | Bundled Coral source | Triggered incidents, urgency, service metadata | Yes |
| GitHub | Bundled Coral source | Pull requests, commits, authors, merge timestamps | Yes |
| Sentry | Bundled Coral source | Issues, error titles, first-seen time, event counts | Yes |
| Slack | Bundled Coral source | Incident-channel messages and responder context | Yes |
| Grafana | Bundled Coral source | Alert rules, alert state, dashboard signal | Yes |
| Statuspage | Custom source spec, public API | Vendor status, components, incidents, maintenance | No |

## Setup

1. Clone the repo.

```bash
git clone <repo-url>
cd devops-war-room
```

2. Install Python dependencies.

```bash
pip install -r requirements.txt
```

3. Copy `.env.example` to `.env` and fill in credentials.

```bash
cp .env.example .env
```

4. Add Coral sources for the six data sources.

The official Coral quickstart uses `coral source add --interactive <source>` for bundled sources. Add the bundled sources:

```bash
coral source add --interactive pagerduty
coral source add --interactive github
coral source add --interactive sentry
coral source add --interactive slack
coral source add --interactive grafana
```

Add the custom Statuspage source:

```bash
STATUSPAGE_BASE_URL="https://status.openai.com" \
  coral source add --file ./sources/statuspage/manifest.yaml
```

Check what Coral registered:

```bash
coral sql "SELECT DISTINCT schema_name FROM coral.tables"
```

5. Run the demo.

```bash
bash scripts/run_demo.sh
```

## Custom Source: Statuspage

The Statuspage source spec adds public Atlassian Statuspage APIs to Coral so the agent can detect third-party outages during incident triage. That matters because many production incidents look internal until responders check vendor health; this source lets the agent query vendor status, degraded components, active incidents, and maintenance windows beside PagerDuty, GitHub, Sentry, Slack, and Grafana. PR: https://github.com/withcoral/coral/pulls

## Built for

Pirates of the Coral-bean Hackathon — May 2025  
WeMakeDevs × Coral
