import logging
from datetime import datetime
from typing import Dict, Any
from backend.models import AgentLog
from backend.services.redis_service import redis_instance
from backend.services.graph_service import graph_instance

logger = logging.getLogger("monitor_agent")

class TransactionMonitorAgent:
    def __init__(self):
        self.name = "Transaction Monitor Agent"

    async def process(self, state: Dict[str, Any]) -> Dict[str, Any]:
        """
        Ingests the transaction, registers it, updates velocity caches,
        and saves it to the topological graph.
        """
        tx = state["transaction"]
        tx_id = tx["transaction_id"]
        sender = tx["sender_id"]
        receiver = tx["receiver_id"]
        amount = tx["amount"]

        log = lambda status, msg: state["agent_logs"].append(
            AgentLog(agent_name=self.name, status=status, message=msg, timestamp=datetime.utcnow().isoformat())
        )

        log("INFO", f"Ingesting transaction {tx_id}. Amount: ₹{amount}. Sender: {sender}, Receiver: {receiver}")

        # 1. Basic limit checks
        if amount <= 0:
            log("CRITICAL", f"Invalid transaction amount: ₹{amount}")
            state["errors"].append("Invalid amount")
            return state

        # 2. Update sliding-window velocity counters in Redis
        # Increment velocity for sender (60-second window)
        vel_60s = redis_instance.incr_velocity(f"vel:60s:{sender}", window_seconds=60)
        log("INFO", f"Sender velocity check: {vel_60s} txns/minute")

        # 3. Add to topological graph database
        graph_instance.add_transaction_edge(sender, receiver, tx_id, amount, tx["timestamp"])
        graph_instance.link_account_attribute(sender, tx["vpa"], "VPA")
        graph_instance.link_account_attribute(sender, tx["device_id"], "DEVICE")
        graph_instance.link_account_attribute(sender, tx["ip_address"], "IP")
        
        # Link receiver attributes if they appear in transaction (e.g. assume they are linked to their VPA)
        # Note: receiver VPA isn't explicitly separated, but we can assume receiver has its own VPA
        # For this demo, we can just link sender to device/IP/VPA
        
        log("COMPLETED", f"Transaction logged in Graph DB. Topological relationships updated.")
        return state
