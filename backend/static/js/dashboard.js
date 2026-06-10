/* -------------------------------------------------------------
 * FraudShield AI - Dashboard Orchestration Core (ES6 JS)
 * ------------------------------------------------------------- */

let socket = null;
let networkGraph = null;
let transactionsMap = new Map(); // Store full transaction analysis results locally
let stats = {
    total: 0,
    blocked: 0,
    alerts: 0,
    totalRiskSum: 0.0
};

// Initialize Dashboard
document.addEventListener("DOMContentLoaded", () => {
    initWebSocket();
    loadHistoricalData();
    setupEventListeners();
});

// Setup Action Listeners
function setupEventListeners() {
    // Modal buttons
    const modal = document.getElementById("blacklist-modal");
    const btnShowBlacklist = document.getElementById("btn-show-blacklist");
    const btnCloseModal = document.getElementById("btn-close-modal");
    const btnAddBlacklist = document.getElementById("btn-add-blacklist");

    btnShowBlacklist.addEventListener("click", () => {
        modal.classList.remove("hidden");
        loadBlacklistData();
    });

    btnCloseModal.addEventListener("click", () => {
        modal.classList.add("hidden");
    });

    window.addEventListener("click", (e) => {
        if (e.target === modal) {
            modal.classList.add("hidden");
        }
    });

    // Manual Block inputs
    btnAddBlacklist.addEventListener("click", submitManualBlacklist);

    // Blacklist from audit panel
    document.getElementById("btn-block-account").addEventListener("click", () => {
        const senderId = document.getElementById("audit-sender").textContent;
        if (senderId) {
            blockEntity(senderId, "ACCOUNT", "Blocked by analyst review");
        }
    });

    document.getElementById("btn-block-device").addEventListener("click", () => {
        const deviceId = document.getElementById("audit-device").textContent;
        if (deviceId) {
            blockEntity(deviceId, "DEVICE", "Blocked by analyst review");
        }
    });
}

// Fetch historical transactions and metrics on boot
async function loadHistoricalData() {
    try {
        const [txResponse, alertResponse] = await Promise.all([
            fetch("/api/transactions"),
            fetch("/api/alerts")
        ]);
        
        const txs = await txResponse.json();
        const alerts = await alertResponse.json();

        stats.alerts = alerts.length;
        document.getElementById("stat-alerts").textContent = stats.alerts;

        if (txs.length > 0) {
            const tbody = document.getElementById("transaction-feed-body");
            tbody.innerHTML = ""; // Clear loader placeholder
            
            // Loop in reverse so latest appear in order
            for (let i = txs.length - 1; i >= 0; i--) {
                addTransactionToUI(txs[i], false);
            }
        }
        updateKPIs();
    } catch (e) {
        console.error("Error loading historical data:", e);
    }
}

// WebSocket initialization and event handling
function initWebSocket() {
    const loc = window.location;
    const wsUri = (loc.protocol === "https:" ? "wss:" : "ws:") + "//" + loc.host + "/ws/live";
    
    socket = new WebSocket(wsUri);

    socket.onopen = () => {
        console.log("WebSocket connection established successfully");
        document.getElementById("connection-status").textContent = "Live Stream Connected";
        document.getElementById("connection-status").parentElement.querySelector(".pulse-dot").className = "pulse-dot green";
    };

    socket.onclose = () => {
        console.warn("WebSocket connection lost. Reconnecting in 3 seconds...");
        document.getElementById("connection-status").textContent = "Disconnected (Reconnecting...)";
        document.getElementById("connection-status").parentElement.querySelector(".pulse-dot").className = "pulse-dot";
        setTimeout(initWebSocket, 3000);
    };

    socket.onmessage = (event) => {
        const payload = JSON.parse(event.data);
        const { event_type, data } = payload;

        if (event_type === "transaction_processed") {
            addTransactionToUI(data, true);
        } else if (event_type === "fraud_alert") {
            stats.alerts += 1;
            document.getElementById("stat-alerts").textContent = stats.alerts;
            triggerAlertGlow();
        } else if (event_type === "blacklist_updated") {
            loadBlacklistData();
        }
    };
}

// Add transaction log entry to DOM table
function addTransactionToUI(txnResult, isNew = true) {
    const tx = txnResult.transaction;
    const risk = txnResult.risk_score;
    const decision = txnResult.decision;
    const txId = tx.transaction_id;

    // Cache the whole analysis block for audit inspection on click
    transactionsMap.set(txId, txnResult);

    const tbody = document.getElementById("transaction-feed-body");
    
    // Remove empty-state row if it exists
    const emptyRow = tbody.querySelector(".empty-row");
    if (emptyRow) {
        tbody.removeChild(emptyRow);
    }

    const row = document.createElement("tr");
    row.id = `row-${txId}`;
    if (isNew) {
        row.classList.add("new-row");
    }
    
    let badgeClass = "badge-approved";
    if (decision === "BLOCKED") badgeClass = "badge-blocked";
    else if (decision === "REVIEW") badgeClass = "badge-review";

    row.innerHTML = `
        <td><strong>${txId}</strong></td>
        <td>${tx.sender_id}</td>
        <td>${tx.receiver_id}</td>
        <td class="text-amount">₹${parseFloat(tx.amount).toLocaleString('en-IN')}</td>
        <td><span class="badge ${badgeClass}">${decision}</span></td>
    `;

    row.addEventListener("click", () => selectTransactionForAudit(txId));

    // Prepend to top of the table list
    tbody.insertBefore(row, tbody.firstChild);

    // Update internal metrics counts
    stats.total += 1;
    if (decision === "BLOCKED") {
        stats.blocked += 1;
    }
    stats.totalRiskSum += risk;

    updateKPIs();

    // Prune excessive rows from list to preserve browser performance
    if (tbody.children.length > 50) {
        tbody.removeChild(tbody.lastChild);
    }
}

// Update KPI Metrics UI
function updateKPIs() {
    document.getElementById("stat-total-tx").textContent = stats.total;
    document.getElementById("stat-blocked-tx").textContent = stats.blocked;
    
    const avgRisk = stats.total > 0 ? (stats.totalRiskSum / stats.total) * 100 : 0.0;
    document.getElementById("stat-avg-risk").textContent = `${avgRisk.toFixed(1)}%`;
}

// Select a specific transaction for audit panel details
function selectTransactionForAudit(txId) {
    const txnResult = transactionsMap.get(txId);
    if (!txnResult) return;

    // Set row highlight
    document.querySelectorAll("#transaction-feed-body tr").forEach(tr => {
        tr.classList.remove("active-audit");
    });
    const selectedRow = document.getElementById(`row-${txId}`);
    if (selectedRow) {
        selectedRow.classList.add("active-audit");
    }

    // Toggle visible layouts
    document.getElementById("audit-content-empty").classList.add("hidden");
    const container = document.getElementById("audit-content-active");
    container.classList.remove("hidden");

    // Populate metadata
    const tx = txnResult.transaction;
    document.getElementById("active-txn-badge").textContent = txnResult.decision;
    document.getElementById("active-txn-badge").className = `badge badge-${txnResult.decision.toLowerCase()}`;
    
    document.getElementById("audit-tx-id").textContent = tx.transaction_id;
    document.getElementById("audit-tx-amount").textContent = `₹${parseFloat(tx.amount).toLocaleString('en-IN')}`;
    document.getElementById("audit-sender").textContent = tx.sender_id;
    document.getElementById("audit-vpa").textContent = tx.vpa;
    document.getElementById("audit-location").textContent = tx.location;
    document.getElementById("audit-device").textContent = tx.device_id;

    // Risk indicator
    const riskPercentage = Math.round(txnResult.risk_score * 100);
    document.getElementById("audit-risk-value").textContent = `${riskPercentage}%`;
    const riskFill = document.getElementById("audit-risk-fill");
    riskFill.style.width = `${riskPercentage}%`;
    
    // Color transitions for risk fill
    if (txnResult.risk_score >= 0.8) {
        riskFill.style.background = "var(--neon-red)";
    } else if (txnResult.risk_score >= 0.4) {
        riskFill.style.background = "var(--neon-orange)";
    } else {
        riskFill.style.background = "var(--neon-green)";
    }

    // Explanation text
    document.getElementById("audit-explanation").textContent = txnResult.explanation;

    // Agent Diagnostic Logs
    updateAgentDiagnostics(txnResult.agent_logs);

    // Build Graph visualization
    renderGraph(txnResult.graph_context, tx.sender_id, tx.receiver_id);
}

// Populate the agent logs panel
function updateAgentDiagnostics(logs) {
    // Map agent tags in HTML to names from standard backend logs
    const agentsMap = {
        "Transaction Monitor Agent": "agent-monitor",
        "Device Intelligence Agent": "agent-device",
        "Identity Verification Agent": "agent-identity",
        "Pattern Matcher Agent": "agent-pattern",
        "Fraud Investigator Agent": "agent-investigator",
        "Decision Agent": "agent-decision"
    };

    // Reset status and logs
    Object.values(agentsMap).forEach(id => {
        const el = document.getElementById(id);
        el.querySelector(".agent-indicator").className = "agent-indicator";
        el.querySelector(".agent-msg").textContent = "Idle...";
    });

    // Populate from log updates
    logs.forEach(log => {
        const elementId = agentsMap[log.agent_name];
        if (!elementId) return;

        const row = document.getElementById(elementId);
        const indicator = row.querySelector(".agent-indicator");
        const msg = row.querySelector(".agent-msg");

        msg.textContent = log.message;

        // Apply visual classes
        let indClass = "agent-indicator info";
        if (log.status === "COMPLETED") indClass = "agent-indicator completed";
        else if (log.status === "WARNING") indClass = "agent-indicator warning";
        else if (log.status === "CRITICAL") indClass = "agent-indicator critical";

        indicator.className = indClass;
    });
}

// Render Graph Network (Vis.js)
function renderGraph(graphContext, sender, receiver) {
    const container = document.getElementById("network-graph-container");
    container.innerHTML = ""; // Clear placeholder

    const nodesData = graphContext.nodes.map(node => {
        let color = "#3b82f6"; // default blue (Account)
        let iconCode = "\uf2c2"; // default user index
        
        if (node.type === "DEVICE") {
            color = "#8b5cf6"; // Purple (Device)
            iconCode = "\uf3cd"; // Mobile
        } else if (node.type === "IP") {
            color = "#f59e0b"; // Gold/Amber (IP)
            iconCode = "\uf124"; // Location arrow / IP
        } else if (node.type === "VPA") {
            color = "#10b981"; // Green (VPA)
            iconCode = "\uf0d6"; // Wallet / Money bill
        }

        // Highlight active counter-parties
        let border = "rgba(255,255,255,0.1)";
        let size = 20;
        if (node.id === sender || node.id === receiver) {
            border = "#ef4444";
            size = 28;
        }

        return {
            id: node.id,
            label: node.label,
            color: {
                background: color,
                border: border,
                highlight: { background: color, border: "#fff" }
            },
            shape: "dot",
            size: size,
            title: `Type: ${node.type}`
        };
    });

    const edgesData = graphContext.edges.map(edge => {
        let color = "rgba(255,255,255,0.2)"; // gray relationship
        let dashes = false;
        
        if (edge.type === "TRANSFER") {
            color = "rgba(59, 130, 246, 0.7)";
            if (edge.amount > 50000) color = "rgba(239, 68, 68, 0.8)";
        } else {
            dashes = true;
        }

        return {
            id: edge.id,
            from: edge.from,
            to: edge.to,
            label: edge.label || "",
            font: { size: 10, fill: "#8b9bb4", color: "#8b9bb4", strokeWidth: 0 },
            color: color,
            dashes: dashes,
            arrows: { to: { enabled: true, scaleFactor: 0.6 } }
        };
    });

    const data = {
        nodes: new vis.DataSet(nodesData),
        edges: new vis.DataSet(edgesData)
    };

    const options = {
        physics: {
            forceAtlas2Based: {
                gravitationalConstant: -50,
                centralGravity: 0.01,
                springLength: 100,
                springConstant: 0.08
            },
            solver: "forceAtlas2Based",
            stabilization: { iterations: 150 }
        },
        interaction: {
            hover: true,
            tooltipDelay: 200
        }
    };

    networkGraph = new vis.Network(container, data, options);
}

// Threat Blacklist Manager Functions
async function loadBlacklistData() {
    try {
        const response = await fetch("/api/blacklist");
        const list = await response.json();
        const tbody = document.getElementById("blacklist-table-body");
        tbody.innerHTML = "";

        if (list.length === 0) {
            tbody.innerHTML = "<tr><td colspan='4' style='text-align: center; color: var(--color-text-secondary);'>No blocked threats currently active</td></tr>";
            return;
        }

        list.forEach(item => {
            const row = document.createElement("tr");
            const dateStr = new Date(item.timestamp).toLocaleString();
            row.innerHTML = `
                <td><code>${item.entity_id}</code></td>
                <td><span class="badge ${item.entity_type === 'ACCOUNT' ? 'badge-blocked' : 'badge-review'}">${item.entity_type}</span></td>
                <td>${item.reason}</td>
                <td>${dateStr}</td>
            `;
            tbody.appendChild(row);
        });
    } catch (e) {
        console.error("Error loading blacklist data:", e);
    }
}

async function submitManualBlacklist() {
    const entityId = document.getElementById("blacklist-entity-id").value.trim();
    const entityType = document.getElementById("blacklist-entity-type").value;
    const reason = document.getElementById("blacklist-reason").value.trim() || "Manual override";

    if (!entityId) {
        alert("Please enter a valid Entity ID");
        return;
    }

    await blockEntity(entityId, entityType, reason);
    
    // Clear inputs
    document.getElementById("blacklist-entity-id").value = "";
    document.getElementById("blacklist-reason").value = "";
}

async function blockEntity(id, type, reason) {
    try {
        const response = await fetch("/api/blacklist", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ entity_id: id, entity_type: type, reason: reason })
        });
        const result = await response.json();
        if (result.status === "success") {
             console.log(`Successfully blocked ${id}`);
        } else {
             alert(result.detail || "Failed to block entity");
        }
    } catch (e) {
        console.error("Error blacklisting entity:", e);
    }
}

// Visual layout helper for alert pulses
function triggerAlertGlow() {
    const kpiAlerts = document.getElementById("stat-alerts").closest(".kpi-card");
    kpiAlerts.style.boxShadow = "0 0 25px rgba(239, 68, 68, 0.4)";
    kpiAlerts.style.borderColor = "var(--neon-red)";
    
    setTimeout(() => {
        kpiAlerts.style.boxShadow = "";
        kpiAlerts.style.borderColor = "";
    }, 1500);
}
