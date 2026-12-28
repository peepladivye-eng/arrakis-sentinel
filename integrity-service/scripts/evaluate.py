"""Metrics and fraud-loss ablation on test seeds 71-90. Writes artifacts/eval and docs/EVAL.md."""
import json

import numpy as np

from sentinel_integrity.config import ROOT
from sentinel_integrity.engine import POLICIES, Engine
from sentinel_integrity.fraud import PATTERNS

SEEDS, TICKS = range(71, 91), 672
loss = {p: [] for p in POLICIES}
labels, scores = [], []
for seed in SEEDS:
    for policy in POLICIES:
        eng = Engine(seed, policy)
        for _ in range(TICKS):
            eng.step()
        loss[policy].append(eng.fraud_loss)
        if policy == "sentinel_full":
            for tx_id in eng.det.txs:
                labels.append(eng.gen.truth.get(tx_id))
                scores.append(eng.det.score(tx_id))
    print("seed", seed, "done")

scores_a = np.array(scores)
is_fraud = np.array([x is not None for x in labels])
flag = scores_a >= 0.6
fp = int((flag & ~is_fraud).sum())
patterns = {}
for p in PATTERNS:
    m = np.array([x == p for x in labels])
    tp = int((flag & m).sum())
    patterns[p] = {"n": int(m.sum()), "recall": round(tp / max(m.sum(), 1), 3),
                   "precision": round(tp / max(tp + fp, 1), 3)}
# ROC-AUC by tie-averaged ranks
_, inv, counts = np.unique(scores_a, return_inverse=True, return_counts=True)
ranks = (np.cumsum(counts) - (counts - 1) / 2)[inv]
n1, n0 = int(is_fraud.sum()), int((~is_fraud).sum())
auc = (ranks[is_fraud].sum() - n1 * (n1 + 1) / 2) / (n1 * n0)
fraud = {"patterns": patterns, "false_positive_rate": round(fp / n0, 4), "roc_auc": round(float(auc), 4),
         "transactions": len(labels), "fraud_share": round(n1 / len(labels), 4)}

rng = np.random.default_rng(0)


def interval(x):
    means = rng.choice(x, size=(10000, len(x))).mean(axis=1)
    return [round(float(np.mean(x))), [round(float(np.percentile(means, q))) for q in (2.5, 97.5)]]


ablation = {"seeds": [71, 90], "fraud_loss": {p: interval(np.array(v)) for p, v in loss.items()},
            "full_minus_baseline": interval(np.array(loss["sentinel_full"]) - np.array(loss["baseline"]))}
out = ROOT / "artifacts" / "eval"
out.mkdir(parents=True, exist_ok=True)
(out / "fraud.json").write_text(json.dumps(fraud, indent=1))
(out / "fraud_ablation.json").write_text(json.dumps(ablation, indent=1))
rows = "\n".join(f"| {p} | {v['n']} | {v['recall']} | {v['precision']} |" for p, v in patterns.items())
(ROOT / "docs" / "EVAL.md").write_text(f"""# Integrity evaluation (simulation, synthetic data)

Test seeds 71-90, {TICKS} ticks each. Targets: recall >= 0.80 at precision >= 0.70, false positives <= 2%, AUC >= 0.90.

| Pattern | n | Recall | Precision |
|---|---|---|---|
{rows}

False positive rate {fraud['false_positive_rate']}, ROC-AUC {fraud['roc_auc']}, fraud share {fraud['fraud_share']}.

Fraud loss in solari per 7 days (mean, 95% bootstrap): {ablation['fraud_loss']}
Full minus baseline: {ablation['full_minus_baseline']}

## Limits
- We wrote both the generator and the detectors, so these scores flatter the detectors.
- Honest traffic never forms payment cycles, which makes wash trading and rings easier to spot.
- A flag can be raised on an earlier payment after it has settled: recall counts it, fraud loss does not.
- No isolation forest (the plan lists one).
- Injected wash, ring and ghost payments never have a physical record, and the ring and ghost detectors rely on that.
- The ring detector looks only at two-way payment pairs, not the plan's 80% internal-volume rule, which honest trade swamped.
""")
print(json.dumps(fraud, indent=1), json.dumps(ablation))
