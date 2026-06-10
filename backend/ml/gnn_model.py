import torch
import torch.nn as nn
import torch.nn.functional as F
import torch.optim as optim
import numpy as np
import logging
import threading
from typing import Dict, Any, List, Tuple
from backend.services.graph_service import graph_instance
from backend.services.db_service import db_instance

logger = logging.getLogger("gnn_model")

class GraphSAGELayer(nn.Module):
    """
    A custom GraphSAGE layer implementing:
    h_v = ReLU( W_self * h_v + W_neigh * Mean_{u in N(v)}(h_u) )
    """
    def __init__(self, in_features: int, out_features: int):
        super().__init__()
        self.linear_self = nn.Linear(in_features, out_features)
        self.linear_neigh = nn.Linear(in_features, out_features)

    def forward(self, x: torch.Tensor, adj: torch.Tensor) -> torch.Tensor:
        # x: [num_nodes, in_features]
        # adj: [num_nodes, num_nodes] (adjacency/degree-normalized matrix)
        h_self = self.linear_self(x)
        # Aggregate neighbor features
        neigh_agg = torch.matmul(adj, x)
        h_neigh = self.linear_neigh(neigh_agg)
        return F.relu(h_self + h_neigh)

class TransactionGNN(nn.Module):
    """
    Graph Neural Network for Transaction Link Prediction and Node Classification.
    Takes node features and adjacency matrix, outputs risk score for a transaction.
    """
    def __init__(self, feature_dim: int = 8, hidden_dim: int = 16):
        super().__init__()
        self.sage1 = GraphSAGELayer(feature_dim, hidden_dim)
        self.sage2 = GraphSAGELayer(hidden_dim, hidden_dim)
        
        # Link Classifier: Classifies the edge between sender & receiver
        # Concatenates sender and receiver embeddings
        self.classifier = nn.Linear(hidden_dim * 2, 1)

    def forward(self, x: torch.Tensor, adj: torch.Tensor, sender_indices: torch.Tensor, receiver_indices: torch.Tensor) -> torch.Tensor:
        # Compute node embeddings
        h = self.sage1(x, adj)
        h = self.sage2(h, adj)
        
        # Extract embeddings for sender and receiver (batched/vectorized index gather)
        h_sender = h[sender_indices]
        h_receiver = h[receiver_indices]
        
        # Concatenate edge representation
        edge_rep = torch.cat([h_sender, h_receiver], dim=-1)
        
        # Binary prediction (logit)
        logit = self.classifier(edge_rep)
        return logit

class GNNModelManager:
    def __init__(self):
        self.feature_dim = 8
        self.hidden_dim = 16
        self.model = TransactionGNN(self.feature_dim, self.hidden_dim)
        self.optimizer = optim.Adam(self.model.parameters(), lr=0.01, weight_decay=1e-4)
        
        # Lock to prevent overlapping training threads
        self.train_lock = threading.Lock()
        
        # In-memory mapping of node ID -> index for the tensor matrices
        self.node_to_idx: Dict[str, int] = {}
        self.idx_to_node: List[str] = []

    def _prepare_graph_data(self) -> Tuple[torch.Tensor, torch.Tensor, Dict[str, int]]:
        """
        Builds feature matrix X and normalized adjacency matrix A from GraphService.
        """
        with graph_instance.lock:
            if graph_instance.G is None or len(graph_instance.G.nodes) == 0:
                # Fallback for empty graph
                x = torch.zeros((2, self.feature_dim))
                adj = torch.eye(2)
                node_map = {"ACC-DUMMY-1": 0, "ACC-DUMMY-2": 1}
                return x, adj, node_map

            nodes = list(graph_instance.G.nodes)
            num_nodes = len(nodes)
            node_map = {node_id: idx for idx, node_id in enumerate(nodes)}
            
            # 1. Build Adjacency Matrix
            adj_matrix = np.zeros((num_nodes, num_nodes), dtype=np.float32)
            for u, v in graph_instance.G.edges(keys=False):
                u_idx = node_map[u]
                v_idx = node_map[v]
                adj_matrix[u_idx, v_idx] = 1.0
                # Make it symmetric for undirected-style message passing
                adj_matrix[v_idx, u_idx] = 1.0

            # Add self-loops to avoid division by zero and include self-information
            adj_matrix += np.eye(num_nodes, dtype=np.float32)

            # Row-normalize adjacency matrix: D^-1 * A
            row_sums = adj_matrix.sum(axis=1)
            d_inv = np.zeros_like(row_sums)
            np.power(row_sums, -1.0, where=row_sums>0, out=d_inv)
            d_mat = np.diag(d_inv)
            adj_normalized = np.dot(d_mat, adj_matrix)

            # Precompute PageRank once for all nodes to optimize performance
            precomputed_pr = {}
            try:
                import networkx as nx
                if nx is not None and graph_instance.G is not None:
                    transfer_subgraph = nx.DiGraph()
                    for u, v, k, data in graph_instance.G.edges(keys=True, data=True):
                        if data.get("type") == "TRANSFER":
                            transfer_subgraph.add_edge(u, v)
                    if len(transfer_subgraph) > 0:
                        precomputed_pr = nx.pagerank(transfer_subgraph, alpha=0.85)
            except Exception as e:
                logger.error(f"Error precomputing PageRank: {e}")

            # 2. Build Feature Matrix X
            # Features: [in_degree, out_degree, total_sent, total_recv, num_devices, num_ips, pagerank, blacklisted]
            features = np.zeros((num_nodes, self.feature_dim), dtype=np.float32)
            
            for node_id, idx in node_map.items():
                metrics = graph_instance.get_account_metrics(node_id, precomputed_pr=precomputed_pr)
                is_black = 1.0 if db_instance.is_blacklisted(node_id) else 0.0
                
                features[idx, 0] = np.log1p(metrics["in_degree"])
                features[idx, 1] = np.log1p(metrics["out_degree"])
                features[idx, 2] = np.log1p(metrics["total_sent_amt"])
                features[idx, 3] = np.log1p(metrics["total_recv_amt"])
                features[idx, 4] = np.log1p(metrics["num_devices"])
                features[idx, 5] = np.log1p(metrics["num_ips"])
                features[idx, 6] = metrics["pagerank"]
                features[idx, 7] = is_black

            x = torch.tensor(features, dtype=torch.float32)
            adj = torch.tensor(adj_normalized, dtype=torch.float32)
            
            return x, adj, node_map

    def predict_risk(self, sender: str, receiver: str) -> float:
        """
        Evaluate risk score [0, 1] for a transaction between sender and receiver.
        """
        try:
            self.model.eval()
            with torch.no_grad():
                # Dynamically construct features based on the latest graph state
                x, adj, node_map = self._prepare_graph_data()
                
                # Check if sender and receiver are in the mapping
                if sender not in node_map:
                    # Dynamically add to node_map for local inference
                    node_map[sender] = len(node_map)
                    # Extend X and Adj
                    x = torch.cat([x, torch.zeros((1, self.feature_dim))], dim=0)
                    new_adj = torch.zeros((x.shape[0], x.shape[0]))
                    new_adj[:-1, :-1] = adj
                    new_adj[-1, -1] = 1.0
                    adj = new_adj

                if receiver not in node_map:
                    node_map[receiver] = len(node_map)
                    x = torch.cat([x, torch.zeros((1, self.feature_dim))], dim=0)
                    new_adj = torch.zeros((x.shape[0], x.shape[0]))
                    new_adj[:-1, :-1] = adj
                    new_adj[-1, -1] = 1.0
                    adj = new_adj

                sender_idx = node_map[sender]
                receiver_idx = node_map[receiver]
                
                # Vectorized parameters
                sender_t = torch.tensor([sender_idx], dtype=torch.long)
                receiver_t = torch.tensor([receiver_idx], dtype=torch.long)
                
                logit = self.model(x, adj, sender_t, receiver_t)
                prob = torch.sigmoid(logit).item()
                return float(prob)
        except Exception as e:
            logger.error(f"Error predicting risk with GNN: {e}", exc_info=True)
            return 0.2  # Neutral default risk

    def retrain_model(self) -> float:
        """
        Perform a self-supervised training cycle on the current network structure.
        Lables transactions as anomalous (1) if they involve blacklisted nodes or cycles.
        Returns the final loss.
        """
        # Try to acquire the training lock. If busy, skip this cycle.
        if not self.train_lock.acquire(blocking=False):
            logger.debug("GNN retraining already in progress, skipping this cycle.")
            return 0.0

        try:
            train_pairs = []
            labels = []
            
            with graph_instance.lock:
                if graph_instance.G is None or len(graph_instance.G.edges) == 0:
                    return 0.0

                self.model.train()
                x, adj, node_map = self._prepare_graph_data()
                
                # Find all TRANSFER edges
                for u, v, k, data in graph_instance.G.edges(keys=True, data=True):
                    if data.get("type") == "TRANSFER" and u in node_map and v in node_map:
                        u_idx = node_map[u]
                        v_idx = node_map[v]
                        train_pairs.append((u_idx, v_idx))
                        
                        # Create pseudo-label
                        # 1. Cycle exists?
                        has_cycle = graph_instance.find_transaction_cycle(u, v) is not None
                        # 2. Blacklisted parties involved?
                        is_black = db_instance.is_blacklisted(u) is not None or db_instance.is_blacklisted(v) is not None
                        
                        label = 1.0 if (has_cycle or is_black) else 0.0
                        labels.append(label)

            if len(train_pairs) == 0:
                return 0.0

            # Convert to tensors
            labels_t = torch.tensor(labels, dtype=torch.float32).unsqueeze(1)
            senders_t = torch.tensor([p[0] for p in train_pairs], dtype=torch.long)
            receivers_t = torch.tensor([p[1] for p in train_pairs], dtype=torch.long)
            
            # Vectorized training across 5 epochs
            epoch_loss = 0.0
            for epoch in range(5):
                self.optimizer.zero_grad()
                logits = self.model(x, adj, senders_t, receivers_t)
                loss = F.binary_cross_entropy_with_logits(logits, labels_t)
                loss.backward()
                self.optimizer.step()
                epoch_loss = loss.item()
                
            logger.info(f"Retrained GNN model on {len(train_pairs)} transactions. Final Loss: {epoch_loss:.4f}")
            return epoch_loss
        except Exception as e:
            logger.error(f"Error retraining GNN model: {e}")
            return 0.0
        finally:
            self.train_lock.release()

# Singleton manager instance
gnn_manager = GNNModelManager()
