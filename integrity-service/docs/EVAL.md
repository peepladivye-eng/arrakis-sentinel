# Integrity evaluation (simulation, synthetic data)

Test seeds 71-90, 672 ticks each. Targets: recall >= 0.80 at precision >= 0.70, false positives <= 2%, AUC >= 0.90.

| Pattern | n | Recall | Precision |
|---|---|---|---|
| phantom_harvest | 61 | 1.0 | 0.803 |
| water_diversion | 51 | 1.0 | 0.773 |
| structuring | 224 | 0.924 | 0.932 |
| wash_trading | 181 | 1.0 | 0.923 |
| price_manipulation | 65 | 0.985 | 0.81 |
| ghost_vendor | 257 | 0.992 | 0.944 |
| under_declared | 65 | 1.0 | 0.812 |
| fuel_theft | 57 | 1.0 | 0.792 |
| collusion_ring | 561 | 0.865 | 0.97 |

False positive rate 0.0002, ROC-AUC 0.9515, fraud share 0.0202.

Fraud loss in solari per 7 days (mean, 95% bootstrap): {'baseline': [382235, [337768, 424116]], 'sentinel_no_trust': [382235, [336172, 423933]], 'sentinel_full': [309408, [262462, 352467]]}
Full minus baseline: [-72827, [-82055, -63276]]

## Limits
- We wrote both the generator and the detectors, so these scores flatter the detectors.
- Honest traffic never forms payment cycles, which makes wash trading and rings easier to spot.
- A flag can be raised on an earlier payment after it has settled: recall counts it, fraud loss does not.
- No isolation forest (the plan lists one).
- Injected wash, ring and ghost payments never have a physical record, and the ring and ghost detectors rely on that.
- The ring detector looks only at two-way payment pairs, not the plan's 80% internal-volume rule, which honest trade swamped.
