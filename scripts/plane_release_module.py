"""Create the Plane release module ``vX.Y.Z`` and attach the shipped issues.

plane-cli 0.2.4 has no modules command, but its plane-sdk does. Idempotent.

    uv run --no-project --with plane-cli==0.2.4 python scripts/plane_release_module.py v0.19.0 66 67

Arguments after the version are SCRAPEFOLD sequence numbers.
"""

import datetime
import sys

from plane.models.modules import CreateModule
from plane_cli.client import get_client
from plane_cli.config import load_config

PROJECT = ("39ce4ed6-d9a8-4493-a7a2-8066268f3ac1", "SCRAPEFOLD", "Scrapefold")

version, seqs = sys.argv[1], {int(s) for s in sys.argv[2:]}
cfg = load_config()
c = get_client(cfg)
ws, pid = cfg.workspace_slug, PROJECT[0]
proj = c.projects.retrieve(ws, pid)
assert (proj.id, proj.identifier, proj.name) == PROJECT, f"wrong project: {proj.identifier}"

issues, cursor = {}, None
while True:
    page = c.work_items.list(
        ws, pid, params={"per_page": 100, **({"cursor": cursor} if cursor else {})}
    )
    issues.update({i.sequence_id: i.id for i in page.results})
    if not page.next_page_results:
        break
    cursor = page.next_cursor
missing = seqs - issues.keys()
assert not missing, f"no such issues: {sorted(missing)}"

mid = next((m.id for m in c.modules.list(ws, pid).results if m.name == version), None)
if not mid:
    mid = c.modules.create(
        ws,
        pid,
        CreateModule(
            name=version,
            description=f"https://github.com/Mihailorama/scrapefold/releases/tag/{version}",
            target_date=datetime.date.today().isoformat(),
            status="completed",
        ),
    ).id
c.modules.add_work_items(ws, pid, mid, [issues[s] for s in seqs])
got = {i.id for i in c.modules.list_work_items(ws, pid, mid).results}
ok = all(issues[s] in got for s in seqs)
print(f"{version}: module {mid}, issues {sorted(seqs)} {'attached' if ok else 'NOT attached'}")
sys.exit(0 if ok else 1)
