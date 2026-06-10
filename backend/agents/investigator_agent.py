import logging
import numpy as np
from datetime import datetime
from typing import Dict, Any, List
from backend.models import AgentLog
from backend.ml.gnn_model import gnn_manager
from backend.ml.anomaly_detector import anomaly_detector_instance
from backend import config

logger = logging.getLogger("investigator_agent")

class FraudInvestigatorAgent:
    def __init__(self):
        self.name = "Fraud Investigator Agent"
        self._setup_gemini()

    def _setup_gemini(self):
        self.has_gemini = False
        if config.GEMINI_API_KEY:
            try:
                import google.generativeai as genai
                genai.configure(api_key=config.GEMINI_API_KEY)
                self.gemini_model = genai.GenerativeModel('gemini-1.5-flash')
                self.has_gemini = True
                logger.info("Gemini LLM Explainer initialized successfully.")
            except Exception as e:
                logger.error(f"Failed to initialize Gemini API: {e}")

    async def process(self, state: Dict[str, Any]) -> Dict[str, Any]:
        """
        Executes ML GNN and tabular models, integrates all agent findings,
        and generates an explainable AI justification using Gemini or a local template engine.
        """
        tx = state["transaction"]
        sender = tx["sender_id"]
        receiver = tx["receiver_id"]
        device_id = tx["device_id"]


        log = lambda status, msg: state["agent_logs"].append(
            AgentLog(agent_name=self.name, status=status, message=msg, timestamp=datetime.utcnow().isoformat())
        )

        log("INFO", "Running Machine Learning models for risk profiling...")

        # 1. Predict scores from GNN & Tabular anomaly detector
        gnn_score = gnn_manager.predict_risk(sender, receiver)
        tabular_score = anomaly_detector_instance.predict_anomaly_score(tx)
        
        # Combine ML scores
        ml_score = 0.6 * gnn_score + 0.4 * tabular_score
        log("INFO", f"ML Scoring Engine results -> GNN Node-Link Score: {gnn_score:.3f}, Tabular Anomaly Score: {tabular_score:.3f}")

        # 2. Extract facts from other agents to feed to explanation generator
        device_verdict = state.get("device_verdict", {})
        identity_verdict = state.get("identity_verdict", {})
        pattern_verdict = state.get("pattern_verdict", {})

        # Assemble summary facts
        facts = []
        if identity_verdict.get("sender_blacklisted"):
            facts.append("Sender account is explicitly blacklisted.")
        if identity_verdict.get("receiver_blacklisted"):
            facts.append("Receiver account is explicitly blacklisted.")
        if device_verdict.get("device_blacklisted"):
            facts.append("Transaction device fingerprint matches a blacklisted device.")
        if device_verdict.get("ip_blacklisted"):
            facts.append("Transaction IP matches a blacklisted network range.")
        if device_verdict.get("shared_accounts_count", 0) >= 3:
            facts.append(f"High device sharing detected: {device_verdict['shared_accounts_count']} distinct accounts used this device today.")
        if pattern_verdict.get("is_cycle"):
            path_str = " -> ".join(pattern_verdict.get("cycle_path", []))
            facts.append(f"Mule Laundering Ring detected in transactional graph path: {path_str}.")
        if pattern_verdict.get("shared_devices_between_parties"):
            facts.append("Sender and Receiver share the exact same physical device footprint.")
        if pattern_verdict.get("high_fan_out"):
            facts.append("Sender account shows highly dispersed fan-out activity (abnormal velocity).")
        if pattern_verdict.get("high_fan_in"):
            facts.append("Receiver account shows highly concentrated fan-in velocity (mule collection center pattern).")
        if tx["amount"] > 80000.0:
            facts.append(f"Large transaction amount: ₹{tx['amount']}.")

        # Calculate Unified Risk Score
        # Start with ML score, then boost based on critical heuristic signals
        unified_risk = ml_score
        if pattern_verdict.get("is_cycle"):
            unified_risk = max(unified_risk, 0.96)
        if device_verdict.get("device_blacklisted") or identity_verdict.get("sender_blacklisted") or identity_verdict.get("receiver_blacklisted"):
            unified_risk = max(unified_risk, 0.99)
        if device_verdict.get("shared_accounts_count", 0) >= 5:
            unified_risk = max(unified_risk, 0.90)
        if pattern_verdict.get("shared_devices_between_parties"):
            unified_risk = max(unified_risk, 0.75)
            
        # Ensure it fits [0, 1]
        unified_risk = float(np.clip(unified_risk, 0.0, 1.0))

        # 3. Generate natural language explanation (LLM vs Local Template)
        explanation = ""
        if self.has_gemini:
            try:
                prompt = f"""
                You are FraudShield AI, an expert banking fraud investigator.
                Analyze this transaction and write a concise, professional explanation for a bank analyst.
                
                Transaction Details:
                - ID: {tx['transaction_id']}
                - Sender: {sender}
                - Receiver: {receiver}
                - Amount: INR {tx['amount']}
                - VPA: {tx['vpa']}
                - Device: {device_id}
                - Location: {tx['location']}
                - GNN Graph Risk: {gnn_score:.2f}
                - Tabular Anomaly Risk: {tabular_score:.2f}
                - Combined Risk Score: {unified_risk:.2f}
                
                Security Observations:
                {chr(10).join(['- ' + f for f in facts]) if facts else '- No major anomalies detected.'}
                
                Task:
                Explain the risk verdict (Unified Risk: {unified_risk*100:.1f}%). 
                If the score is high (>= 80%), identify the potential fraud patterns (e.g. mule accounts, money laundering, device harvesting).
                If the score is medium (40%-79%), explain the warning signs (e.g. shared device, velocity spikes).
                If the score is low (< 40%), confirm why it appears safe.
                Keep the explanation under 3 sentences, structured and professional. Do not repeat transaction details.
                """
                response = self.gemini_model.generate_content(prompt)
                explanation = response.text.strip()
                log("INFO", "Generated explanation using Gemini LLM API.")
            except Exception as e:
                logger.error(f"Gemini API execution failed: {e}. Falling back to template-based explainer.")
                explanation = self._generate_template_explanation(tx, unified_risk, facts, gnn_score, tabular_score)
        else:
            explanation = self._generate_template_explanation(tx, unified_risk, facts, gnn_score, tabular_score)
            log("INFO", "Generated explanation using local rules-based templates.")

        state["ml_verdict"] = {
            "gnn_score": gnn_score,
            "tabular_score": tabular_score,
            "unified_risk": unified_risk,
            "explanation": explanation
        }
        
        log("COMPLETED", f"Investigation complete. Unified Risk Score: {unified_risk:.2%}")
        return state

    def _generate_template_explanation(self, tx: Dict[str, Any], risk: float, facts: List[str], gnn: float, tab: float) -> str:
        """
        Robust, rule-based banking explanations matching the structure of an AI agent's findings.
        """
        if risk >= 0.80:
            reasons = []
            if any("Mule Laundering Ring" in f for f in facts):
                reasons.append("part of a cyclic transaction ring indicating money routing/laundering")
            if any("device harvesting" in f.lower() or "device sharing" in f.lower() for f in facts):
                reasons.append("originating from a device shared by multiple accounts in a short period")
            if any("Blacklisted" in f for f in facts):
                reasons.append("linked to previously flagged/blacklisted accounts or hardware nodes")
            
            if not reasons:
                reasons.append(f"significant graph anomalies (GNN risk {gnn:.1f}) and high-amount velocity shifts (tabular anomaly {tab:.1f})")
                
            return f"CRITICAL RISK ACTION: Transaction is flagged as high risk ({risk*100:.0f}%) because it is {', '.join(reasons)}. Accounts have been queued for restriction."
            
        elif risk >= 0.40:
            warnings = []
            if any("co-location" in f.lower() for f in facts):
                warnings.append("sender and receiver accounts logged on the same device")
            if any("fan-out" in f.lower() or "fan-in" in f.lower() for f in facts):
                warnings.append("abnormal account connectivity/transaction velocity")
            if any("UPI" in f or "VPA" in f for f in facts):
                warnings.append("an unverified or suspicious payment handle structure")
            if not warnings:
                warnings.append("elevated risk markers in transaction amount and IP locations")
                
            return f"MANUAL REVIEW REQUIRED: Transaction flagged as moderate risk ({risk*100:.0f}%) due to {', '.join(warnings)}. Recommended for verification call."
        else:
            return f"APPROVED: The transaction is verified as low risk ({risk*100:.0f}%). Graph connectivity shows trusted nodes, stable device fingerprint, and typical transaction parameters."
