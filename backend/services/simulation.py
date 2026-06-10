import asyncio
import random
import uuid
import logging
from datetime import datetime
from typing import List
from backend.models import Transaction
from backend.agents.orchestrator import orchestrator_instance

logger = logging.getLogger("simulation")

# List of normal names/accounts for random traffic
NORMAL_ACCOUNTS = [f"ACC-NORM-{i:03d}" for i in range(1, 30)]
NORMAL_DEVICES = [f"DEV-MOBILE-{i:03d}" for i in range(1, 15)]
NORMAL_IPS = [f"192.168.1.{i}" for i in range(10, 50)]
LOCATIONS = [
    "Mumbai, India", "Delhi, India", "Bengaluru, India", 
    "Hyderabad, India", "Chennai, India", "Pune, India", "Kolkata, India"
]

class FraudSimulationEngine:
    def __init__(self):
        self.is_running = False
        self._task = None

    def start(self):
        if not self.is_running:
            self.is_running = True
            self._task = asyncio.create_task(self._simulation_loop())
            logger.info("Fraud Simulation Engine started.")

    def stop(self):
        self.is_running = False
        if self._task:
            self._task.cancel()
            logger.info("Fraud Simulation Engine stopped.")

    async def _simulation_loop(self):
        """
        Runs continuously generating realistic UPI transaction traffic.
        Injects specific fraud rings and attack signatures every 30-40 seconds.
        """
        # Seed graph with some initial background transactions first so GNN has structures
        await self._seed_background_graph()

        tx_count = 0
        try:
            while self.is_running:
                # Wait between transactions (randomly 3 to 6 seconds for demo flow speed)
                await asyncio.sleep(random.uniform(3.0, 6.0))

                tx_count += 1
                
                # Periodically trigger fraud scenarios
                if tx_count % 15 == 0:
                    # Scenario 1: Mule Account Ring (Cycle)
                    await self._inject_mule_ring_scenario()
                elif tx_count % 15 == 5:
                    # Scenario 2: Device Harvesting
                    await self._inject_device_harvest_scenario()
                elif tx_count % 15 == 10:
                    # Scenario 3: Velocity Attack
                    await self._inject_velocity_attack_scenario()
                else:
                    # Normal transaction
                    await self._generate_normal_transaction()

        except asyncio.CancelledError:
             logger.info("Simulation loop cancelled.")
        except Exception as e:
             logger.error(f"Error in simulation loop: {e}", exc_info=True)

    async def _seed_background_graph(self):
        """Pre-populate the system with 20 transactions so the graph looks interesting immediately."""
        logger.info("Seeding background graph with normal historical transactions...")
        for _ in range(20):
            sender = random.choice(NORMAL_ACCOUNTS)
            receiver = random.choice(NORMAL_ACCOUNTS)
            while receiver == sender:
                receiver = random.choice(NORMAL_ACCOUNTS)
                
            tx = Transaction(
                transaction_id=f"TXN-{uuid.uuid4().hex[:8].upper()}",
                sender_id=sender,
                receiver_id=receiver,
                amount=float(random.randint(500, 8000)),
                vpa=f"{sender.lower()}@okaxis",
                device_id=random.choice(NORMAL_DEVICES),
                ip_address=random.choice(NORMAL_IPS),
                location=random.choice(LOCATIONS),
                timestamp=(datetime.utcnow()).isoformat()
            )
            # Process quietly through orchestrator without delay
            await orchestrator_instance.analyze_transaction(tx)
        logger.info("Seeding complete.")

    async def _generate_normal_transaction(self):
        """Generates a standard compliant transaction."""
        sender = random.choice(NORMAL_ACCOUNTS)
        receiver = random.choice(NORMAL_ACCOUNTS)
        while receiver == sender:
            receiver = random.choice(NORMAL_ACCOUNTS)

        tx = Transaction(
            transaction_id=f"TXN-{uuid.uuid4().hex[:8].upper()}",
            sender_id=sender,
            receiver_id=receiver,
            amount=float(random.randint(100, 15000)),
            vpa=f"{sender.lower()}@ybl",
            device_id=random.choice(NORMAL_DEVICES),
            ip_address=random.choice(NORMAL_IPS),
            location=random.choice(LOCATIONS)
        )
        await orchestrator_instance.analyze_transaction(tx)

    async def _inject_mule_ring_scenario(self):
        """
        Creates a closed-loop transaction ring:
        ACC-MULE-A -> ACC-MULE-B -> ACC-MULE-C -> ACC-MULE-D -> ACC-MULE-A
        This will be detected by the Pattern Agent (Cycle shortestPath back-trace).
        """
        logger.warning("[Simulation] INJECTING FRAUD SCENARIO: Money Laundering Mule Ring")
        
        mules = ["ACC-MULE-A", "ACC-MULE-B", "ACC-MULE-C", "ACC-MULE-D"]
        dev = "DEV-MULE-PHONE"
        ip = "10.99.88.77"
        loc = "Kolkata, India"

        # Step-by-step transactions in the ring
        for i in range(len(mules)):
            sender = mules[i]
            receiver = mules[(i + 1) % len(mules)]
            
            tx = Transaction(
                transaction_id=f"TXN-RING-{uuid.uuid4().hex[:4].upper()}",
                sender_id=sender,
                receiver_id=receiver,
                amount=float(random.randint(8000, 9500)),
                vpa=f"{sender.lower()}@paytm",
                device_id=dev,
                ip_address=ip,
                location=loc
            )
            
            await orchestrator_instance.analyze_transaction(tx)
            # Brief delay between ring transfers to simulate realistic delay
            await asyncio.sleep(2.0)

    async def _inject_device_harvest_scenario(self):
        """
        Simulates one suspicious hardware device being shared by 5 distinct accounts
        in rapid succession. This triggers the Device Intelligence harvest rules.
        """
        logger.warning("[Simulation] INJECTING FRAUD SCENARIO: Device Fingerprint Harvesting")
        
        shared_dev = "DEV-ROGU-HARVEST"
        ip = "192.168.4.22"
        loc = "Bengaluru, India"
        
        # 5 distinct accounts logging on the same device
        for i in range(1, 6):
            sender = f"ACC-HARV-USER-{i}"
            receiver = random.choice(NORMAL_ACCOUNTS)
            
            tx = Transaction(
                transaction_id=f"TXN-HRV-{uuid.uuid4().hex[:4].upper()}",
                sender_id=sender,
                receiver_id=receiver,
                amount=float(random.randint(2000, 5000)),
                vpa=f"user_harv_{i}@sbi",
                device_id=shared_dev,
                ip_address=ip,
                location=loc
            )
            
            await orchestrator_instance.analyze_transaction(tx)
            await asyncio.sleep(2.5)

    async def _inject_velocity_attack_scenario(self):
        """
        Simulates a velocity attack where a single account fires rapid transactions
        to multiple different receivers. Triggers IsolationForest and Redis velocity indicators.
        """
        logger.warning("[Simulation] INJECTING FRAUD SCENARIO: Rapid Velocity Attack")
        
        attacker = "ACC-VEL-ATTACK"
        dev = "DEV-FAST-CLICK"
        ip = "172.16.55.99"
        loc = "Mumbai, India"
        
        # 8 rapid transactions in a few seconds
        for _ in range(8):
            receiver = random.choice(NORMAL_ACCOUNTS)
            tx = Transaction(
                transaction_id=f"TXN-VEL-{uuid.uuid4().hex[:4].upper()}",
                sender_id=attacker,
                receiver_id=receiver,
                amount=float(random.randint(1500, 4000)),
                vpa="attacker@okaxis",
                device_id=dev,
                ip_address=ip,
                location=loc
            )
            
            await orchestrator_instance.analyze_transaction(tx)
            # Very short sleep
            await asyncio.sleep(0.5)

# Singleton simulator instance
simulation_engine = FraudSimulationEngine()
