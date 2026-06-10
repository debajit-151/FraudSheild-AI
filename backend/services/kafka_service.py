import asyncio
import json
import logging
from typing import Callable, Coroutine, List, Dict, Any
from backend import config

logger = logging.getLogger("kafka_service")

class KafkaService:
    def __init__(self):
        self.use_mock = config.USE_MOCK_SERVICES
        self.subscribers: Dict[str, List[Callable[[Dict[str, Any]], Coroutine[Any, Any, None]]]] = {}
        self.queue = None
        self._loop_task = None

        if not self.use_mock:
            logger.info(f"Connecting to Apache Kafka at {config.KAFKA_BOOTSTRAP_SERVERS}...")
            # Real Kafka configuration would occur here:
            # from confluent_kafka import Producer, Consumer
            # self.producer = Producer({'bootstrap.servers': config.KAFKA_BOOTSTRAP_SERVERS})
        else:
            logger.info("Using mock in-memory Kafka streaming service")

    def start(self):
        """Starts the background event loop consumer for mock mode."""
        if self.use_mock and self._loop_task is None:
            if self.queue is None:
                self.queue = asyncio.Queue()
            self._loop_task = asyncio.create_task(self._mock_dispatcher())
            logger.info("Mock Kafka dispatcher started.")

    async def publish(self, topic: str, message: Dict[str, Any]):
        """
        Publishes a message to a specific topic.
        """
        if not self.use_mock:
            # Real Kafka publish
            # self.producer.produce(topic, json.dumps(message).encode('utf-8'))
            # self.producer.flush()
            pass
        
        # Local mock implementation
        logger.info(f"[Kafka Publisher] Publishing event to topic '{topic}': {message.get('transaction_id')}")
        if self.queue is None:
            self.queue = asyncio.Queue()
        await self.queue.put((topic, message))

    def subscribe(self, topic: str, callback: Callable[[Dict[str, Any]], Coroutine[Any, Any, None]]):
        """
        Subscribes a callback coroutine to a topic.
        """
        if topic not in self.subscribers:
            self.subscribers[topic] = []
        self.subscribers[topic].append(callback)
        logger.info(f"[Kafka Consumer] Subscribed listener to topic '{topic}'")

    async def _mock_dispatcher(self):
        """
        Continuous loop that polls the queue and invokes the subscribers.
        """
        try:
            while True:
                topic, message = await self.queue.get()
                if topic in self.subscribers:
                    for callback in self.subscribers[topic]:
                        try:
                            # Run each subscriber asynchronously
                            asyncio.create_task(callback(message))
                        except Exception as e:
                            logger.error(f"Error in Kafka subscriber for topic {topic}: {e}")
                self.queue.task_done()
        except asyncio.CancelledError:
            logger.info("Kafka mock dispatcher loop stopped.")

    def stop(self):
        if self._loop_task:
            self._loop_task.cancel()

# Singleton instance
kafka_instance = KafkaService()
