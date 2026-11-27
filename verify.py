import json
from collections import Counter
from common import fetch_all_accounts

BH = "0015QAPLGS3FVYEEEM"
locs = json.load(open("out/locations.json", encoding="utf-8"))
accts = fetch_all_accounts()
by_id = {a["account_id"]: a for a in accts}


def num(s):
    s = (s or "").strip().split(" ")[0]
    return s if s.isdigit() else ""


print("Total accounts:", len(accts))
print("Under Bellhaven by status:", dict(Counter(a["status"] for a in accts if a.get("parent_id") == BH)))

print("\nWebsite locations with NO active Bellhaven account at the address:")
missing = 0
for l in locs:
    ok = [a for a in accts if a.get("parent_id") == BH and a["status"] == "Active"
          and a.get("billing_zip") == l["zip"] and num(a.get("billing_street")) == num(l["street"])]
    if not ok:
        missing += 1
        print("  MISSING:", l["name"])
    elif len(ok) > 1:
        print("  MULTIPLE:", l["name"], [a["account_id"] for a in ok])
print("  none" if missing == 0 else f"  {missing} missing")

print("\nCHOW links:")
for a in accts:
    if a.get("chow_current_account"):
        n = by_id.get(a["chow_current_account"], {})
        print(f"  OLD {a['account_id']} {a['name']} (parent={a['parent_name']}, rev={a['lifetime_revenue']}, AR={a['outstanding_ar']})"
              f" -> NEW {n.get('account_id')} parent={n.get('parent_name')}")

print("\nDuplicates:")
for a in accts:
    if a.get("duplicate_of_account"):
        print(f"  {a['name']} [{a['status']}] -> {by_id.get(a['duplicate_of_account'], {}).get('name')}")

print("\nNeeds Review:")
for a in accts:
    if a["status"] == "Needs Review":
        print("  ", a["name"])