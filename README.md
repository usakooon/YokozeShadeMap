# YOKOZE Shade Map
横瀬町の道路沿いの樹冠被覆と、樹木の潜在的な日陰環境を可視化するオープンデータ地図。

## 成果物
- Web地図：[GitHub Pages](https://usakooon.github.io/YokozeShadeMap/)（Pages の設定・データ処理完了後に公開）
- 道路区間別の樹冠被覆率と潜在的な日陰率を表示。河川、行政区域、樹冠高も重畳できる。
- 実データが生成されていなければ、数値を表示しない。

## 2026年12月21日の集計結果

[集計ファイル](docs/data/summary.json) ｜ [区間別GeoJSON](docs/data/roads.geojson) ｜ [データ取得記録](data/raw/sources.json)

対象は3,405区間、延長245.19 km。道路中心線から左右各5 m（車道を含む）の重複を除いた面積は約2.34 km²。

|集計範囲|樹冠被覆率|9時の推定木陰率|12時|15時|
|---|---:|---:|---:|---:|
|道路周辺|50.08%|51.91%|50.12%|52.39%|
|山林を含む町全域|83.68%|84.28%|83.69%|84.48%|

道路周辺の樹冠被覆率は町域より33.60ポイント低い。道路には山道・農林道なども含む。歩道だけの木陰率や他自治体との優劣はこの集計から判断できない。

## 目的
自然豊かな横瀬町で、生活道路周辺の緑がどの程度存在するかを定量的に検討する。横瀬川等の河川中心線と道路網を重ね、町内の空間分布を把握する。樹冠の有無は実際の日陰とは異なるため、樹冠被覆と影の推定を別指標として扱う。町外との比較は行っていない。

## 使用データ

| データ・提供元 | 時点・範囲 | 形式・内容 | 用途 |
|---|---|---|---|
| [樹冠高 CHMv2](https://registry.opendata.aws/dataforgood-fb-forestsv2/)（Meta・WRI） | 2026年12月21日取得。タイル `1330021031.tif` のうち町域と周囲300 mを含む範囲。衛星撮影日は未確認 | [GeoTIFF（COG）](data/raw/chm/)。約1 m級。各画素に地表からの推定高さ（m）を記録 | 樹冠被覆率と木陰の推定 |
| [横瀬町の行政界](https://geoshape.ex.nii.ac.jp/city/resource/11361A1984.html)（Geoshape、原典は国土数値情報） | 2023年1月1日、自治体ID `11361A1984` | [GeoJSON](data/raw/boundary.geojson) の面 | 町内の切り出し、太陽位置の代表点の算出 |
| 道路（OpenStreetMap） | 2026年12月21日時点、町内の `highway` のうち対象の道路・小径など | [Overpass JSON](data/raw/osm_overpass.json) → [区間別GeoJSON](docs/data/roads.geojson) | 道路中心線から集計範囲を作成 |
| 河川・水路（OpenStreetMap） | 同日、`waterway=river` と `waterway=stream` | [同じ取得クエリ](data/raw/overpass_query.txt) → [河川GeoJSON](docs/data/rivers.geojson) | 位置関係を地図に表示。木陰計算には使わない |
| [淡色地図](https://maps.gsi.go.jp/development/ichiran.html)（国土地理院） | 地図表示時に取得 | PNGタイル（pale） | 背景表示のみ |

[取得記録](data/raw/sources.json)の元格子の間隔は EPSG:3857 上で約1.194 m。地図投影による縮尺の違いがあるため、地上での一辺は横瀬町付近で約1 m。取得日・行政界の基準日・影を推定する日はそれぞれ異なる。

## 分析条件

| 項目 | 設定 | 意味 |
|---|---|---|
| 水平方向の格子 | 2 m × 2 m（EPSG:6677） | 新しいマスの中心に最も近い元のマスの高さをそのまま採用（最近傍法）。高さは倍にならない |
| 樹冠の高さの基準 | 2 m以上 | 元の高さデータは2 m未満も保持。集計時に2 m以上を樹冠とし、影を落とす。2 m未満の場所にも周囲の影は届く |
| 道路の分割 | 1区間は最大100 m、2 m未満は除外 | 同じ道路でも木陰が少ない場所を区別できるようにする |
| 集計幅 | 道路中心線から左右各5 m | 全幅10 mの固定幅。実際の道路幅や歩道幅とは異なる |
| 太陽位置 | 2026年6月21日 9時・12時・15時（日本時間） | pvlibで町域の重心における太陽高度と方位角を計算。地面は平坦と仮定 |
| 推定木陰率 | バッファ内で影がかかる有効格子数 ÷ バッファ内の全有効格子数 × 100 | バッファ外の木が落とす影も含む。重なる影は1回だけ数える |

## 方法
1. Geoshapeの横瀬町行政区域（2023年）を取得。影の境界効果を軽減するため町域300m外まで樹冠高を読み込む。該当するズーム10のQuadkeyを自動計算する。
2. Meta / WRI CHMv2の公開Cloud-Optimized GeoTIFFを範囲読み込みし、元の格子値の2,048ピクセル以下の矩形部分を `data/raw/chm/` にCOGとして保存する。巨大な世界タイル全体ではなく、分析に必要な元データの切り出しである。元のタイルURL・格子サイズ・バンド値の解釈・窓位置を `data/raw/sources.json` に記録する。
3. JGD2011 / 平面直角座標系IX（EPSG:6677）の2m格子へ最近傍法で変換する。樹冠高が2m以上の格子を「検出樹冠」とする。1m級の原データを2mに変換しているため小さな樹木の見落としがあり得る。CHMv2は0が樹冠なしまたは欠測を示し得るため、本実装は0を「検出樹冠なし」とみなす保守的な推定とする。撮影日・雲欠測マスクによる独立した確認は未実施。地面標高・建物は含まない。
4. Overpass APIで取得したOSM道路を横瀬町の行政界で切り抜く。対象は一般道路および歩行可能な道路・小径（明示的な歩行禁止・私有・トンネル等を除く）。歩道の有無、安全性、通行可否を保証しない。OSM wayを概ね最大100mの区間へ分割し、道路中心線両側5mの矩形端バッファを町境界で切り取る。区間2m未満は除外する。
5. **樹冠被覆率 = バッファ内の高さ2m以上の有効格子数 / バッファ内の有効格子数 × 100。** 明示的欠測が20%超の区間は未集計。町全体の集計は道路バッファの重複を二重計上しない。
6. 2026-06-21 09:00・12:00・15:00（JST）についてpvlibで太陽方位・高度を計算し、樹冠高に対応する不透明な鉛直柱を平坦面へ投影する。樹冠直下と延伸方向の潜在的な影を重ね、道路バッファ内の影格子率を求める。地形、建物、樹冠透過率、雲、季節変化、樹木の枝下高を考慮しない**簡易シナリオ**であり、実測値でも総日陰率でもない。全域の太陽位置を町の中心点で代表する。格子離散化による誤差あり。
7. OSM河川・樹冠高を参考レイヤーとして表示する。町域統計には森林が含まれるため生活道路と同一母集団の比較ではない。

## ディレクトリ
- `data/raw/`: 元行政界、Overpassレスポンス・クエリ、CHM元格子部分（COG）、取得元・取得日・格子情報
- `data/processed/`: 2mの町域CHM、3時刻の潜在的な樹木の日陰COG（0=影なし、1=影あり、255=欠測）
- `docs/data/`: Web向け道路・河川・行政界GeoJSON、樹冠の画像プレビュー、集計JSON
- `docs/index.html`: MapLibre GL JS Web地図
- `analyze.py`: 再現可能な収集・分析プログラム

## 再実行
Python 3.11で `pip install -r requirements.txt`、`python analyze.py`。
GitHub Actions の **Build Yokoze data and map** を実行するとデータをコミットし、GitHub Pages（Source: GitHub Actions）へデプロイする。設定が未完了の場合、Settings → Pages → Source を GitHub Actions にして再実行する。実行が失敗した場合はログを確認する。データ提供元の障害・接続制限・GitHubの制約により取得できないことがあり、失敗時に架空結果は生成しない。

## 出典・ライセンス
- Meta and World Resources Institute (WRI), 2026. Version 2 High Resolution Canopy Height Maps (CHMv2). Source imagery for CHM © 2016 Vantor. [AWS Open Data](https://registry.opendata.aws/dataforgood-fb-forestsv2/) / [論文 Brandt et al.](https://arxiv.org/abs/2603.06382)。CC BY 4.0。元データの切出し・2m変換・分析を実施。
- Geoshapeリポジトリ「歴史的行政区域データセットβ版」2023年1月1日 横瀬町（11361A1984）。[取得元](https://geoshape.ex.nii.ac.jp/city/resource/11361A1984.html)。原典：国土交通省 国土数値情報 行政区域データ。出典表示を保持。
- © OpenStreetMap contributors. [OpenStreetMap copyright](https://www.openstreetmap.org/copyright)。ODbL 1.0。道路・河川及び道路属性の派生データにはODbLを適用し、元データと分析コードを公開。独立したCHM・日陰ラスタはCC BY 4.0。
- 国土地理院 [淡色地図（地理院タイル）](https://maps.gsi.go.jp/development/ichiran.html)。
- 本プロジェクト独自の説明・可視化成果は [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。コードはMIT（`LICENSE`）。第三者データにはそれぞれの原ライセンスが適用される。

研究室課題：[12月 YOKOZE Atlas ハッカソン](https://github.com/furuhashilab/README/issues/42#issuecomment-7722502980)／[データ整備ルール](https://github.com/furuhashilab/YOKOZEatlas2026/issues/16)。

