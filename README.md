# tsumutsumu-analysis-Application-master

ツムツムプレイ動画自動分析アプリ用のマスターデータ（全ツムの識別用特徴量とメタデータ）と、その収集パイプライン。

## 内容

- `scripts/collect.py` — 収集・特徴量生成・検証パイプライン（Python 3）
- `data/master.json` — 全ツムの特徴量＋メタデータ（アプリがフェッチする本体）
- `data/index.csv` — 一覧（id・名前・個別ページURL・取得元種別・更新日）
- `data/verify_report.json` — 類似スキャン上位・自己識別テスト結果
- `data/failures.json` — 取得失敗一覧

画像そのものはこのリポジトリに含めない。特徴量は数値グリッド（GET画像由来は96×96量子化グリッド＋45バリアント定義、詳細カード/アイコン代替は32×32）のみ。取得画像はローカルの `cache/`（gitignore対象）にのみ置く。

## 運用（重要）

- **スクレイピング実行はローカル環境で行う。GitHub Actions 等のCI仮想環境では実行しない**（規約リスク）。このリポジトリはコードと生成データの配布場所。
- 取得元: ツムツム攻略・裏ワザ徹底ガイド（xn--bdka7fb.jp）のツム評価一覧と各個別ページ。副ソースとして Game8 月次新ツム記事で新規追加を照合する。
- リクエスト間隔は既定0.8秒・単一スレッド。対象サイトに負荷をかけないこと。robots.txt（/wp-admin/ 以外許可）を確認済み。

## 更新手順（月次）

```bash
pip install -r requirements.txt
rm cache/list.html        # 一覧を最新化する場合
python3 scripts/collect.py
git add data scripts README.md
git commit -m "master data update YYYY-MM"
git push
```

キャッシュ済みページ・画像は再取得しないため、2回目以降は新規ツム分だけ取得する。新ツムの個別ページが一覧に載るまで数日かかる場合がある。

## アプリ側の取得想定

- `https://raw.githubusercontent.com/Ronna1000000000000000000000000000/tsumutsumu-analysis-Application-master/main/data/master.json`
- アプリは同梱スナップショットを持ち、起動時等に `version`（更新日）を確認して差分があればフェッチ・キャッシュする想定（アプリ側接続は別工程）。
- 各エントリ形式はアプリ側 `tsum_master_feature.dart` に対応: `id`（`tsum-<個別ページID>`）, `name`, `pageUrl`, `source`（`getImage`/`detailCard`/`icon`）, `storageGridSize`, `storageRgbBase64`, `storageRegion`, `aspectHeightWidth`, `variants`, `updatedAt`。
