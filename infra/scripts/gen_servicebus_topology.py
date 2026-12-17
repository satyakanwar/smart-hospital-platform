"""Generate Bicep parameters for Service Bus topics/subscriptions from events/topology.yaml.

Each subscription gets a SQL filter on the event_type application property, a max delivery
count of 10 and dead-lettering on expiry and filter evaluation errors.
"""
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    topo = yaml.safe_load((ROOT / "events" / "topology.yaml").read_text())
    topics = []
    for name in topo["topics"]:
        subs = []
        for subscriber, by_topic in topo["subscriptions"].items():
            if name in by_topic:
                events = ", ".join(f"'{e}'" for e in by_topic[name])
                subs.append({"name": subscriber, "filter": f"event_type IN ({events})"})
        topics.append({"name": name, "subscriptions": subs})
    out = ROOT / "infra" / "bicep" / "parameters" / "servicebus-topology.json"
    content = json.dumps({"topics": topics}, indent=2) + "\n"
    if "--check" in sys.argv:
        if not out.exists() or out.read_text() != content:
            raise SystemExit("servicebus-topology.json is stale: run python infra/scripts/gen_servicebus_topology.py")
        print("Service Bus topology up to date")
        return
    out.write_text(content)
    print(f"wrote {out.relative_to(ROOT)}: {len(topics)} topics, "
          f"{sum(len(t['subscriptions']) for t in topics)} subscriptions")


if __name__ == "__main__":
    main()
