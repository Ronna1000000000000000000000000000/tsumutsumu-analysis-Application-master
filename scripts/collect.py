#!/usr/bin/env python3
"""ツムツム マスターデータ収集パイプライン。

裏ワザ徹底ガイド (xn--bdka7fb.jp) のツム評価一覧から全ツムの
名前・個別ページ・アイコンを取得し、各個別ページの GET 画像
(無ければ詳細カード、無ければ30pxアイコン) から識別用特徴量
(数値グリッドのみ) を生成する。画像そのものは出力に含めない。

運用上の注意:
- 実行はローカル環境で行うこと。GitHub Actions 等のCI仮想環境で
  スクレイピングを実行しない (規約リスク)。
- リクエスト間隔は既定0.8秒、単一スレッド。サイトに負荷をかけない。
- 取得画像は cache/ (gitignore対象) にのみ置き、配布しない。

使い方:
  python3 scripts/collect.py            # 全工程 (キャッシュ再利用)
  python3 scripts/collect.py --limit 20 # 動作確認用に先頭20体
  python3 scripts/collect.py --verify-only
"""
import argparse, base64, csv, hashlib, html as htmlmod, io, json, os, re, sys, time
import urllib.request, urllib.error
from datetime import date

import numpy as np
from PIL import Image, ImageDraw

BASE = 'https://xn--bdka7fb.jp'
LIST_URL = BASE + '/17472.html'          # ツム評価一覧
UA = {'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
                    '(KHTML, like Gecko) Chrome/126.0 Safari/537.36',
      'Accept-Language': 'ja'}
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, 'cache')
DATA = os.path.join(ROOT, 'data')

STORAGE = (0.5, 0.38, 0.70)              # GET保存領域 cx, cy, side(幅比)
DETAIL_CROP = (0.185, 0.40, 0.29)        # 詳細カード顔切り出し(実測)
WIDE_VARIANTS = [[0.5 + dx, cy, side]
                 for side in (0.40, 0.45, 0.50, 0.55, 0.60)
                 for cy in (0.34, 0.38, 0.42)
                 for dx in (-0.02, 0.0, 0.02)]

_last_fetch = 0.0
DELAY = 0.8

def fetch(url, binary=False):
    """礼儀正しい取得: 間隔を空け、失敗時は最大2回まで再試行。"""
    global _last_fetch
    if url.startswith('//'):
        url = 'https:' + url
    for attempt in range(3):
        wait = DELAY - (time.time() - _last_fetch)
        if wait > 0:
            time.sleep(wait)
        _last_fetch = time.time()
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=30) as r:
                data = r.read()
            return data if binary else data.decode('utf-8', 'ignore')
        except Exception as e:
            if attempt == 2:
                raise
            time.sleep(10 * (attempt + 1))

def cached_fetch(url, cache_path, binary=False):
    if os.path.exists(cache_path):
        mode = 'rb' if binary else 'r'
        with open(cache_path, mode, encoding=None if binary else 'utf-8',
                  errors=None if binary else 'ignore') as f:
            return f.read()
    data = fetch(url, binary=binary)
    os.makedirs(os.path.dirname(cache_path), exist_ok=True)
    mode = 'wb' if binary else 'w'
    with open(cache_path, mode, encoding=None if binary else 'utf-8') as f:
        f.write(data)
    return data

def roster():
    """ツム評価一覧から (page_id, name, icon_url) を全件取得。"""
    page = cached_fetch(LIST_URL, os.path.join(CACHE, 'list.html'))
    body = page[page.find('entry-content'):]
    items = {}
    pat = (r'<a[^>]+href="((?:https?:)?//xn--bdka7fb\.jp/(\d+)\.html)"[^>]*>'
           r'\s*<img[^>]+src="([^"]+)"[^>]*>\s*([^<]+)</a>')
    for m in re.finditer(pat, body):
        name = htmlmod.unescape(m.group(4)).strip()
        icon = m.group(3)
        if icon.startswith('//'):
            icon = 'https:' + icon
        if name and m.group(2) not in items:
            items[m.group(2)] = {'pageId': m.group(2), 'name': name,
                                 'pageUrl': f'{BASE}/{m.group(2)}.html',
                                 'iconUrl': icon}
    return list(items.values())

def icon_stem(icon_url):
    fn = icon_url.rsplit('/', 1)[-1]
    stem = re.sub(r'\.(jpg|jpeg|png|gif)$', '', fn, flags=re.I)
    stem = re.sub(r'-icon\d*$', '', stem)
    stem = re.sub(r'icon\d*$', '', stem)
    return stem

def page_images(page_html):
    body = page_html[page_html.find('entry-content'):]
    # サイドバー以降を切る (記事本文の画像だけを対象にする)
    for marker in ('id="sidebar"', 'class="sidebar"', '<aside'):
        i = body.find(marker)
        if i > 0:
            body = body[:i]
            break
    urls = []
    for u in re.findall(r'<img[^>]+src="([^"]+)"', body):
        if 'wp-content/uploads' not in u:
            continue
        if u.startswith('//'):
            u = 'https:' + u
        if u not in urls:
            urls.append(u)
    return urls

def classify(img):
    w, h = img.size
    if w < 250:
        return None
    aspect = h / w
    if 0.85 <= aspect <= 1.40:
        return 'getImage'
    if 0.40 <= aspect <= 0.65:
        return 'detailCard'
    return None

def pick_image(tsum):
    """GET > 詳細カード > アイコン の優先で画像を選ぶ。"""
    page = cached_fetch(tsum['pageUrl'],
                         os.path.join(CACHE, 'pages', tsum['pageId'] + '.html'))
    stem = icon_stem(tsum['iconUrl'])
    all_imgs = page_images(page)
    cands = [u for u in all_imgs
             if stem and os.path.basename(u).lower().startswith(stem.lower())
             and not u.lower().endswith('.gif')]
    if not cands:
        # ファイル名規則が合わない古いページ: 本文先頭の画像群から探す
        cands = [u for u in all_imgs
                 if not u.lower().endswith('.gif')
                 and '-icon' not in os.path.basename(u).lower()
                 and 'banner' not in u.lower()
                 and 'ranking' not in u.lower()][:6]
    found = {}
    for url in cands[:10]:
        fn = hashlib.md5(url.encode()).hexdigest()[:12] + '_' + os.path.basename(url)
        try:
            raw = cached_fetch(url, os.path.join(CACHE, 'images', fn), binary=True)
            img = Image.open(io.BytesIO(raw)).convert('RGB')
        except Exception:
            continue
        kind = classify(img)
        if kind and kind not in found:
            found[kind] = (url, img)
        if 'getImage' in found:
            break
    for kind in ('getImage', 'detailCard'):
        if kind in found:
            return kind, found[kind][0], found[kind][1]
    # アイコン代替
    fn = 'icon_' + os.path.basename(tsum['iconUrl'])
    raw = cached_fetch(tsum['iconUrl'], os.path.join(CACHE, 'images', fn),
                       binary=True)
    return 'icon', tsum['iconUrl'], Image.open(io.BytesIO(raw)).convert('RGB')

def crop_rel(img, cx, cy, side_rel_w):
    w, h = img.size
    s = side_rel_w * w
    box = (cx * w - s / 2, cy * h - s / 2, cx * w + s / 2, cy * h + s / 2)
    return img.crop(tuple(int(round(v)) for v in box))

def feature_entry(tsum, kind, image_url, img):
    if kind == 'getImage':
        region, grid, variants = STORAGE, 96, WIDE_VARIANTS
    elif kind == 'detailCard':
        region, grid, variants = DETAIL_CROP, 32, [list(DETAIL_CROP)]
    else:
        region, grid, variants = (0.5, 0.5, 1.0), 32, [[0.5, 0.5, 1.0]]
    crop = crop_rel(img, *region).resize((grid, grid), Image.LANCZOS)
    rgb = np.asarray(crop, dtype=np.uint8)
    return {
        'id': 'tsum-' + tsum['pageId'],
        'name': tsum['name'],
        'pageUrl': tsum['pageUrl'],
        'source': kind,
        'sourceImageUrl': image_url,
        'storageGridSize': grid,
        'storageRgbBase64': base64.b64encode(rgb.tobytes()).decode(),
        'storageRegion': list(region),
        'aspectHeightWidth': img.size[1] / img.size[0],
        'variants': variants,
        'updatedAt': date.today().isoformat(),
    }, crop

# ---- 検証用: 識別器相当の類似度 (id-experiments/common.py と同方式) ----
def fg_weights(g):
    corners = np.stack([g[:3, :3], g[:3, -3:], g[-3:, :3], g[-3:, -3:]])
    bg = corners.reshape(-1, 3).mean(axis=0)
    dist = np.sqrt(((g - bg) ** 2).sum(axis=2)) / np.sqrt(3)
    n = g.shape[0]
    yy, xx = np.mgrid[0:n, 0:n]
    center = np.exp(-(((xx - n / 2) / (n * 0.55)) ** 2 +
                      ((yy - n / 2) / (n * 0.55)) ** 2))
    w = np.clip(dist * 2.2, 0.08, 1.0) * (0.35 + 0.65 * center)
    w[int(n * 0.82):, :] *= 0.35
    return w

class Feature:
    def __init__(self, grid_img):
        self.g = grid_img
        self.w = fg_weights(grid_img)
        bins = 4
        idx = np.minimum((grid_img * bins).astype(int), bins - 1)
        code = idx[:, :, 0] * bins * bins + idx[:, :, 1] * bins + idx[:, :, 2]
        h = np.bincount(code.ravel(), weights=self.w.ravel(),
                        minlength=bins ** 3)
        self.h = h / max(h.sum(), 1e-9)
        lum = grid_img @ np.array([0.299, 0.587, 0.114])
        gx = np.zeros_like(lum); gy = np.zeros_like(lum)
        gx[:, 1:-1] = lum[:, 2:] - lum[:, :-2]
        gy[1:-1, :] = lum[2:, :] - lum[:-2, :]
        self.gr = np.stack([gx, gy], axis=2)

def similarity(a, b):
    w = np.minimum(a.w, b.w)
    d = np.sqrt(((a.g - b.g) ** 2).sum(axis=2)) / np.sqrt(3)
    grid_sim = 1.0 - float((w * d).sum() / w.sum())
    hist_sim = float(np.minimum(a.h, b.h).sum())
    gd = np.sqrt(((a.gr - b.gr) ** 2).sum(axis=2))
    grad_sim = 1.0 - float(np.clip((w * gd).sum() / w.sum(), 0, 1))
    return 0.5 * grid_sim + 0.2 * hist_sim + 0.3 * grad_sim

def grid32(img):
    return np.asarray(img.resize((32, 32), Image.LANCZOS),
                      dtype=np.float64) / 255.0

def master_variants(entry):
    """保存グリッドからバリアント特徴量を導出 (アプリ側と同等)。"""
    grid = entry['storageGridSize']
    raw = base64.b64decode(entry['storageRgbBase64'])
    arr = np.frombuffer(raw, dtype=np.uint8).reshape(grid, grid, 3)
    img = Image.fromarray(arr)
    region = entry['storageRegion']
    feats = []
    for (cx, cy, side) in entry['variants']:
        # 保存領域内の相対位置へ変換
        rel_cx = 0.5 + (cx - region[0]) / region[2]
        rel_cy = 0.5 + (cy - region[1]) * entry['aspectHeightWidth'] / region[2]
        rel_side = side / region[2]
        feats.append(Feature(grid32(crop_rel(img, rel_cx, rel_cy, rel_side))))
    return feats

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--limit', type=int, default=None)
    ap.add_argument('--delay', type=float, default=0.8)
    ap.add_argument('--verify-only', action='store_true')
    args = ap.parse_args()
    global DELAY
    DELAY = args.delay
    os.makedirs(DATA, exist_ok=True)

    if args.verify_only:
        with open(os.path.join(DATA, 'master.json')) as f:
            manifest = json.load(f)
        masters = []
        for p in manifest['parts']:
            with open(os.path.join(ROOT, p)) as f:
                masters += json.load(f)['masters']
        verify(masters)
        return

    tsums = roster()
    print(f'roster: {len(tsums)} tsums')
    if args.limit:
        tsums = tsums[:args.limit]

    masters, failures, sheet_items = [], [], []
    for i, tsum in enumerate(tsums):
        try:
            kind, image_url, img = pick_image(tsum)
            entry, crop = feature_entry(tsum, kind, image_url, img)
            masters.append(entry)
            if 'エルサ' in tsum['name'] or i % 97 == 0:
                sheet_items.append((tsum['name'] + ' ' + kind, crop))
        except Exception as e:
            failures.append({'name': tsum['name'], 'pageUrl': tsum['pageUrl'],
                             'error': str(e)})
            print('FAIL', tsum['name'], e)
        if (i + 1) % 50 == 0:
            print(f'{i + 1}/{len(tsums)} done, failures={len(failures)}',
                  flush=True)

    # 50体ごとに分割 (1ファイル約1.8MB。push/フェッチの容量対策)
    parts_dir = os.path.join(DATA, 'parts')
    os.makedirs(parts_dir, exist_ok=True)
    parts = []
    for i in range(0, len(masters), 50):
        name = f'data/parts/master-{i // 50:03d}.json'
        with open(os.path.join(ROOT, name), 'w') as f:
            json.dump({'masters': masters[i:i + 50]}, f, ensure_ascii=False)
        parts.append(name)
    out = {'version': date.today().isoformat(), 'count': len(masters),
           'parts': parts}
    with open(os.path.join(DATA, 'master.json'), 'w') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    with open(os.path.join(DATA, 'index.csv'), 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['id', 'name', 'pageUrl', 'source', 'sourceImageUrl',
                    'updatedAt'])
        for m in masters:
            w.writerow([m['id'], m['name'], m['pageUrl'], m['source'],
                        m['sourceImageUrl'], m['updatedAt']])
    from collections import Counter
    print('sources:', Counter(m['source'] for m in masters))
    print('failures:', len(failures))
    with open(os.path.join(DATA, 'failures.json'), 'w') as f:
        json.dump(failures, f, ensure_ascii=False, indent=1)
    size = sum(os.path.getsize(os.path.join(ROOT, p)) for p in parts)
    print(f'parts total: {size} bytes ({size // max(len(masters),1)} /tsum)')

    cols, tw, th = 6, 180, 205
    rows = (len(sheet_items) + cols - 1) // cols
    sheet = Image.new('RGB', (cols * tw, rows * th), 'white')
    d = ImageDraw.Draw(sheet)
    for i, (label, crop) in enumerate(sheet_items):
        x, y = (i % cols) * tw, (i // cols) * th
        thumb = crop.copy(); thumb.thumbnail((tw - 8, th - 28))
        sheet.paste(thumb, (x + 4, y + 22))
        d.text((x + 4, y + 4), label.encode('ascii', 'replace').decode(),
               fill='black')
    sheet.save(os.path.join(CACHE, 'storage_sheet.png'))
    print('sheet:', os.path.join(CACHE, 'storage_sheet.png'))

    verify(masters)

def verify(masters):
    """自己識別 (30pxアイコン→マスター) と類似スキャン。"""
    print('building variant features...')
    cand_feats = [master_variants(m) for m in masters]
    # 代表特徴量 (中央バリアント) で類似スキャン
    reps = [feats[len(feats) // 2] for feats in cand_feats]
    pairs = []
    for i in range(len(masters)):
        best_j, best_s = None, -1
        for j in range(len(masters)):
            if i == j:
                continue
            s = similarity(reps[i], reps[j])
            if s > best_s:
                best_s, best_j = s, j
        pairs.append((best_s, masters[i]['name'], masters[best_j]['name']))
    pairs.sort(reverse=True)
    print('nearest-neighbor top 20:')
    for s, a, b in pairs[:20]:
        print(f'  {s:.3f} {a} - {b}')

    # 自己識別: アイコン画像をクエリに全候補と照合 (サンプル上限200体)
    sample = masters[::max(1, len(masters) // 60)][:60]
    correct = 0
    for m in sample:
        fn = 'icon_' + os.path.basename(
            [t for t in roster() if t['pageId'] == m['id'][5:]][0]['iconUrl'])
        path = os.path.join(CACHE, 'images', fn)
        if not os.path.exists(path):
            # アイコン未取得なら取得する
            tsum = [t for t in roster() if t['pageId'] == m['id'][5:]][0]
            try:
                raw = cached_fetch(tsum['iconUrl'], path, binary=True)
            except Exception:
                continue
        img = Image.open(path).convert('RGB')
        q = Feature(grid32(img))
        scores = [max(similarity(q, f) for f in feats[::5])
                  for feats in cand_feats]
        if masters[int(np.argmax(scores))]['id'] == m['id']:
            correct += 1
    print(f'self-ID: {correct}/{len(sample)} = {correct/len(sample):.3f}')
    report = {'count': len(masters),
              'nearestTop20': [{'score': round(s, 3), 'a': a, 'b': b}
                               for s, a, b in pairs[:20]],
              'selfIdSample': len(sample), 'selfIdCorrect': correct}
    with open(os.path.join(DATA, 'verify_report.json'), 'w') as f:
        json.dump(report, f, ensure_ascii=False, indent=1)

if __name__ == '__main__':
    main()
