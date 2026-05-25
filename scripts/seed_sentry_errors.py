import sentry_sdk
import time
import os
from dotenv import load_dotenv

load_dotenv()

sentry_sdk.init(
    dsn=os.getenv("SENTRY_DSN"),
    traces_sample_rate=1.0,
    environment="production",
    release="payment-service@2.4.1",
)

errors = [
    {
        "type": "ConnectionTimeout",
        "message": "gateway.stripe.com timed out after 5000ms — reduced timeout config",
        "repeat": 12
    },
    {
        "type": "PaymentProcessingException",
        "message": "upstream service unavailable — connection refused on port 443",
        "repeat": 8
    },
    {
        "type": "DatabaseConnectionError",
        "message": "too many connections to PostgreSQL — pool exhausted after config change",
        "repeat": 5
    },
    {
        "type": "GatewayTimeoutError",
        "message": "payment gateway did not respond within SLA — timeout 5000ms exceeded",
        "repeat": 15
    },
]

print("Sending errors to Sentry...")

for error in errors:
    for i in range(error["repeat"]):
        try:
            raise Exception(f"{error['type']}: {error['message']}")
        except Exception as e:
            sentry_sdk.capture_exception(e)
        time.sleep(0.2)
    print(f"Sent {error['repeat']}x → {error['type']}")

sentry_sdk.flush()
print("\nDone. Check your Sentry dashboard in about 30 seconds.")