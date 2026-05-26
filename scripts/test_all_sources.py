import subprocess
import sys

pass_count = 0
fail_count = 0


def run(sql, label):
    """Run a coral sql query and report success/failure."""
    global pass_count, fail_count
    result = subprocess.run(
        ["coral", "sql", sql],
        capture_output=True, text=True, timeout=15
    )
    ok = result.returncode == 0 and result.stderr == ""
    status = "✅" if ok else "❌"
    print(f"{status} {label}")
    if not ok:
        print(f"   Output: {result.stdout[:200]}")
        print(f"   Error:  {result.stderr[:200]}")
        fail_count += 1
    else:
        lines = result.stdout.strip().split('\n')
        print(f"   Rows returned: {len(lines) - 2}")
        pass_count += 1
    print()


print("=== Source Diagnostic ===\n")

run("SELECT id, title FROM pagerduty.incidents WHERE status = 'triggered' LIMIT 3",
    "PagerDuty — triggered incidents")

run("SELECT table_name FROM coral.tables WHERE schema_name = 'github'",
    "GitHub — available tables")

run("SELECT title, merged_at FROM github.pulls WHERE owner = 'dhupthumbadiya2005' AND repo = 'demo-payment-service' LIMIT 3",
    "GitHub — pull requests")

# ── Slack tests (Coral table function with hardcoded channel IDs) ───────
run(
    "SELECT id, name, num_members FROM slack.channels "
    "WHERE is_archived = false ORDER BY num_members DESC LIMIT 5",
    "Slack — channels table"
)

run(
    "SELECT text, ts FROM slack.messages(channel => 'C0B5WAQU8UW') "
    "LIMIT 3",
    "Slack — #incidents messages"
)

run(
    "SELECT text, ts FROM slack.messages(channel => 'C0B621GA3A8') "
    "LIMIT 3",
    "Slack — #deploys messages"
)

# ── Sentry ──────────────────────────────────────────────────────────────
run("SELECT column_name FROM coral.columns WHERE schema_name = 'sentry' AND table_name = 'issues'",
    "Sentry — available columns")

run("SELECT title, status FROM sentry.issues LIMIT 3",
    "Sentry — issues")

# ── Grafana ─────────────────────────────────────────────────────────────
run("SELECT column_name FROM coral.columns WHERE schema_name = 'grafana' AND table_name = 'alert_rules'",
    "Grafana — available columns")

run("SELECT * FROM grafana.alert_rules LIMIT 3",
    "Grafana — alert rules")

# ── Statuspage ──────────────────────────────────────────────────────────
run("SELECT indicator, description FROM statuspage.status",
    "Statuspage — overall status")

print("=" * 40)
print(f"Results: {pass_count} passed, {fail_count} failed")
if fail_count == 0:
    print("All sources healthy — agent ready for demo")
else:
    print("Fix failing sources before running demo")
