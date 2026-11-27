import datetime
import json
import sqlite3
from flask import Flask, redirect, render_template_string, request
from apply_changes import apply_proposal

app = Flask(__name__)
DB = "sync.db"

PAGE = """
<!doctype html><title>Bellhaven Review</title>
<style>
body{font-family:Segoe UI,Arial,sans-serif;margin:24px;background:#f5f6f8;color:#222}
.tabs a{margin-right:14px;text-decoration:none;color:#0b5;font-weight:600}
.tabs a.on{color:#000;border-bottom:3px solid #0b5}
.card{background:#fff;border-radius:8px;padding:14px 18px;margin:14px 0;box-shadow:0 1px 3px #0002}
.badge{display:inline-block;padding:2px 8px;border-radius:10px;color:#fff;font-size:12px;margin-right:8px}
.CREATE{background:#2a7}.UPDATE{background:#37c}.REPARENT{background:#c60}.DUPLICATE{background:#808}
.CHOW_LINK{background:#a33}.ORPHAN{background:#777}
table{border-collapse:collapse;margin:8px 0}td,th{border:1px solid #ddd;padding:4px 10px;font-size:13px;text-align:left}
.warn{background:#fff3cd;padding:6px 10px;border-radius:5px;margin:6px 0}
.sop{background:#e8f0fe;padding:6px 10px;border-radius:5px;margin:6px 0}
button{padding:7px 16px;border:0;border-radius:5px;color:#fff;font-weight:600;cursor:pointer;margin-right:8px}
.ok{background:#1a7f37}.no{background:#b3261e}
pre{background:#f0f0f0;padding:8px;overflow:auto;font-size:12px}
</style>
<h2>Bellhaven CRM Sync &mdash; Review Queue</h2>
{% if msg %}<div class="sop">{{msg}}</div>{% endif %}
<div class="tabs">
{% for s in ['pending','applied','rejected','failed','stale'] %}
<a class="{{'on' if s==status else ''}}" href="/?status={{s}}">{{s}} ({{counts.get(s,0)}})</a>
{% endfor %}
</div>
{% for p in items %}
<div class="card">
  <span class="badge {{p.kind}}">{{p.kind}}</span><b>{{p.title}}</b>
  {% if p.evidence.reason %}<p>{{p.evidence.reason}}</p>{% endif %}
  {% if p.evidence.sop_route %}<div class="sop"><b>Billing SOP:</b> {{p.evidence.sop_route}}</div>{% endif %}
  {% for w in p.evidence.get('warnings',[]) %}<div class="warn">&#9888; {{w}}</div>{% endfor %}
  <table><tr><th>Field</th><th>Current CRM</th><th>Proposed</th></tr>
  {% for k,v in p.changes.items() %}
    {% if k not in ['created_by_candidate'] %}
    <tr><td>{{k}}</td><td>{{ (p.evidence.get('crm') or {}).get(k,'(new)') }}</td><td>{{v}}</td></tr>{% endif %}
  {% endfor %}</table>
  {% if p.evidence.signals %}<div>Match evidence: {{p.evidence.signals}}</div>{% endif %}
  <details><summary>Website vs CRM evidence</summary>
    <b>Website</b><pre>{{p.evidence.get('website')|tojson(indent=2)}}</pre>
    <b>CRM account</b><pre>{{p.evidence.get('crm')|tojson(indent=2)}}</pre>
  </details>
  {% if p.result %}<div class="sop">Result: {{p.result}}</div>{% endif %}
  {% if p.status in ['pending','failed'] %}
  <form method="post" action="/decide/{{p.id}}">
    <button class="ok" name="action" value="approve">Approve &amp; write to CRM</button>
    <button class="no" name="action" value="reject">Reject</button>
  </form>{% endif %}
</div>
{% else %}<p>Nothing here.</p>{% endfor %}
"""


def db():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    return con


@app.route("/")
def index():
    status = request.args.get("status", "pending")
    con = db()
    counts = dict(con.execute("SELECT status, COUNT(*) FROM proposals GROUP BY status").fetchall())
    rows = con.execute("SELECT * FROM proposals WHERE status=? ORDER BY kind, id", (status,)).fetchall()
    con.close()
    items = []
    for r in rows:
        d = dict(r)
        d["changes"] = json.loads(d["changes"])
        d["evidence"] = json.loads(d["evidence"])
        items.append(d)
    return render_template_string(PAGE, items=items, status=status, counts=counts, msg=request.args.get("msg"))


@app.route("/decide/<int:pid>", methods=["POST"])
def decide(pid):
    action = request.form["action"]
    con = db()
    row = con.execute("SELECT * FROM proposals WHERE id=?", (pid,)).fetchone()
    if row is None or row["status"] not in ("pending", "failed"):
        con.close()
        return redirect("/?msg=Already+decided")
    now = datetime.datetime.now().isoformat(timespec="seconds")
    if action == "reject":
        con.execute("UPDATE proposals SET status='rejected', decided_at=? WHERE id=?", (now, pid))
        msg = "Rejected"
    else:
        p = dict(row)
        p["changes"] = json.loads(p["changes"])
        p["evidence"] = json.loads(p["evidence"])
        try:
            result = apply_proposal(p)
            con.execute("UPDATE proposals SET status='applied', result=?, decided_at=? WHERE id=?", (result, now, pid))
            msg = "Applied: " + result
        except Exception as e:
            con.execute("UPDATE proposals SET status='failed', result=?, decided_at=? WHERE id=?", (str(e), now, pid))
            msg = "FAILED: " + str(e)
    con.commit()
    con.close()
    return redirect("/?msg=" + msg.replace(" ", "+")[:300])


if __name__ == "__main__":
    app.run(port=5000, debug=False)