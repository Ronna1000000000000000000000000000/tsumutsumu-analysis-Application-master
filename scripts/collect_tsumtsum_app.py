#!/usr/bin/env python3
"""tsumtsum.app (ツムツム攻略図鑑) マスターデータ収集パイプライン。

一覧ページ https://www.tsumtsum.app/tsum/ から全ツムの名前・slug・No.を取得し、
各サムネイル media/<slug>/thumb.webp (256x256 透過) から識別用特徴量
(数値グリッドのみ) を生成する。画像そのものは出力に含めない。

特徴量は枠基準キャンバス＋共通カット前提:
- サムネイル全体がアイテム画面マイツム枠内のキャンバスに対応する
  (FRAME_CROP_EXPERIMENT.md: キャンバス一辺=枠幅x0.745、下端基準)
- 見切れ範囲 (下部 y>0.72 / 右上 x>0.68,y<0.30 / 上部 y<0.08 / 左右端) は
  アプリ側マッチャがクエリ・マスター両側で同じくカットする。
  ここでは 32x32 RGBグリッド (黄色背景合成) と 32x32 アルファを保存する。

運用上の注意:
- 実行はローカル環境で行うこと。GitHub Actions 等のCI仮想環境では
  スクレイピングを実行しない (規約リスク)。
- リクエスト間隔は既定2秒以上、単一スレッド。サイトに負荷をかけない。
  robots.txt は全許可 (2026-12-18確認)。スクレイピング明示禁止なし。
- 取得画像は cache/ (gitignore対象) にのみ置き、配布しない。
- 接続切断・失敗が連続したら無理に続けず中断する。

使い方:
  python3 scripts/collect_tsumtsum_app.py            # 全工程 (キャッシュ再利用)
  python3 scripts/collect_tsumtsum_app.py --limit 20 # 動作確認用に先頭20体
  python3 scripts/collect_tsumtsum_app.py --features-only
"""
import argparse, base64, csv, json, os, re, sys, time
import urllib.request, urllib.error
from datetime import date

import numpy as np
from PIL import Image

BASE = 'https://www.tsumtsum.app'
LIST_URL = BASE + '/tsum/'
UA = {'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
                    '(KHTML, like Gecko) Chrome/126.0 Safari/537.36',
      'Accept-Language': 'ja'}
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, 'cache', 'tsumtsum-app')
THUMBS = os.path.join(CACHE, 'thumbs')
DATA = os.path.join(ROOT, 'data')
GRID = 32
FILL = (240, 180, 40)  # アイテム画面ボタン黄色。実験 (frame-crop) と同一
MAX_CONSECUTIVE_FAILURES = 5

_last_fetch = 0.0
DELAY = 2.0


def fetch(url):
    """礼儀正しい取得: 間隔2秒以上、失敗時は間隔を空けて最大2回まで再試行。"""
    global _last_fetch
    last_err = None
    for attempt in range(3):
        wait = DELAY - (time.time() - _last_fetch)
        if wait > 0:
            time.sleep(wait)
        _last_fetch = time.time()
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise
            last_err = e
        except Exception as e:
            last_err = e
        if attempt < 2:
            time.sleep(10 * (attempt + 1))
    raise last_err


def roster(refresh=False):
    """一覧ページから (no, name, slug) を全件取得。"""
    os.makedirs(CACHE, exist_ok=True)
    cache_path = os.path.join(CACHE, 'list.html')
    if os.path.exists(cache_path) and not refresh:
        with open(cache_path, encoding='utf-8', errors='ignore') as f:
            html = f.read()
    else:
        html = fetch(LIST_URL).decode('utf-8', 'ignore')
        with open(cache_path, 'w', encoding='utf-8') as f:
            f.write(html)
    rows = re.findall(
        r'href="/tsum/([a-z0-9]+)/".*?trow-no">No\.(?:<!-- -->)?(\d+)</span>'
        r'<strong>([^<]+)</strong>', html, re.S)
    out = [{'slug': slug, 'no': int(no), 'name': name}
           for slug, no, name in rows]
    out.sort(key=lambda r: r['no'])
    return out


def collect_thumbs(rows):
    """サムネイルをキャッシュへ取得。連続失敗で中断する。"""
    os.makedirs(THUMBS, exist_ok=True)
    failures = []
    consecutive = 0
    fetched = cached = 0
    for i, row in enumerate(rows):
        path = os.path.join(THUMBS, row['slug'] + '.webp')
        if os.path.exists(path) and os.path.getsize(path) > 0:
            cached += 1
            consecutive = 0
            continue
        url = f"{BASE}/media/{row['slug']}/thumb.webp"
        try:
            data = fetch(url)
            with open(path, 'wb') as f:
                f.write(data)
            fetched += 1
            consecutive = 0
        except Exception as e:
            failures.append({'slug': row['slug'], 'no': row['no'],
                             'name': row['name'], 'error': repr(e)})
            consecutive += 1
            print(f"FAIL {row['slug']} ({e!r}) consecutive={consecutive}",
                  flush=True)
            if consecutive >= MAX_CONSECUTIVE_FAILURES:
                print('連続失敗のため中断する', flush=True)
                break
        if (i + 1) % 50 == 0:
            print(f"progress {i+1}/{len(rows)} fetched={fetched} "
                  f"cached={cached} failures={len(failures)}", flush=True)
    print(f"thumbs done: fetched={fetched} cached={cached} "
          f"failures={len(failures)}", flush=True)
    return failures


def feature_of(path):
    """32x32 RGBグリッド (黄色合成) + 32x32 アルファを量子化して返す。"""
    im = Image.open(path).convert('RGBA')
    if im.size != (256, 256):
        im = im.resize((256, 256), Image.LANCZOS)
    bg = Image.new('RGBA', im.size, FILL + (255,))
    rgb = Image.alpha_composite(bg, im).convert('RGB')
    grid = np.asarray(rgb.resize((GRID, GRID), Image.LANCZOS),
                      dtype=np.uint8)
    alpha = np.asarray(im.getchannel('A').resize((GRID, GRID),
                                                  Image.LANCZOS),
                       dtype=np.uint8)
    return grid, alpha


def build_features(rows):
    entries, missing = [], []
    for row in rows:
        path = os.path.join(THUMBS, row['slug'] + '.webp')
        if not (os.path.exists(path) and os.path.getsize(path) > 0):
            missing.append(row)
            continue
        grid, alpha = feature_of(path)
        entries.append({
            'id': f"tsum-{row['slug']}",
            'slug': row['slug'],
            'no': row['no'],
            'name': row['name'],
            'pageUrl': f"{BASE}/tsum/{row['slug']}/",
            'source': 'tsumtsumAppThumb',
            'gridSize': GRID,
            'rgbBase64': base64.b64encode(grid.tobytes()).decode(),
            'alphaBase64': base64.b64encode(alpha.tobytes()).decode(),
            'updatedAt': date.today().isoformat(),
        })
    return entries, missing


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--delay', type=float, default=2.0)
    ap.add_argument('--refresh-list', action='store_true')
    ap.add_argument('--features-only', action='store_true')
    args = ap.parse_args()
    global DELAY
    DELAY = max(args.delay, 2.0)

    rows = roster(refresh=args.refresh_list)
    print(f'roster: {len(rows)} tsums, No.{rows[0]["no"]}..{rows[-1]["no"]}',
          flush=True)
    if args.limit:
        rows = rows[:args.limit]

    failures = []
    if not args.features_only:
        failures = collect_thumbs(rows)

    entries, missing = build_features(rows)
    os.makedirs(DATA, exist_ok=True)
    out = {
        'version': date.today().isoformat(),
        'source': 'tsumtsum.app',
        'count': len(entries),
        'gridSize': GRID,
        'canvas': 'thumb 256x256 = frame-anchored canvas '
                  '(side=frameW*0.745, bottom-anchored)',
        'safeCut': {'y0': 0.08, 'y1': 0.72, 'x0': 0.02, 'x1': 0.98,
                    'badgeX': 0.68, 'badgeY': 0.30},
        'entries': entries,
    }
    out_path = os.path.join(DATA, 'master-tsumtsum-app.json')
    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False)
    with open(os.path.join(DATA, 'index-tsumtsum-app.csv'), 'w',
              encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['no', 'slug', 'name', 'pageUrl'])
        for e in entries:
            w.writerow([e['no'], e['slug'], e['name'], e['pageUrl']])
    with open(os.path.join(DATA, 'failures-tsumtsum-app.json'), 'w',
              encoding='utf-8') as f:
        json.dump({'failures': failures,
                   'missing': missing}, f, ensure_ascii=False, indent=1)
    size = os.path.getsize(out_path)
    print(f'features: {len(entries)} entries, missing={len(missing)}, '
          f'{out_path} {size} bytes ({size/max(len(entries),1):.0f}/tsum)',
          flush=True)
    if missing:
        print('missing:', [(m['no'], m['slug'], m['name']) for m in missing],
              flush=True)


if __name__ == '__main__':
    main()
