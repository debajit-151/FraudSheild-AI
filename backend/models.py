from pydantic import BaseModel, Field
from typing import List, Dict, Any, Optional
from datetime import datetime

class Transaction(BaseModel):
    transaction_id: str = Field(..., example="TXN-100234")
    sender_id: str = Field(..., example="ACC-A")
    receiver_id: str = Field(..., example="ACC-B")
    amount: float = Field(..., example=5000.0)
    timestamp: str = Field(default_factory=lambda: datetime.utcnow().isoformat())
    vpa: str = Field(..., example="sender@okaxis")
    device_id: str = Field(..., example="DEV-9876")
    ip_address: str = Field(..., example="192.168.1.10")
    location: str = Field(..., example="Mumbai, India")

class AgentLog(BaseModel):
    agent_name: str
    status: str  # "INFO", "WARNING", "CRITICAL", "COMPLETED"
    message: str
    timestamp: str = Field(default_factory=lambda: datetime.utcnow().isoformat())

class TransactionAnalysisResult(BaseModel):
    transaction: Transaction
    risk_score: float  # 0.0 to 1.0
    decision: str  # "APPROVED", "REVIEW", "BLOCKED"
    agent_logs: List[AgentLog]
    explanation: str
    graph_context: Dict[str, Any]  # For frontend visualization (nodes, edges)
    timestamp: str = Field(default_factory=lambda: datetime.utcnow().isoformat())

class Alert(BaseModel):
    alert_id: str
    transaction_id: str
    sender_id: str
    receiver_id: str
    amount: float
    risk_score: float
    decision: str
    reason: str
    timestamp: str = Field(default_factory=lambda: datetime.utcnow().isoformat())
