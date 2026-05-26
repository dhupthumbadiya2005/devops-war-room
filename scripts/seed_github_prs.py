import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "reports"


def seed_demo_prs() -> Path:
    """Write deterministic demo GitHub PR context for the hackathon flow."""
    DATA_DIR.mkdir(exist_ok=True)
    merged_at = datetime.now(UTC) - timedelta(minutes=14)
    output_path = DATA_DIR / "demo_github_prs.json"
    payload = [
        {
            "number": 2847,
            "title": "Refactor payment gateway timeout config",
            "author": "alex.dev",
            "merged_at": merged_at.isoformat(),
            "risk": "Changed payment gateway timeout from 30s to 5s",
        },
        {
            "number": 2848,
            "title": "Upgrade stripe-python SDK from 5.4 to 7.0",
            "author": "alex.dev",
            "merged_at": (merged_at + timedelta(minutes=2)).isoformat(),
            "risk": "Payment dependency changed near incident window",
        },
    ]
    output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return output_path


if __name__ == "__main__":
    path = seed_demo_prs()
    print(f"Seeded demo GitHub PR context at {path}")
