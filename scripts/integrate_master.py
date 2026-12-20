"""739 (tsumtsum.app) + 34 (official cutout, size-adjusted) master integration.
No overwrite of inputs, no push. Output: master-repo/data/master-integrated-2026-12-21.json
+ master-integration-verification.json
Matcher: same formula as tsum741/verify741.py
 (grid32, safe cut weight, alpha foreground weight,
  similarity = 0.5*grid + 0.2*hist + 0.3*grad), fixed placement.
"""
import base64, collections, json, os, re, sys, unicodedata
import numpy as np
sys.path.insert(0, os.path.expanduser('~/workspace/tsumutsumu-migration/id-experiments'))
from common import Feature

BASE = os.path.expanduser('~/workspace/tsumutsumu-migration')
SAFE = dict(x0=0.02, x1=0.98, y0=0.08, y1=0.72, badge_x=0.68, badge_y=0.30)

def safe_weight(grid=32):
    yy, xx = np.mgrid[0:grid, 0:grid]
    u, v = (xx + 0.5) / grid, (yy + 0.5) / grid
    w = np.ones((grid, grid))
    w[v > SAFE['y1']] = 0.0
    w[v < SAFE['y0']] = 0.0
    w[(u > SAFE['badge_x']) & (v < SAFE['badge_y'])] = 0.0
    w[(u < SAFE['x0']) | (u > SAFE['x1'])] = 0.0
    return w
SW = safe_weight()

def norm_name(name):
    s = unicodedata.normalize('NFKC', name)
    s = s.replace('(チャーム)', '〈チャーム〉').replace('(セット)', '〈セット〉')
    s = s.replace('+', '＋').replace('&', '＆')
    s = re.sub(r'\s+', '', s)
    return s

# display-name corrections with alias kept (official notation, per MISSING_CUTOUT_ALL.md)
RENAME = {'トレイ・クレーバー': 'トレイ・クローバー'}
ALIASES = {
    'lorcana_woody': ['ロルカナウッディ(変身)'],
    'lorcana_belle': ['ロルカナベル(変身)'],
    'hero_stitch_pre': ['ヒーロースタイルスティッチ(変身)'],
    'trey_clover': ['トレイ・クレーバー'],
}
NEW_SPECIAL = {
    'alice_cheshire': 'pair', 'outdoor_pooh_piglet': 'pair',
    'lady_charm': 'charm_body',
    'aladdin_plus': 'plus', 'sorcerer_mickey_plus': 'plus', 'dumbo_plus': 'plus',
    'pooh_plus': 'plus', 'jessie_plus': 'plus', 'tinker_plus': 'plus',
    'marie_plus': 'plus', 'raya_plus': 'plus',
    'lorcana_woody': 'transform', 'lorcana_belle': 'transform',
    'hero_stitch_pre': 'transform',
}

def policy(special, source_kind):
    """Matching handling. candidate=False entries stay as name ledger only."""
    base = dict(candidate=True, autoConfirm=True, needsConfirmation=False,
                medalFilter=None, note='')
    if special == 'set':
        return dict(candidate=False, autoConfirm=False, needsConfirmation=True,
                    medalFilter=None,
                    note='代表単体画像で有害（実クエリ集合表示と不一致＋単体クエリへ誤候補割り込み）。候補から除外し名前のみ保持。実クエリ確認まで採用しない')
    if special == 'charm':
        return dict(candidate=False, autoConfirm=False, needsConfirmation=True,
                    medalFilter=None,
                    note='物体のみ画像で本体と一致しない。候補から除外し名前のみ保持。本体は基礎ツム候補生成＋初回確認→ローカルテンプレートで扱う（差し替え不要）')
    if special == 'plus':
        return dict(candidate=True, autoConfirm=False, needsConfirmation=True,
                    medalFilter='medals>0 only; medals==0 exclude plus; unreadable: no filter + needsConfirmation',
                    note='+ツム。メダルフィルタ前提（メダル>0でのみ候補）。手上げポーズ差があり自動確定しない')
    if special == 'pair':
        return dict(candidate=True, autoConfirm=False, needsConfirmation=True,
                    medalFilter=None,
                    note='ペア。主ツムのみ（相方は下部カットで概ね除外）。候補生成まで、自動確定しない')
    if special == 'charm_body':
        return dict(candidate=True, autoConfirm=False, needsConfirmation=True,
                    medalFilter=None,
                    note='チャーム本体顔（公式切り抜き）。基礎ツムと近似しmarginが薄いため候補生成＋初回確認、自動確定しない')
    if special == 'transform':
        return dict(candidate=True, autoConfirm=False, needsConfirmation=True,
                    medalFilter=None,
                    note='変身ツムのマイツム表示（変身前/バッジ込みデザイン）。候補生成＋初回確認、自動確定しない')
    if source_kind == 'officialCutout':
        base.update(autoConfirm=False, needsConfirmation=True,
                    note='公式切り抜き・配置OK済みだが実クエリ未照合。初回確認前提')
    return base

def classify_existing(e):
    if '〈セット〉' in e['name']: return 'set'
    if '〈チャーム〉' in e['name']: return 'charm'
    if e['name'].endswith('＋'): return 'plus'
    if e['slug'].endswith('pr'): return 'pair'
    return 'normal'

master = json.load(open(f'{BASE}/master-repo/data/master-tsumtsum-app.json'))
new_feats = json.load(open(f'{BASE}/size-adjust/features_size_adjust.json'))
params = {p['key']: p for p in json.load(open(f'{BASE}/size-adjust/params.json'))}
assert master['count'] == len(master['entries']) == 739, master['count']
assert len(new_feats) == 34

entries = []
for e in master['entries']:
    special = classify_existing(e)
    entries.append({
        'id': e['id'], 'slug': e['slug'], 'no': e['no'],
        'name': e['name'], 'normalizedName': norm_name(e['name']), 'aliases': [],
        'source': e['source'], 'sourceKind': 'tsumtsumApp',
        'pageUrl': e.get('pageUrl'),
        'specialType': special, 'matching': policy(special, 'tsumtsumApp'),
        'gridSize': 32, 'rgbBase64': e['rgbBase64'], 'alphaBase64': e['alphaBase64'],
        'updatedAt': e.get('updatedAt'),
    })

for f in new_feats:
    key, raw_name = f['key'], f['name']
    name = RENAME.get(raw_name, raw_name)
    grid = f['grid32']
    assert len(grid) == 1024 and all(len(c) == 4 for c in grid), key
    rgb = bytes(max(0, min(255, round(c[i]))) for c in grid for i in range(3))
    alpha = bytes(max(0, min(255, round(c[3] * 255))) for c in grid)
    special = NEW_SPECIAL.get(key, 'normal')
    p = params.get(key, {})
    entries.append({
        'id': f'tsum-{key}', 'slug': key, 'no': None,
        'name': name, 'normalizedName': norm_name(name),
        'aliases': ALIASES.get(key, []),
        'source': 'officialCutoutSizeAdjusted', 'sourceKind': 'officialCutout',
        'pageUrl': None,
        'specialType': special, 'matching': policy(special, 'officialCutout'),
        'gridSize': 32,
        'rgbBase64': base64.b64encode(rgb).decode(),
        'alphaBase64': base64.b64encode(alpha).decode(),
        'placement': {k: p.get(k) for k in ('source', 'already_placed', 'bbox', 'scale', 'offset', 'canvas')},
        'updatedAt': '2026-12-21',
    })

# ---- validation ----
ids = [e['id'] for e in entries]; slugs = [e['slug'] for e in entries]
assert len(entries) == 773
assert len(set(ids)) == 773, [k for k, v in collections.Counter(ids).items() if v > 1]
assert len(set(slugs)) == 773, [k for k, v in collections.Counter(slugs).items() if v > 1]
for e in entries:
    assert len(base64.b64decode(e['rgbBase64'])) == 3072, e['slug']
    assert len(base64.b64decode(e['alphaBase64'])) == 1024, e['slug']
dup_names = {k: [(e['no'], e['slug']) for e in entries if e['normalizedName'] == k]
             for k, v in collections.Counter(e['normalizedName'] for e in entries).items() if v > 1}
counts = collections.Counter(e['specialType'] for e in entries)
cand = [e for e in entries if e['matching']['candidate']]
excluded = [e for e in entries if not e['matching']['candidate']]

out = {
    'version': '2026-12-21',
    'description': '統合マスター: tsumtsum.app 739 + 公式切り抜き欠け34。セット5/既存チャーム31は候補除外（名前のみ保持）。未push。',
    'count': len(entries),
    'candidateCount': len(cand),
    'excludedFromCandidates': len(excluded),
    'specialTypeCounts': dict(sorted(counts.items())),
    'gridSize': 32,
    'canvas': master['canvas'],
    'safeCut': master['safeCut'],
    'featureFormat': 'rgbBase64: 32x32 RGB uint8 (yellow 240,180,40 composite), alphaBase64: 32x32 alpha uint8. '
                     '32x32平均色グリッドはモザイク状であり配布形態は未決（要相談）。',
    'knownGaps': [
        'ナイトメアー・ビフォア・クリスマス〈セット〉: 特徴量なし（セット保留）',
        'コンスタンス〈チャーム〉: 特徴量なし（チャーム差し替え不要、基礎ツム候補生成＋初回確認）',
        'バレンタインミッキー/バレンタインドナルド: カタログ名のみ・画像なし、本統合に未収録（マイツムか未確認）',
    ],
    'entries': entries,
}
out_path = f'{BASE}/master-repo/data/master-integrated-2026-12-21.json'
with open(out_path, 'w', encoding='utf-8') as fh:
    json.dump(out, fh, ensure_ascii=False, separators=(',', ':'))

# ---- self-ID / neighbor check (fixed placement, existing matcher formula) ----
def feat_of(e):
    rgb = np.frombuffer(base64.b64decode(e['rgbBase64']), dtype=np.uint8).reshape(32, 32, 3)
    alpha = np.frombuffer(base64.b64decode(e['alphaBase64']), dtype=np.uint8).reshape(32, 32)
    g = rgb.astype(np.float64) / 255.0
    w = SW * np.clip(alpha.astype(np.float64) / 255.0, 0.02, 1.0)
    return Feature(g, pixel_weight=np.maximum(w, 1e-4))

class FeatSet:
    def __init__(self, feats):
        self.g = np.stack([f.g.reshape(-1, 3) for f in feats]).astype(np.float32)
        self.w = np.stack([f.w.ravel() for f in feats]).astype(np.float32)
        self.h = np.stack([f.h for f in feats]).astype(np.float32)
        self.gr = np.stack([f.gr.reshape(-1, 2) for f in feats]).astype(np.float32)
    def sim_matrix(self, other, chunk=4):
        n, m = len(self.g), len(other.g)
        out = np.empty((n, m), dtype=np.float64)
        for i in range(0, n, chunk):
            g1, w1 = self.g[i:i+chunk], self.w[i:i+chunk]
            gr1, h1 = self.gr[i:i+chunk], self.h[i:i+chunk]
            w = np.minimum(w1[:, None, :], other.w[None, :, :])
            wsum = w.sum(axis=2)
            d = np.sqrt(((g1[:, None] - other.g[None]) ** 2).sum(axis=3)) / np.sqrt(3)
            grid_sim = 1.0 - (w * d).sum(axis=2) / wsum
            hist_sim = np.minimum(h1[:, None], other.h[None]).sum(axis=2)
            gd = np.sqrt(((gr1[:, None] - other.gr[None]) ** 2).sum(axis=3))
            grad_sim = 1.0 - np.minimum((w * gd).sum(axis=2) / wsum * 2.0, 1.0)
            out[i:i+chunk] = 0.5 * grid_sim + 0.2 * hist_sim + 0.3 * grad_sim
        return out

FS = FeatSet([feat_of(e) for e in entries])
S = FS.sim_matrix(FS)
np.fill_diagonal(S, -1)
cand_idx = [i for i, e in enumerate(entries) if e['matching']['candidate']]
# nearest neighbour within candidate set (what the app would actually compare)
Sc = S[np.ix_(cand_idx, cand_idx)]
nn_j = Sc.argmax(axis=1); nn_sim = Sc[np.arange(len(cand_idx)), nn_j]
def pct(a, q): return round(float(np.percentile(a, q)), 4)
new_slugs = {f['key'] for f in new_feats}
new_rows = []
for pos, i in enumerate(cand_idx):
    e = entries[i]
    if e['slug'] in new_slugs:
        j = cand_idx[int(nn_j[pos])]
        new_rows.append({'name': e['name'], 'specialType': e['specialType'],
                         'nnName': entries[j]['name'], 'nnSim': round(float(nn_sim[pos]), 4),
                         'selfMargin': round(1 - float(nn_sim[pos]), 4)})
new_rows.sort(key=lambda r: -r['nnSim'])
# top nearest pairs among candidates
pairs, seen = [], set()
for pos in np.argsort(-nn_sim):
    i, j = cand_idx[pos], cand_idx[int(nn_j[pos])]
    key = tuple(sorted((i, j)))
    if key in seen: continue
    seen.add(key)
    pairs.append({'sim': round(float(nn_sim[pos]), 4),
                  'a': entries[i]['name'], 'b': entries[j]['name'],
                  'aType': entries[i]['specialType'], 'bType': entries[j]['specialType']})
    if len(pairs) >= 30: break
# excluded entries: how strongly they would intrude if not excluded
excl_rows = []
for e in excluded:
    i = entries.index(e)
    j = cand_idx[int(np.argmax(S[i, cand_idx]))]
    excl_rows.append({'name': e['name'], 'specialType': e['specialType'],
                      'nearestCandidate': entries[j]['name'],
                      'sim': round(float(S[i, j]), 4)})
excl_rows.sort(key=lambda r: -r['sim'])

verif = {
    'method': 'fixed placement, similarity=0.5*grid+0.2*hist+0.3*grad, safe-cut+alpha weights (tsum741/verify741.pyと同一式)。自己識別margin=1-nn_sim（同一特徴量同士なので上限確認であり実クエリ精度ではない）',
    'totalEntries': len(entries), 'candidateCount': len(cand),
    'excludedCount': len(excluded), 'specialTypeCounts': dict(sorted(counts.items())),
    'duplicateNormalizedNames': dup_names,
    'candidateNnSim': {
        'median': pct(nn_sim, 50), 'p90': pct(nn_sim, 90), 'p95': pct(nn_sim, 95),
        'max': round(float(nn_sim.max()), 4),
        'ge0.95': int((nn_sim >= 0.95).sum()), 'ge0.90': int((nn_sim >= 0.90).sum()),
        'ge0.85': int((nn_sim >= 0.85).sum()),
    },
    'new34Neighbors': new_rows,
    'topNearestPairs': pairs,
    'excludedIntrusionTop': excl_rows[:15],
}
with open(f'{BASE}/master-integration-verification.json', 'w', encoding='utf-8') as fh:
    json.dump(verif, fh, ensure_ascii=False, indent=1)
print(json.dumps({k: verif[k] for k in
      ('totalEntries', 'candidateCount', 'excludedCount', 'specialTypeCounts',
       'duplicateNormalizedNames', 'candidateNnSim')}, ensure_ascii=False))
print('new34 nn (sim desc):')
for r in new_rows: print(f"  {r['nnSim']:.3f} {r['name']} [{r['specialType']}] -> {r['nnName']}")
print('top pairs:')
for p in pairs[:15]: print(f"  {p['sim']:.3f} {p['a']}[{p['aType']}] - {p['b']}[{p['bType']}]")
print('excluded intrusion top:')
for r in excl_rows[:10]: print(f"  {r['sim']:.3f} {r['name']}[{r['specialType']}] -> {r['nearestCandidate']}")
print('wrote', out_path, os.path.getsize(out_path))
