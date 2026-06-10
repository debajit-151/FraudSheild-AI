import logging
import threading
from typing import Dict, Any, List, Optional, Tuple
from backend import config

logger = logging.getLogger("graph_service")

try:
    import networkx as nx
except ImportError:
    nx = None

class GraphService:
    def __init__(self):
        self.use_mock = config.USE_MOCK_SERVICES
        self.driver = None
        self.lock = threading.RLock()
        
        # Local in-memory graph representation
        if nx is not None:
            self.G = nx.MultiDiGraph()
        else:
            self.G = None
            logger.warning("networkx is not installed. Local graph features will fail.")

        if not self.use_mock:
            logger.info(f"Connecting to Neo4j at {config.NEO4J_URI}...")
            # Real Neo4j connection initialization:
            # from neo4j import GraphDatabase
            # self.driver = GraphDatabase.driver(config.NEO4J_URI, auth=(config.NEO4J_USER, config.NEO4J_PASSWORD))
        else:
            logger.info("Using mock in-memory Graph Database service (NetworkX)")

    def add_transaction_edge(self, sender: str, receiver: str, tx_id: str, amount: float, timestamp: str):
        """
        Record a transaction as a directed edge in the graph.
        """
        with self.lock:
            # Ensure nodes exist
            self.add_node(sender, "ACCOUNT")
            self.add_node(receiver, "ACCOUNT")

            if not self.use_mock:
                # Real Neo4j cypher query:
                # query = '''
                # MERGE (s:Account {id: $sender})
                # MERGE (r:Account {id: $receiver})
                # CREATE (s)-[:TRANSFER {id: $tx_id, amount: $amount, timestamp: $timestamp}]->(r)
                # '''
                # with self.driver.session() as session:
                #     session.run(query, sender=sender, receiver=receiver, tx_id=tx_id, amount=amount, timestamp=timestamp)
                pass

            # NetworkX implementation
            if self.G is not None:
                self.G.add_edge(sender, receiver, key=tx_id, type="TRANSFER", amount=amount, timestamp=timestamp)
                logger.debug(f"[Graph] Added TRANSFER edge: {sender} -> {receiver} (Amt: {amount})")

    def add_node(self, node_id: str, node_type: str):
        """
        Adds a node of a specific type ('ACCOUNT', 'DEVICE', 'IP', 'VPA').
        """
        with self.lock:
            if not self.use_mock:
                # Real Neo4j query
                # query = f"MERGE (n:{node_type.capitalize()} {{id: $node_id}})"
                # with self.driver.session() as session:
                #     session.run(query, node_id=node_id)
                pass

            if self.G is not None:
                if not self.G.has_node(node_id):
                    self.G.add_node(node_id, type=node_type)

    def link_account_attribute(self, account_id: str, attribute_id: str, attr_type: str):
        """
        Links an account to an IP, device, or VPA.
        attr_type can be 'DEVICE', 'IP', 'VPA'.
        """
        with self.lock:
            self.add_node(account_id, "ACCOUNT")
            self.add_node(attribute_id, attr_type)

            edge_type = f"USED_{attr_type}" if attr_type in ("DEVICE", "IP") else f"HAS_{attr_type}"

            if not self.use_mock:
                # Real Neo4j query:
                # query = f'''
                # MERGE (a:Account {{id: $account_id}})
                # MERGE (attr:{attr_type.capitalize()} {{id: $attribute_id}})
                # MERGE (a)-[:{edge_type}]->(attr)
                # '''
                # with self.driver.session() as session:
                #     session.run(query, account_id=account_id, attribute_id=attribute_id)
                pass

            if self.G is not None:
                # Add edge account_id -> attribute_id
                # We enforce key uniqueness for links by using the relationship type
                self.G.add_edge(account_id, attribute_id, key=edge_type, type=edge_type)
                # For bidirectionality in local queries, it's easier to query neighbors regardless of edge direction
                logger.debug(f"[Graph] Linked {account_id} to {attr_type} {attribute_id}")

    def find_transaction_cycle(self, sender: str, receiver: str, max_depth: int = 4) -> Optional[List[str]]:
        """
        Finds if a transaction from sender to receiver completes a money laundering cycle
        (i.e. receiver has a path back to sender using TRANSFER relationships).
        Returns the path as a list of account IDs, or None.
        """
        with self.lock:
            if not self.use_mock:
                # Real Neo4j cypher query:
                # query = '''
                # MATCH p = shortestPath((r:Account {id: $receiver})-[:TRANSFER*1..4]->(s:Account {id: $sender}))
                # RETURN [node in nodes(p) | node.id] as path
                # '''
                # with self.driver.session() as session:
                #     result = session.run(query, receiver=receiver, sender=sender)
                #     record = result.single()
                #     return record['path'] if record else None
                pass

            if self.G is None:
                return None

            # Build subgraph containing only ACCOUNT nodes and TRANSFER edges
            try:
                # Filter edges to extract TRANSFER relationships
                transfer_subgraph = nx.DiGraph()
                for u, v, k, data in self.G.edges(keys=True, data=True):
                    if data.get("type") == "TRANSFER":
                        transfer_subgraph.add_edge(u, v)

                if transfer_subgraph.has_node(receiver) and transfer_subgraph.has_node(sender):
                    path = nx.shortest_path(transfer_subgraph, source=receiver, target=sender)
                    if len(path) <= max_depth:
                        # Path is: receiver -> n1 -> n2 -> sender
                        # Full cycle includes sender: sender -> receiver -> n1 -> n2 -> sender
                        return [sender] + path
            except nx.NetworkXNoPath:
                return None
            except Exception as e:
                logger.error(f"Error finding cycle in graph: {e}")
            return None

    def get_shared_entity_accounts(self, entity_id: str, attr_type: str) -> List[str]:
        """
        Find all accounts that share a device or IP address.
        """
        with self.lock:
            if not self.use_mock:
                # Real Neo4j query
                # edge_type = f"USED_{attr_type}"
                # query = f'''
                # MATCH (a:Account)-[:{edge_type}]->(attr:{attr_type.capitalize()} {{id: $entity_id}})
                # RETURN a.id as account_id
                # '''
                # with self.driver.session() as session:
                #     result = session.run(query, entity_id=entity_id)
                #     return [record['account_id'] for record in result]
                pass

            if self.G is None:
                return []

            # Find incoming links from accounts to the entity_id
            accounts = []
            edge_type = f"USED_{attr_type}"
            for u, v, k, data in self.G.edges(keys=True, data=True):
                if v == entity_id and data.get("type") == edge_type:
                    accounts.append(u)
            return list(set(accounts))

    def get_account_metrics(self, account_id: str, precomputed_pr: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
        """
        Extract structural features for GNN node feature computation.
        """
        with self.lock:
            metrics = {
                "degree": 0,
                "in_degree": 0,
                "out_degree": 0,
                "pagerank": 0.0,
                "num_devices": 0,
                "num_ips": 0,
                "total_sent_amt": 0.0,
                "total_recv_amt": 0.0,
            }

            if self.G is None or not self.G.has_node(account_id):
                return metrics

            # Compute simple stats
            in_edges = self.G.in_edges(account_id, data=True)
            out_edges = self.G.out_edges(account_id, data=True)

            metrics["degree"] = self.G.degree(account_id)
            metrics["in_degree"] = self.G.in_degree(account_id)
            metrics["out_degree"] = self.G.out_degree(account_id)

            # Calculate transaction sums
            for u, v, data in in_edges:
                if data.get("type") == "TRANSFER":
                    metrics["total_recv_amt"] += data.get("amount", 0.0)

            for u, v, data in out_edges:
                if data.get("type") == "TRANSFER":
                    metrics["total_sent_amt"] += data.get("amount", 0.0)
                elif data.get("type") == "USED_DEVICE":
                    metrics["num_devices"] += 1
                elif data.get("type") == "USED_IP":
                    metrics["num_ips"] += 1

            # PageRank computation for the transfer graph
            if precomputed_pr is not None:
                metrics["pagerank"] = precomputed_pr.get(account_id, 0.0)
            else:
                try:
                    transfer_subgraph = nx.DiGraph()
                    for u, v, k, data in self.G.edges(keys=True, data=True):
                        if data.get("type") == "TRANSFER":
                            transfer_subgraph.add_edge(u, v)
                    if len(transfer_subgraph) > 0:
                        pr = nx.pagerank(transfer_subgraph, alpha=0.85)
                        metrics["pagerank"] = pr.get(account_id, 0.0)
                except Exception:
                    metrics["pagerank"] = 0.0

            return metrics

    def get_neighborhood_graph(self, center_nodes: List[str], depth: int = 2) -> Dict[str, Any]:
        """
        Extract sub-graph around a set of core nodes for D3/Vis.js visualization.
        """
        with self.lock:
            if self.G is None:
                return {"nodes": [], "edges": []}

            visited_nodes = set(center_nodes)
            current_layer = set(center_nodes)

            # BFS for neighborhood
            for _ in range(depth):
                next_layer = set()
                for node in current_layer:
                    if self.G.has_node(node):
                        # Neighbors in multi-directed graph: incoming and outgoing
                        neighbors = list(self.G.successors(node)) + list(self.G.predecessors(node))
                        for n in neighbors:
                            if n not in visited_nodes:
                                visited_nodes.add(n)
                                next_layer.add(n)
                current_layer = next_layer

            # Construct visual nodes
            nodes_list = []
            for node in visited_nodes:
                n_type = self.G.nodes[node].get("type", "ACCOUNT")
                nodes_list.append({
                    "id": node,
                    "label": node,
                    "type": n_type
                })

            # Construct visual edges
            edges_list = []
            seen_edges = set()
            for u, v, k, data in self.G.edges(keys=True, data=True):
                if u in visited_nodes and v in visited_nodes:
                    edge_type = data.get("type", "TRANSFER")
                    edge_id = f"{u}-{v}-{k}"
                    if edge_id not in seen_edges:
                        seen_edges.add(edge_id)
                        edge_data = {
                            "id": edge_id,
                            "from": u,
                            "to": v,
                            "label": edge_type,
                            "type": edge_type
                        }
                        if edge_type == "TRANSFER":
                            edge_data["label"] = f"₹{data.get('amount')}"
                            edge_data["amount"] = data.get("amount")
                        edges_list.append(edge_data)

            return {"nodes": nodes_list, "edges": edges_list}

# Singleton instance
graph_instance = GraphService()
