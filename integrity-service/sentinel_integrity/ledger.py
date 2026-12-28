"""Hash-chained ledger with a private replica. Tamper evidence for one writer, not a blockchain."""
import copy
import hashlib
import json


def digest(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def block_hash(b: dict) -> str:
    text = "|".join(str(b[k]) for k in ("index", "tick", "prev_hash", "tx_digest", "telemetry_digest"))
    return hashlib.sha256(text.encode()).hexdigest()


class Ledger:
    def __init__(self):
        self.blocks: list[dict] = []
        self._replica: list[dict] = []

    def append(self, tick: int, txs: list[dict], telemetry: list[dict]) -> dict:
        block = {"index": len(self.blocks), "tick": tick,
                 "prev_hash": self.blocks[-1]["hash"] if self.blocks else "0" * 64,
                 "tx_digest": digest(txs), "telemetry_digest": digest(telemetry),
                 "txs": copy.deepcopy(txs), "telemetry": copy.deepcopy(telemetry)}
        block["hash"] = block_hash(block)
        self.blocks.append(block)
        self._replica.append(copy.deepcopy(block))
        return block

    def verify(self) -> int | None:
        """Index of the first bad block, or None if the chain is intact."""
        if len(self.blocks) != len(self._replica):
            return min(len(self.blocks), len(self._replica))
        prev = "0" * 64
        for i, (b, r) in enumerate(zip(self.blocks, self._replica)):
            if b != r and (b["index"] != i or b["prev_hash"] != prev or b["hash"] != block_hash(b) or b["hash"] != r["hash"]
                    or digest(b["txs"]) != b["tx_digest"] or digest(b["telemetry"]) != b["telemetry_digest"]):
                return i
            if b != r:  # re-hashed consistently but not what was recorded
                return i
            prev = b["hash"]
        return None

    def tamper(self, index: int, tx: int, field: str, value) -> None:
        """Demo only: edits the live chain, never the replica."""
        self.blocks[index]["txs"][tx][field] = value

    def altered_owners(self, index: int) -> set[str]:
        """Senders (as originally recorded) of the transactions that were changed."""
        live = {t["id"]: t for t in self.blocks[index]["txs"]}
        return {t["from_id"] for t in self._replica[index]["txs"] if live.get(t["id"]) != t}

    def restore(self, index: int) -> None:
        self.blocks[index] = copy.deepcopy(self._replica[index])
