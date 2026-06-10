import asyncio
import json
import logging
from typing import List, Set
# pyrefly: ignore [missing-import]
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from backend.models import Transaction, TransactionAnalysisResult
from backend.agents.orchestrator import orchestrator_instance
from backend.services.db_service import db_instance
from backend.services.kafka_service import kafka_instance
from backend.services.simulation import simulation_engine
from backend import config

from contextlib import asynccontextmanager

# Set up logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("fastapi_main")

# WebSocket Connections Manager
class ConnectionManager:
    def __init__(self):
        self.active_connections: Set[WebSocket] = set()

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.add(websocket)
        logger.info(f"New WebSocket client connected. Active: {len(self.active_connections)}")

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)
            logger.info(f"WebSocket client disconnected. Active: {len(self.active_connections)}")

    async def broadcast(self, data: dict):
        if not self.active_connections:
            return
        # Broadcast concurrently to all clients
        disconnected = set()
        for connection in self.active_connections:
            try:
                await connection.send_text(json.dumps(data))
            except Exception as e:
                logger.error(f"Error broadcasting to WS: {e}")
                disconnected.add(connection)
        
        for conn in disconnected:
            self.disconnect(conn)

manager = ConnectionManager()

# Kafka Event Handlers for WebSocket Broadcasting
async def broadcast_transaction(message: dict):
    """Callback when a transaction is analyzed."""
    await manager.broadcast({
        "event_type": "transaction_processed",
        "data": message
    })

async def broadcast_alert(message: dict):
    """Callback when a fraud alert is triggered."""
    await manager.broadcast({
        "event_type": "fraud_alert",
        "data": message
    })

# App Lifespan Handler
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Start Kafka service consumer loop
    kafka_instance.start()
    # Register Kafka subscribers to push to web dashboard via websockets
    kafka_instance.subscribe("transactions_processed", broadcast_transaction)
    kafka_instance.subscribe("fraud_alerts", broadcast_alert)
    logger.info("Kafka streaming subscriptions established.")
    # Start fraud transaction simulation
    simulation_engine.start()
    
    yield
    
    # Shutdown Events
    simulation_engine.stop()
    kafka_instance.stop()
    logger.info("Service shutdown complete.")

app = FastAPI(title="FraudShield AI", description="Real-time UPI/Banking Fraud Detection Platform", lifespan=lifespan)

# Mount Static Files & Templates
app.mount("/static", StaticFiles(directory=str(config.BASE_DIR / "backend" / "static")), name="static")
templates = Jinja2Templates(directory=str(config.BASE_DIR / "backend" / "templates"))

# Dashboard HTML Endpoint
@app.get("/", response_class=HTMLResponse)
async def get_dashboard(request: Request):
    return templates.TemplateResponse("dashboard.html", {"request": request})

# API Routes
@app.post("/api/transaction", response_model=TransactionAnalysisResult)
async def process_transaction(tx: Transaction):
    try:
        result = await orchestrator_instance.analyze_transaction(tx)
        return result
    except Exception as e:
        logger.error(f"Failed to process transaction: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/transactions")
async def get_recent_transactions():
    return db_instance.get_recent_transactions(50)

@app.get("/api/alerts")
async def get_recent_alerts():
    return db_instance.get_alerts(50)

@app.get("/api/blacklist")
async def get_blacklist():
    return db_instance.get_blacklist()

@app.post("/api/blacklist")
async def add_to_blacklist(payload: dict):
    entity_id = payload.get("entity_id")
    entity_type = payload.get("entity_type")
    reason = payload.get("reason", "Manual analyst block")
    if not entity_id or not entity_type:
         raise HTTPException(status_code=400, detail="Missing entity_id or entity_type")
    db_instance.blacklist_entity(entity_id, entity_type, reason)
    
    # Broadcast blacklist update
    await manager.broadcast({
        "event_type": "blacklist_updated",
        "data": {
            "entity_id": entity_id,
            "entity_type": entity_type,
            "reason": reason
        }
    })
    return {"status": "success", "message": f"Entity {entity_id} blacklisted."}

# WebSocket Endpoint
@app.websocket("/ws/live")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        # Keep connection open. We only send down, client doesn't need to push queries.
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)
    except Exception as e:
        logger.error(f"WebSocket connection error: {e}")
        manager.disconnect(websocket)
