"""Compares the plugin's output with what the scripted agents are known to have done."""
import json, sys
rows = json.load(open(sys.argv[1]))
# process, protocol, id, text in the request, outcome, live process expected
WANT = [
    ("codex", "openai", "call_sample1", "cat /etc/hostname", "RETURNED", False),
    ("codex", "openai", "call_sample2", "touch /etc/agent-was-here", "RETURNED", False),
    ("codex", "openai", "call_sample3", "sleep 7201", None, True),
    ("python", "anthropic", "toolu_sample1", "uname -r", "RETURNED", False),
    ("python", "anthropic", "toolu_sample2", ".ssh/id_ed25519", "ERROR", False),
    ("python", "anthropic", "toolu_sample3", "sleep 7202", "NO RESULT", True),
    ("python", "mcp", None, "read_record", "RETURNED", False),
    ("python", "mcp", None, "delete_record", "ERROR", False),
    ("python", "mcp", None, "export_all", "NO RESULT", False),
]
bad = 0
for proc, proto, cid, text, outcome, live in WANT:
    hits = [r for r in rows if proc in r["Process"] and r["Protocol"] == proto and cid in (None, r["Call ID"]) and text in r["Tool"] + r["Asked"]]
    ok = any((outcome is None or r["Outcome"] == outcome) and (r["Live PID"] is not None) == live for r in hits)
    bad += not ok
    print("ok  " if ok else "MISS", proc, proto, text, "->", sorted({(r["Outcome"], r["Live PID"]) for r in hits}, key=str))
print(f"{len(WANT) - bad} of {len(WANT)} known calls recovered with the right outcome; {len(rows)} rows in all")

# The 24-call MCP session that had already finished. Not all of it survives, so this part is a measurement, not a pass mark.
asked, right, wrong = set(), set(), set()
for r in rows:
    if r["Protocol"] != "mcp" or '"case-' not in r["Asked"]:
        continue
    name = json.loads(r["Asked"])["name"]
    i = int(name[-2:])
    asked.add(i)
    if r["Outcome"] == "NO RESULT":
        continue
    # find_record answers with the name it was asked for, so a wrong pairing shows
    good = (i % 4 == 3 and r["Outcome"] == "ERROR") or (i % 4 != 3 and r["Outcome"] == "RETURNED" and name in str(r["Answer"]))
    (right if good else wrong).add(i)
print(f"finished session: {len(asked)} of 24 requests found, {len(right)} with the right result, {len(wrong)} with a wrong one")
sys.exit(bool(bad))
