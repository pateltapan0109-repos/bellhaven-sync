import json
import sqlite3

accounts = json.load(open("out/accounts.json", encoding="utf-8"))
con = sqlite3.connect("sync.db")
con.row_factory = sqlite3.Row
lines = []


def line(a):
    return (f"{a['account_id']} | {a['name']} | parent={a.get('parent_name')} | status={a.get('status')} | "
            f"rev={a.get('lifetime_revenue')} AR={a.get('outstanding_ar')} | "
            f"{a.get('billing_street')}, {a.get('billing_city')}, {a.get('billing_state')} {a.get('billing_zip')} | "
            f"care={a.get('care_type')} | dup_of={a.get('duplicate_of_account')} | chow={a.get('chow_current_account')}")


for r in con.execute("SELECT * FROM proposals WHERE status='pending' ORDER BY kind, id"):
    ch = json.loads(r["changes"])
    ev = json.loads(r["evidence"])
    lines.append("=" * 100)
    lines.append(f"#{r['id']} [{r['kind']}] {r['title']}")
    w = ev.get("website")
    if w:
        lines.append(f"  WEBSITE : {w['name']} | {w['street']}, {w['city']}, {w['state']} {w['zip']}")
    if ev.get("crm"):
        lines.append("  CRM     : " + line(ev["crm"]))
    if ev.get("survivor"):
        lines.append("  SURVIVOR: " + line(ev["survivor"]))
    if ev.get("sop_route"):
        lines.append("  SOP     : " + ev["sop_route"])
    for x in ev.get("warnings", []):
        lines.append("  WARNING : " + x)
    lines.append("  CHANGES : " + str({k: v for k, v in ch.items() if k != "created_by_candidate"}))
    if r["kind"] == "CREATE" and w:
        lines.append("  Existing CRM rows in same city or with the city in the name:")
        key = w["city"].lower()
        hits = [a for a in accounts
                if (a.get("billing_city") or "").lower() == key or key in (a.get("name") or "").lower()]
        for a in hits:
            lines.append("    - " + line(a))
        if not hits:
            lines.append("    (none)")

lines.append("")
lines.append("=" * 100)
lines.append("ALL ACCOUNTS NOT UNDER THE BELLHAVEN PARENT THAT MENTION BELLHAVEN IN THE NAME:")
for a in accounts:
    if "bellhaven" in (a.get("name") or "").lower() and a.get("parent_id") != "0015QAPLGS3FVYEEEM":
        lines.append("  - " + line(a))

with open("out/audit.txt", "w", encoding="utf-8") as f:
    f.write("\n".join(lines))
print("Wrote out/audit.txt with", len(lines), "lines")