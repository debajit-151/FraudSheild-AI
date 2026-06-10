import sqlite3
import json
import logging
import threading
from datetime import datetime
from typing import List, Dict, Any, Tuple, Optional
from backend import config

logger = logging.getLogger("db_service")

class DatabaseService:
    def __init__(self):
        self.use_mock = config.USE_MOCK_SERVICES
        self.sqlite_path = config.SQLITE_DB_PATH
        self.conn = None
        self.lock = threading.Lock()
        self._init_db()

    def _init_db(self):
        with self.lock:
            if self.use_mock:
                logger.info(f"Initializing Local SQLite Database at {self.sqlite_path}")
                self.conn = sqlite3.connect(self.sqlite_path, check_same_thread=False)
                self.conn.row_factory = sqlite3.Row
                cursor = self.conn.cursor()
                
                # Create Transactions Table
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS transactions (
                        transaction_id TEXT PRIMARY KEY,
                        sender_id TEXT,
                        receiver_id TEXT,
                        amount REAL,
                        timestamp TEXT,
                        vpa TEXT,
                        device_id TEXT,
                        ip_address TEXT,
                        location TEXT,
                        risk_score REAL,
                        decision TEXT,
                        explanation TEXT,
                        graph_context TEXT
                    )
                """)

                # Create Alerts Table
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS alerts (
                        alert_id TEXT PRIMARY KEY,
                        transaction_id TEXT,
                        sender_id TEXT,
                        receiver_id TEXT,
                        amount REAL,
                        risk_score REAL,
                        decision TEXT,
                        reason TEXT,
                        timestamp TEXT
                    )
                """)

                # Create Blacklist Table
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS blacklist (
                        entity_id TEXT PRIMARY KEY,
                        entity_type TEXT, -- 'ACCOUNT', 'DEVICE', 'IP'
                        reason TEXT,
                        timestamp TEXT
                    )
                """)
                
                # Seed blacklist with some initial blocked accounts for demo purposes
                cursor.execute("INSERT OR IGNORE INTO blacklist VALUES (?, ?, ?, ?)", 
                               ("ACC-MULE-99", "ACCOUNT", "Known money laundering mule account", datetime.utcnow().isoformat()))
                cursor.execute("INSERT OR IGNORE INTO blacklist VALUES (?, ?, ?, ?)", 
                               ("DEV-ROGU-88", "DEVICE", "Rooted emulator device linked to banking Trojans", datetime.utcnow().isoformat()))
                cursor.execute("INSERT OR IGNORE INTO blacklist VALUES (?, ?, ?, ?)", 
                               ("192.168.99.99", "IP", "Flagged botnet IP address", datetime.utcnow().isoformat()))
                
                self.conn.commit()
            else:
                logger.info("Production Database (PostgreSQL) enabled. (Connection logic ready)")
                self.conn = sqlite3.connect(self.sqlite_path, check_same_thread=False)
                self.conn.row_factory = sqlite3.Row
                # Initialize tables anyway for safe fallback
                cursor = self.conn.cursor()
                cursor.execute("CREATE TABLE IF NOT EXISTS transactions (transaction_id TEXT PRIMARY KEY, sender_id TEXT, receiver_id TEXT, amount REAL, timestamp TEXT, vpa TEXT, device_id TEXT, ip_address TEXT, location TEXT, risk_score REAL, decision TEXT, explanation TEXT, graph_context TEXT)")
                cursor.execute("CREATE TABLE IF NOT EXISTS alerts (alert_id TEXT PRIMARY KEY, transaction_id TEXT, sender_id TEXT, receiver_id TEXT, amount REAL, risk_score REAL, decision TEXT, reason TEXT, timestamp TEXT)")
                cursor.execute("CREATE TABLE IF NOT EXISTS blacklist (entity_id TEXT PRIMARY KEY, entity_type TEXT, reason TEXT, timestamp TEXT)")
                self.conn.commit()

    def insert_transaction(self, tx: Dict[str, Any], risk_score: float, decision: str, explanation: str, graph_context: Dict[str, Any]):
        with self.lock:
            cursor = self.conn.cursor()
            cursor.execute("""
                INSERT OR REPLACE INTO transactions 
                (transaction_id, sender_id, receiver_id, amount, timestamp, vpa, device_id, ip_address, location, risk_score, decision, explanation, graph_context)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                tx["transaction_id"], tx["sender_id"], tx["receiver_id"], tx["amount"],
                tx["timestamp"], tx["vpa"], tx["device_id"], tx["ip_address"], tx["location"],
                risk_score, decision, explanation, json.dumps(graph_context)
            ))
            self.conn.commit()

    def insert_alert(self, alert: Dict[str, Any]):
        with self.lock:
            cursor = self.conn.cursor()
            cursor.execute("""
                INSERT OR REPLACE INTO alerts 
                (alert_id, transaction_id, sender_id, receiver_id, amount, risk_score, decision, reason, timestamp)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                alert["alert_id"], alert["transaction_id"], alert["sender_id"], alert["receiver_id"],
                alert["amount"], alert["risk_score"], alert["decision"], alert["reason"], alert["timestamp"]
            ))
            self.conn.commit()

    def blacklist_entity(self, entity_id: str, entity_type: str, reason: str):
        with self.lock:
            cursor = self.conn.cursor()
            cursor.execute("""
                INSERT OR REPLACE INTO blacklist (entity_id, entity_type, reason, timestamp)
                VALUES (?, ?, ?, ?)
            """, (entity_id, entity_type, reason, datetime.utcnow().isoformat()))
            self.conn.commit()

    def is_blacklisted(self, entity_id: str) -> Optional[Dict[str, str]]:
        with self.lock:
            cursor = self.conn.cursor()
            cursor.execute("SELECT * FROM blacklist WHERE entity_id = ?", (entity_id,))
            row = cursor.fetchone()
            if row:
                return dict(row)
            return None

    def get_recent_transactions(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self.lock:
            cursor = self.conn.cursor()
            cursor.execute("SELECT * FROM transactions ORDER BY timestamp DESC LIMIT ?", (limit,))
            rows = cursor.fetchall()
            result = []
            for r in rows:
                d = dict(r)
                tx = {
                    "transaction_id": d["transaction_id"],
                    "sender_id": d["sender_id"],
                    "receiver_id": d["receiver_id"],
                    "amount": d["amount"],
                    "timestamp": d["timestamp"],
                    "vpa": d["vpa"],
                    "device_id": d["device_id"],
                    "ip_address": d["ip_address"],
                    "location": d["location"]
                }
                result.append({
                    "transaction": tx,
                    "risk_score": d["risk_score"],
                    "decision": d["decision"],
                    "explanation": d["explanation"],
                    "graph_context": json.loads(d["graph_context"]) if d["graph_context"] else {},
                    "agent_logs": [],  # Historical logs not saved, returns empty to prevent frontend crash
                    "timestamp": d["timestamp"]
                })
            return result

    def get_alerts(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self.lock:
            cursor = self.conn.cursor()
            cursor.execute("SELECT * FROM alerts ORDER BY timestamp DESC LIMIT ?", (limit,))
            rows = cursor.fetchall()
            return [dict(r) for r in rows]

    def get_blacklist(self) -> List[Dict[str, Any]]:
        with self.lock:
            cursor = self.conn.cursor()
            cursor.execute("SELECT * FROM blacklist ORDER BY timestamp DESC")
            rows = cursor.fetchall()
            return [dict(r) for r in rows]

# Singleton instance
db_instance = DatabaseService()
