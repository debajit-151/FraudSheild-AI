import logging
from datetime import datetime
from typing import Dict, Any, List
from backend.models import AgentLog
from backend.services.graph_service import graph_instance

logger = logging.getLogger("pattern_agent")

class PatternMatcherAgent:
    def __init__(self):
        self.name = "Pattern Matcher Agent"

    async def process(self, state: Dict[str, Any]) -> Dict[str, Any]:
        """
        Executes graph-level checks to uncover structural fraud signatures
        such as circular transfers, shared account-device clusters, and fan-out/fan-in spikes.
        """
        tx = state["transaction"]
        sender = tx["sender_id"]
        receiver = tx["receiver_id"]
        device_id = tx["device_id"]

        log = lambda status, msg: state["agent_logs"].append(
            AgentLog(agent_name=self.name, status=status, message=msg, timestamp=datetime.utcnow().isoformat())
        )

        pattern_verdict = {
            "is_cycle": False,
            "cycle_path": [],
            "shared_devices_between_parties": False,
            "high_fan_out": False,
            "high_fan_in": False,
            "suspicion_score": 0.0,
            "flags": []
        }

        # 1. Cycle Detection (Circular money routing)
        # Check if receiver has a path back to sender (which means adding this transaction completes a cycle)
        cycle_path = graph_instance.find_transaction_cycle(sender, receiver, max_depth=4)
        if cycle_path:
            pattern_verdict["is_cycle"] = True
            pattern_verdict["cycle_path"] = cycle_path
            pattern_verdict["suspicion_score"] = max(pattern_verdict["suspicion_score"], 0.95)
            
            path_str = " -> ".join(cycle_path)
            pattern_verdict["flags"].append(f"Mule Ring Detected (Cycle: {path_str})")
            log("CRITICAL", f"Mule Ring detected! Cycle path: {path_str}")
        else:
            log("INFO", "No circular transaction loops detected in the immediate graph path.")

        # 2. Check if sender and receiver share the same device fingerprint
        # Query if receiver is connected to the sender's device_id in the graph
        shared_accounts_dev = graph_instance.get_shared_entity_accounts(device_id, "DEVICE")
        if receiver in shared_accounts_dev:
            pattern_verdict["shared_devices_between_parties"] = True
            pattern_verdict["suspicion_score"] = max(pattern_verdict["suspicion_score"], 0.70)
            pattern_verdict["flags"].append("Device co-location: Sender and Receiver are logged on the same physical device")
            log("WARNING", f"Co-location warning: Both {sender} and {receiver} have logged in from device {device_id}")

        # 3. Check Fan-In / Fan-Out Metrics
        sender_metrics = graph_instance.get_account_metrics(sender)
        receiver_metrics = graph_instance.get_account_metrics(receiver)

        # High Fan-Out: Sender sending to many accounts in a short duration
        if sender_metrics["out_degree"] > 6:
            pattern_verdict["high_fan_out"] = True
            pattern_verdict["suspicion_score"] = max(pattern_verdict["suspicion_score"], 0.50)
            pattern_verdict["flags"].append(f"High fan-out: Sender has out-degree of {sender_metrics['out_degree']}")
            log("WARNING", f"Sender {sender} shows high fan-out behavior (out-degree: {sender_metrics['out_degree']})")

        # High Fan-In: Receiver receiving from many accounts in a short duration (typical mule collection)
        if receiver_metrics["in_degree"] > 6:
            pattern_verdict["high_fan_in"] = True
            pattern_verdict["suspicion_score"] = max(pattern_verdict["suspicion_score"], 0.65)
            pattern_verdict["flags"].append(f"High fan-in: Receiver has in-degree of {receiver_metrics['in_degree']}")
            log("WARNING", f"Receiver {receiver} shows high fan-in behavior (in-degree: {receiver_metrics['in_degree']})")

        state["pattern_verdict"] = pattern_verdict
        return state
