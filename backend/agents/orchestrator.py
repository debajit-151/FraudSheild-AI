import logging
from typing import Dict, Any, List
from backend.models import Transaction, AgentLog, TransactionAnalysisResult
from backend.agents.monitor_agent import TransactionMonitorAgent
from backend.agents.device_agent import DeviceIntelligenceAgent
from backend.agents.identity_agent import IdentityVerificationAgent
from backend.agents.pattern_agent import PatternMatcherAgent
from backend.agents.investigator_agent import FraudInvestigatorAgent
from backend.agents.decision_agent import DecisionAgent
from backend.services.kafka_service import kafka_instance

logger = logging.getLogger("orchestrator")

class AgentOrchestrator:
    def __init__(self):
        # Instantiate the agents
        self.monitor_agent = TransactionMonitorAgent()
        self.device_agent = DeviceIntelligenceAgent()
        self.identity_agent = IdentityVerificationAgent()
        self.pattern_agent = PatternMatcherAgent()
        self.investigator_agent = FraudInvestigatorAgent()
        self.decision_agent = DecisionAgent()

    async def analyze_transaction(self, tx: Transaction) -> TransactionAnalysisResult:
        """
        Coordinates the multi-agent pipeline to analyze an incoming transaction.
        """
        # 1. Initialize State
        state = {
            "transaction": tx.dict(),
            "agent_logs": [],
            "errors": []
        }

        logger.info(f"[Orchestrator] Beginning analysis of transaction: {tx.transaction_id}")

        # 2. Sequential Agent Execution
        # A. Monitor Agent (Ingestion and graph update)
        state = await self.monitor_agent.process(state)
        if state["errors"]:
            return self._create_error_result(tx, state["agent_logs"], "Monitor agent failure: " + ", ".join(state["errors"]))

        # B. Device Intelligence Agent (Device/IP profile)
        state = await self.device_agent.process(state)

        # C. Identity Verification Agent (KYC/VPA profiles)
        state = await self.identity_agent.process(state)

        # D. Pattern Matcher Agent (Graph structures: rings, sharing, fanout)
        state = await self.pattern_agent.process(state)

        # E. Fraud Investigator Agent (ML evaluation + LLM/Template explainer)
        state = await self.investigator_agent.process(state)

        # F. Decision Agent (Final ruling, alerts, database logs, retraining trigger)
        state = await self.decision_agent.process(state)

        # 3. Publish result to Kafka/Stream (so other systems can consume it if needed)
        verdict = state["decision_verdict"]
        result = TransactionAnalysisResult(
            transaction=tx,
            risk_score=verdict["risk_score"],
            decision=verdict["decision"],
            agent_logs=state["agent_logs"],
            explanation=verdict["explanation"],
            graph_context=verdict["graph_context"]
        )

        # Push to stream
        await kafka_instance.publish("transactions_processed", result.dict())
        if result.decision == "BLOCKED":
            await kafka_instance.publish("fraud_alerts", state.get("alert", {}))

        return result

    def _create_error_result(self, tx: Transaction, logs: List[AgentLog], error_msg: str) -> TransactionAnalysisResult:
        return TransactionAnalysisResult(
            transaction=tx,
            risk_score=1.0,
            decision="BLOCKED",
            agent_logs=logs + [AgentLog(agent_name="Orchestrator", status="CRITICAL", message=error_msg)],
            explanation=f"Transaction blocked due to orchestrator pipeline validation failure: {error_msg}",
            graph_context={"nodes": [], "edges": []}
        )

# Singleton instance
orchestrator_instance = AgentOrchestrator()
