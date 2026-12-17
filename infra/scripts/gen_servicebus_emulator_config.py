"""Generate the Azure Service Bus emulator Config.json from events/topology.yaml."""
import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
topo = yaml.safe_load((ROOT / "events" / "topology.yaml").read_text())
topics = []
for name in topo["topics"]:
    subs = []
    for subscriber, by_topic in topo["subscriptions"].items():
        if name in by_topic:
            subs.append({"Name": subscriber, "Properties": {"DeadLetteringOnMessageExpiration": True,
                                                            "DefaultMessageTimeToLive": "PT1H", "LockDuration": "PT1M",
                                                            "MaxDeliveryCount": 10, "RequiresSession": False},
                         "Rules": [{"Name": "event-types", "Properties": {"FilterType": "Sql", "SqlFilter": {
                             "SqlExpression": "event_type IN (" + ", ".join(f"'{e}'" for e in by_topic[name]) + ")"}}}]})
    topics.append({"Name": name, "Properties": {"DefaultMessageTimeToLive": "PT1H", "DuplicateDetectionHistoryTimeWindow":
                                                "PT20S", "RequiresDuplicateDetection": True}, "Subscriptions": subs})
cfg = {"UserConfig": {"Namespaces": [{"Name": "sbemulatorns", "Queues": [], "Topics": topics}],
                      "Logging": {"Type": "File"}}}
out = ROOT / "infra" / "docker" / "servicebus-emulator-config.json"
out.write_text(json.dumps(cfg, indent=2))
print(f"wrote {out.relative_to(ROOT)}")
