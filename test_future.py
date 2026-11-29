

import os
import requests
from datetime import date, timedelta
from dotenv import load_dotenv

load_dotenv()

API_KEY = os.getenv("AVIATIONSTACK_API_KEY")

url = "https://api.aviationstack.com/v1/flightsFuture"

# Search for tomorrow's flights
future_date = (date.today() + timedelta(days=1)).isoformat()

params = {
    "access_key": API_KEY,
    "iataCode": "BLR",
    "type": "departure",
    "date": future_date
}

try:
    response = requests.get(
        url,
        params=params,
        timeout=30
    )

    print("Status Code:", response.status_code)
    print("Search Airport: BLR")
    print("Search Date:", future_date)
    print("\nAPI Response:")

    print(response.json())

except requests.exceptions.RequestException as error:
    print("Request failed:", error)
