import requests
import holo.config
from holo import schedule as s

r = requests.get(f"https://api.notion.com/v1/data_sources/{s.NOTION_SOURCE}",
                 headers={"Authorization": f"Bearer {s.NOTION_TOKEN}",
                          "Notion-Version": "2025-09-03"}, timeout=10)
print("status:", r.status_code)
if r.ok:
    for name, p in r.json()["properties"].items():
        print(f"  {name}: {p['type']}")
else:
    print(r.text[:300])
