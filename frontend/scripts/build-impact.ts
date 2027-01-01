/**
 * Builds public/eval/impact.json from the two services' evaluation artifacts:
 *   ../world-service/artifacts/eval/ablation.json          (spice, losses, shortage, net profit)
 *   ../integrity-service/artifacts/eval/fraud_ablation.json (fraud loss)
 * Both cover the same 20 test seeds (71-90), 7 sim days each. Numbers are copied, never edited.
 * Run: npm run impact   (re-run whenever either service re-runs its evaluation)
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

type Arm = 'baseline' | 'sentinel_no_trust' | 'sentinel_full';
const ARMS: readonly Arm[] = ['baseline', 'sentinel_no_trust', 'sentinel_full'];

interface Ci { mean: number; lo: number; hi: number }
interface Paired extends Ci { excludes_zero: boolean }

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, '..', '..');
const worldPath = path.join(root, 'world-service', 'artifacts', 'eval', 'ablation.json');
const integrityPath = path.join(root, 'integrity-service', 'artifacts', 'eval', 'fraud_ablation.json');
const outPath = path.resolve(here, '..', 'public', 'eval', 'impact.json');

function readJson(p: string): Record<string, unknown> {
  return JSON.parse(fs.readFileSync(p, 'utf8')) as Record<string, unknown>;
}

const world = readJson(worldPath) as {
  ticks: number;
  main: {
    seeds: number[];
    arms: Record<Arm, Record<string, Ci>>;
    paired: Record<string, Record<string, Paired>>;
  };
  assumptions: Record<string, number | string>;
};

const rows: Array<Record<string, unknown>> = [];
const worldKpis: Array<[string, string, string, 'higher' | 'lower', number]> = [
  ['spice_delivered_t', 'Spice delivered', 't', 'higher', 0],
  ['harvesters_lost', 'Harvesters lost', '', 'lower', 2],
  ['water_shortage_hours', 'Water-shortage outpost-hours', 'h', 'lower', 1],
  ['net_profit', 'Net profit before fraud', 'SOL', 'higher', 0],
];
for (const [key, label, unit, betterWhen, decimals] of worldKpis) {
  const d = world.main.paired.sentinel_full?.[key];
  rows.push({
    id: key,
    label,
    unit,
    betterWhen,
    decimals,
    values: ARMS.map((a) => world.main.arms[a]?.[key]?.mean ?? null),
    diff: d ? { mean: d.mean, lo: d.lo, hi: d.hi, significant: d.excludes_zero } : null,
    source: 'world',
  });
}

let integritySeeds: number[] | null = null;
if (fs.existsSync(integrityPath)) {
  const fraud = readJson(integrityPath) as {
    seeds: [number, number];
    fraud_loss: Record<Arm, [number, [number, number]]>;
    full_minus_baseline: [number, [number, number]];
  };
  integritySeeds = fraud.seeds;
  const [mean, [lo, hi]] = fraud.full_minus_baseline;
  rows.push({
    id: 'fraud_loss',
    label: 'Fraud loss',
    unit: 'SOL',
    betterWhen: 'lower',
    decimals: 0,
    values: ARMS.map((a) => fraud.fraud_loss[a]?.[0] ?? null),
    diff: { mean, lo, hi, significant: lo > 0 || hi < 0 },
    source: 'integrity',
  });
}

const seeds = world.main.seeds;
const out = {
  generatedFrom: [path.relative(root, worldPath), path.relative(root, integrityPath)],
  seeds: { first: seeds[0], last: seeds[seeds.length - 1], count: seeds.length },
  integritySeeds,
  ticksPerRun: world.ticks,
  arms: ARMS,
  rows,
  assumptions: world.assumptions,
  note: 'Simulation results: synthetic, seeded worlds. Mean over test seeds; difference is Sentinel + Trust minus Baseline with a 95% paired bootstrap interval.',
};

fs.mkdirSync(path.dirname(outPath), { recursive: true });
fs.writeFileSync(outPath, `${JSON.stringify(out, null, 2)}\n`);
console.log(`[impact] wrote ${path.relative(process.cwd(), outPath)} (${rows.length} rows, seeds ${out.seeds.first}-${out.seeds.last})`);
