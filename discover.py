import os, json, re
import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv

load_dotenv()
SITE = os.environ["SITE_URL"]
API = os.environ["API_BASE"]
H = {"Authorization": f"Bearer {os.environ['API_TOKEN']}"}
os.makedirs("out", exist_ok=True)

def save(name, text):
    with open(f"out/{name}", "w", encoding="utf-8") as f:
        f.write(text)

# 1. OpenAPI spec (tells us every endpoint and field)
for path in ["/openapi.json", "/api/openapi.json", "/api/v1/openapi.json"]:
    r = requests.get(SITE + path, headers=H, timeout=30)
    print("OPENAPI", path, r.status_code)
    if r.status_code == 200:
        try:
            spec = r.json()
            save("openapi.json", json.dumps(spec, indent=2))
            print("\nENDPOINTS:")
            for p, methods in spec.get("paths", {}).items():
                print("  ", ", ".join(m.upper() for m in methods), p)
            print("\nACCOUNT SCHEMAS:")
            for n, s in spec.get("components", {}).get("schemas", {}).items():
                print("  ", n, "->", list(s.get("properties", {}).keys()))
            break
        except Exception as e:
            print("not json:", e)

# 2. Sample CRM accounts
r = requests.get(f"{API}/accounts?q=bellhaven", headers=H, timeout=30)
print("\nACCOUNTS status", r.status_code)
save("accounts_sample.json", r.text)
print(r.text[:2500])

# 3. Raw HTML of a list page and a detail page
r = requests.get(SITE + "/communities", timeout=30)
save("communities_page1.html", r.text)
r = requests.get(SITE + "/communities/bellhaven-of-maplewood", timeout=30)
save("detail_maplewood.html", r.text)
print("\nSaved HTML samples to out/")
