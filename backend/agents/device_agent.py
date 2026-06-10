import json
import logging
from datetime import datetime
from typing import Dict, Any, List
from backend.models import AgentLog
from backend.services.redis_service import redis_instance
from backend.services.db_service import db_instance
from backend.services.graph_service import graph_instance

logger = logging.getLogger("device_agent")

class DeviceIntelligenceAgent:
    def __init__(self):
        self.name = "Device Intelligence Agent"

    async def process(self, state: Dict[str, Any]) -> Dict[str, Any]:
        """
        Inspects device parameters, IP address, and tracks device-sharing metrics.
        """
        tx = state["transaction"]
        device_id = tx["device_id"]
        ip_address = tx["ip_address"]
        sender = tx["sender_id"]

        log = lambda status, msg: state["agent_logs"].append(
            AgentLog(agent_name=self.name, status=status, message=msg, timestamp=datetime.utcnow().isoformat())
        )

        device_verdict = {
            "device_blacklisted": False,
            "ip_blacklisted": False,
            "shared_accounts_count": 0,
            "suspicion_score": 0.0,
            "flags": []
        }

        # 1. Check Blacklists
        dev_black = db_instance.is_blacklisted(device_id)
        if dev_black:
            device_verdict["device_blacklisted"] = True
            device_verdict["suspicion_score"] = max(device_verdict["suspicion_score"], 1.0)
            device_verdict["flags"].append(f"Blacklisted Device: {dev_black['reason']}")
            log("CRITICAL", f"Device {device_id} is blacklisted! Reason: {dev_black['reason']}")

        ip_black = db_instance.is_blacklisted(ip_address)
        if ip_black:
            device_verdict["ip_blacklisted"] = True
            device_verdict["suspicion_score"] = max(device_verdict["suspicion_score"], 0.8)
            device_verdict["flags"].append(f"Blacklisted IP: {ip_black['reason']}")
            log("WARNING", f"IP address {ip_address} is blacklisted! Reason: {ip_black['reason']}")

        # 2. Track device-sharing velocity (Device Harvesting)
        # Fetch current set of accounts sharing this device
        cache_key = f"device:accounts:{device_id}"
        cached_val = redis_instance.get(cache_key)
        
        shared_accounts = []
        if cached_val:
            try:
                shared_accounts = json.loads(cached_val)
            except Exception:
                shared_accounts = []

        if sender not in shared_accounts:
            shared_accounts.append(sender)
            redis_instance.set(cache_key, json.dumps(shared_accounts), ex=86400) # Cache for 24h

        device_verdict["shared_accounts_count"] = len(shared_accounts)
        
        # Link in topological graph for deep query
        graph_instance.link_account_attribute(sender, device_id, "DEVICE")

        # Evaluate device sharing risk
        if len(shared_accounts) >= 5:
            device_verdict["suspicion_score"] = max(device_verdict["suspicion_score"], 0.9)
            device_verdict["flags"].append(f"Critical device harvesting: {len(shared_accounts)} accounts logged on this device")
            log("CRITICAL", f"Device {device_id} is shared by {len(shared_accounts)} distinct accounts in 24 hours!")
        elif len(shared_accounts) >= 3:
            device_verdict["suspicion_score"] = max(device_verdict["suspicion_score"], 0.5)
            device_verdict["flags"].append(f"Shared device warning: {len(shared_accounts)} accounts logged on this device")
            log("WARNING", f"Device {device_id} is shared by {len(shared_accounts)} distinct accounts.")
        else:
            log("INFO", f"Device fingerprint healthy. Linked accounts count: {len(shared_accounts)}")

        state["device_verdict"] = device_verdict
        return state
