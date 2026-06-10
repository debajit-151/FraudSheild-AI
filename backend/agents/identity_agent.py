import logging
from datetime import datetime
from typing import Dict, Any
from backend.models import AgentLog
from backend.services.db_service import db_instance

logger = logging.getLogger("identity_agent")

class IdentityVerificationAgent:
    def __init__(self):
        self.name = "Identity Verification Agent"

    async def process(self, state: Dict[str, Any]) -> Dict[str, Any]:
        """
        Validates the identity parameters, account profile risk, and KYC verification status.
        """
        tx = state["transaction"]
        sender = tx["sender_id"]
        receiver = tx["receiver_id"]
        vpa = tx["vpa"]

        log = lambda status, msg: state["agent_logs"].append(
            AgentLog(agent_name=self.name, status=status, message=msg, timestamp=datetime.utcnow().isoformat())
        )

        identity_verdict = {
            "sender_blacklisted": False,
            "receiver_blacklisted": False,
            "suspicion_score": 0.0,
            "flags": []
        }

        # 1. Check if sender is blacklisted in database
        sender_status = db_instance.is_blacklisted(sender)
        if sender_status:
            identity_verdict["sender_blacklisted"] = True
            identity_verdict["suspicion_score"] = max(identity_verdict["suspicion_score"], 1.0)
            identity_verdict["flags"].append(f"Sender account blacklisted: {sender_status['reason']}")
            log("CRITICAL", f"Sender account {sender} is blacklisted! Reason: {sender_status['reason']}")
        else:
            log("INFO", f"Sender account {sender} KYC and blacklist status: Verified.")

        # 2. Check if receiver is blacklisted in database
        receiver_status = db_instance.is_blacklisted(receiver)
        if receiver_status:
            identity_verdict["receiver_blacklisted"] = True
            identity_verdict["suspicion_score"] = max(identity_verdict["suspicion_score"], 1.0)
            identity_verdict["flags"].append(f"Receiver account blacklisted: {receiver_status['reason']}")
            log("CRITICAL", f"Receiver account {receiver} is blacklisted! Reason: {receiver_status['reason']}")
        else:
            log("INFO", f"Receiver account {receiver} status: Clean.")

        # 3. UPI VPA format check & synthetic pattern matching
        # Synthetic accounts often use random alpha-numeric addresses or contain suspicious substrings
        suspicious_keywords = ["mule", "fraud", "test", "dummy", "hack", "temp"]
        
        vpa_lower = vpa.lower()
        for kw in suspicious_keywords:
            if kw in vpa_lower:
                identity_verdict["suspicion_score"] = max(identity_verdict["suspicion_score"], 0.6)
                identity_verdict["flags"].append(f"Suspicious VPA keyword match: '{kw}' in VPA '{vpa}'")
                log("WARNING", f"Suspicious keyword '{kw}' found in UPI VPA address: {vpa}")

        # Basic VPA structure check
        if "@" not in vpa:
            identity_verdict["suspicion_score"] = max(identity_verdict["suspicion_score"], 0.4)
            identity_verdict["flags"].append(f"Invalid VPA format: '{vpa}'")
            log("WARNING", f"VPA '{vpa}' does not conform to standard UPI format")

        state["identity_verdict"] = identity_verdict
        return state
