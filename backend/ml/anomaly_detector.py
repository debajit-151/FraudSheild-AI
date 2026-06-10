import numpy as np
import logging
import json
from datetime import datetime
from sklearn.ensemble import IsolationForest
from typing import Dict, Any, List
from backend.services.redis_service import redis_instance
from backend.services.db_service import db_instance

logger = logging.getLogger("anomaly_detector")

class AnomalyDetector:
    def __init__(self):
        # We'll use IsolationForest for unsupervised tabular anomaly detection
        self.model = IsolationForest(n_estimators=100, contamination=0.05, random_state=42)
        self.is_fitted = False
        self._fit_initial_baseline()

    def _fit_initial_baseline(self):
        """
        Fits the Isolation Forest with a synthetic set of normal transaction features
        to bootstrap the anomaly detection system.
        """
        logger.info("Fitting initial baseline Isolation Forest model...")
        
        # Features: [amount, velocity_60s, amount_velocity_60s, device_count, hour_of_day, location_changed]
        normal_data = []
        
        # Generate 100 typical transaction feature vectors
        # Normal features: low amount, low velocity, single device, standard hour, location_changed=0
        for _ in range(100):
            amount = np.random.uniform(100.0, 3000.0)
            velocity = np.random.choice([1, 2, 3], p=[0.7, 0.2, 0.1])
            amount_velocity = amount * velocity
            device_count = 1.0
            hour = np.random.uniform(9.0, 22.0)  # Daytime
            loc_changed = 0.0
            normal_data.append([amount, velocity, amount_velocity, device_count, hour, loc_changed])

        self.model.fit(normal_data)
        self.is_fitted = True
        logger.info("Isolation Forest fitted successfully.")

    def extract_features(self, tx: Dict[str, Any]) -> List[float]:
        """
        Extract tabular features from an incoming transaction.
        """
        amount = float(tx.get("amount", 0.0))
        sender_id = tx.get("sender_id", "")
        device_id = tx.get("device_id", "")
        timestamp_str = tx.get("timestamp", datetime.utcnow().isoformat())

        # 1. Fetch velocity metrics from Redis cache
        velocity_60s = redis_instance.get_velocity(f"vel:60s:{sender_id}", window_seconds=60)
        # Add 1 since this transaction is currently being processed
        velocity_60s = max(1, velocity_60s + 1)
        
        amount_velocity_60s = amount * velocity_60s

        # 2. Check device count (how many accounts have used this device in the last hour)
        # In a real setup, we query Redis. In local mode, we fallback to cache.
        device_count_val = redis_instance.get(f"device:accounts:{device_id}")
        if device_count_val:
            try:
                device_count = float(len(json.loads(device_count_val)))
            except Exception:
                device_count = 1.0
        else:
            device_count = 1.0

        # 3. Hour of day
        try:
            dt = datetime.fromisoformat(timestamp_str)
            hour_of_day = float(dt.hour)
        except Exception:
            hour_of_day = 12.0

        # 4. Location change detection
        # Retrieve sender's last location
        last_loc = redis_instance.get(f"loc:last:{sender_id}")
        location_changed = 0.0
        if last_loc and last_loc != tx.get("location"):
            location_changed = 1.0
            
        # Update cache for next transactions
        redis_instance.set(f"loc:last:{sender_id}", tx.get("location"), ex=86400) # cache for 1 day

        return [amount, float(velocity_60s), amount_velocity_60s, device_count, hour_of_day, location_changed]

    def predict_anomaly_score(self, tx: Dict[str, Any]) -> float:
        """
        Predict tabular anomaly score [0.0 (normal) to 1.0 (highly anomalous)].
        """
        if not self.is_fitted:
            return 0.1

        try:
            features = self.extract_features(tx)
            
            # IsolationForest decision_function returns float: lower value is more anomalous
            # Typicall normal samples are around 0.1 to 0.2, anomalies are < 0
            raw_score = self.model.decision_function([features])[0]
            
            # Map raw_score to [0.0, 1.0] where 1.0 is highly anomalous
            # e.g., if raw_score is 0.15, anomaly_score is low. If raw_score is -0.1, anomaly_score is high.
            anomaly_score = float(np.clip(0.15 - raw_score, 0.0, 1.0))
            
            # Extra rule: If amount is extremely large, boost score
            if tx.get("amount", 0.0) > 100000.0:
                anomaly_score = max(anomaly_score, 0.8)

            logger.debug(f"[Anomaly Detector] Transaction {tx.get('transaction_id')} Tabular Anomaly Score: {anomaly_score:.3f}")
            return anomaly_score
        except Exception as e:
            logger.error(f"Error predicting tabular anomaly score: {e}")
            return 0.2

    def update_model(self, new_transactions: List[Dict[str, Any]]):
        """
        Retrain Isolation Forest on recent transaction data to adapt to changing behavior.
        """
        if len(new_transactions) < 20:
            return

        try:
            features_list = [self.extract_features(tx) for tx in new_transactions]
            self.model.fit(features_list)
            self.is_fitted = True
            logger.info(f"Retrained Isolation Forest with {len(new_transactions)} transactions.")
        except Exception as e:
            logger.error(f"Failed to update Isolation Forest: {e}")

# Singleton instance
anomaly_detector_instance = AnomalyDetector()
