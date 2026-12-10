
import os
import requests
from dotenv import load_dotenv

load_dotenv()

url = os.getenv("DISCORD_WEBHOOK_URL")

if not url:
    raise SystemExit("Missing Discord webhook URL.")

payload = {
    "username": "Trading Echo",
    "embeds": [{
        "title": "Trading Echo | System Online",
        "description": (
            "Discord connection successful.\n"
            "Supertrend scanner initializing."
        ),
        "color": 5763719,
        "fields": [
            {
                "name": "System Status",
                "value": "Online",
                "inline": True
            },
            {
                "name": "Trading Mode",
                "value": "Alerts Only",
                "inline": True
            }
        ],
        "footer": {
            "text": "Trading Echo | Automated Trading Systems"
        }
    }]
}

try:
    response = requests.post(url, json=payload, timeout=15)
    if response.status_code in (200, 204):
        print("SUCCESS: Discord notification sent!")
    else:
        print(f"FAILED: HTTP {response.status_code}")
except requests.RequestException:
    print("FAILED: Check your network connection.")
