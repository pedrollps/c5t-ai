"""c5t gateway: picks the worker model for each turn and keeps a receipt of every call.

Parts: config (TOML), router (local model on llama-server), routing (our rules), workers
(headless CLI launchers), receipts (chained JSONL), service (one turn), app (HTTP).
"""

__version__ = "0.1.0a1"
