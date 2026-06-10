import logging
import uuid
import asyncio
from datetime import datetime
from typing import Dict, Any
from backend.models import AgentLog, TransactionAnalysisResult, Alert
from backend.services.db_service import db_instance
from backend.services.graph_service import graph_instance
from backend.ml.gnn_model import gnn_manager

logger = logging.getLogger("decision_agent")

class DecisionAgent:
    def __init__(self):
        self.name = "Decision Agent"

    async def process(self, state: Dict[str, Any]) -> Dict[str, Any]:
        """
        Consolidates reports from all agents, saves transaction and alert history,
        implements automated blocks/blacklisting, and triggers GNN model retraining.
        """
        tx = state["transaction"]
        tx_id = tx["transaction_id"]
        sender = tx["sender_id"]
        receiver = tx["receiver_id"]
        amount = tx["amount"]

        log = lambda status, msg: state["agent_logs"].append(
            AgentLog(agent_name=self.name, status=status, message=msg, timestamp=datetime.utcnow().isoformat())
        )

        ml_verdict = state.get("ml_verdict", {})
        unified_risk = ml_verdict.get("unified_risk", 0.2)
        explanation = ml_verdict.get("explanation", "Transaction approved.")

        # 1. Determine final decision based on risk thresholds
        if unified_risk >= 0.80:
            decision = "BLOCKED"
        elif unified_risk >= 0.40:
            decision = "REVIEW"
        else:
            decision = "APPROVED"

        log("INFO", f"Determined final decision: {decision} with risk score: {unified_risk:.2%}")

        # 2. Blacklisting logic: automatically block chronic fraudsters
        device_verdict = state.get("device_verdict", {})
        pattern_verdict = state.get("pattern_verdict", {})

        if decision == "BLOCKED":
            reason = "High risk transaction score."
            if pattern_verdict.get("is_cycle"):
                reason = "Involved in circular transaction ring (mule account)."
                db_instance.blacklist_entity(sender, "ACCOUNT", reason)
                db_instance.blacklist_entity(receiver, "ACCOUNT", "Counterparty in circular transaction ring.")
                log("CRITICAL", f"Blacklisted account {sender} and receiver {receiver} due to active mule ring.")

            if device_verdict.get("shared_accounts_count", 0) >= 5:
                reason = "Device shared by too many accounts (device harvesting)."
                db_instance.blacklist_entity(tx["device_id"], "DEVICE", reason)
                db_instance.blacklist_entity(sender, "ACCOUNT", "Accessing from harvested device.")
                log("CRITICAL", f"Blacklisted device {tx['device_id']} and account {sender} due to device harvesting.")

            # Insert alert in database
            alert_id = f"ALT-{uuid.uuid4().hex[:8].upper()}"
            alert_payload = {
                "alert_id": alert_id,
                "transaction_id": tx_id,
                "sender_id": sender,
                "receiver_id": receiver,
                "amount": amount,
                "risk_score": unified_risk,
                "decision": decision,
                "reason": explanation,
                "timestamp": datetime.utcnow().isoformat()
            }
            db_instance.insert_alert(alert_payload)
            state["alert"] = alert_payload
            log("WARNING", f"Alert created: {alert_id} for transaction {tx_id}")

        # 3. Save detailed transaction history to SQLite / PostgreSQL
        # Extract neighborhood graph to show in the UI around this transaction
        graph_ctx = graph_instance.get_neighborhood_graph([sender, receiver], depth=2)
        
        db_instance.insert_transaction(
            tx=tx,
            risk_score=unified_risk,
            decision=decision,
            explanation=explanation,
            graph_context=graph_ctx
        )

        state["decision_verdict"] = {
            "decision": decision,
            "risk_score": unified_risk,
            "explanation": explanation,
            "graph_context": graph_ctx
        }

        # 4. Asynchronously retrain the GNN model online to learn from this transaction's label
        # We run it in a separate thread so it doesn't block the API response time
        asyncio.create_task(self._async_gnn_retrain())

        log("COMPLETED", f"Decision processed and stored. Transaction {tx_id} is {decision}.")
        return state

    async def _async_gnn_retrain(self):
        """Helper to run GNN training in the background."""
        try:
            # Short sleep to let the endpoint return to the user first
            await asyncio.sleep(1.0)
            loop = asyncio.get_running_loop()
            loss = await loop.run_in_executor(None, gnn_manager.retrain_model)
            if loss > 0:
                logger.debug(f"[Decision Agent] Online GNN Retraining completed. Loss: {loss:.4f}")
        except Exception as e:
            logger.error(f"Error in background GNN retraining: {e}")
