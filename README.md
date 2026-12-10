# 関西美女に運転を教える — Teach a Kansai Beauty to Drive

大阪駅・梅田エリアを実データで再現したオープンワールドで、助手席から **声で** 新米ドライバー「あかり」(22歳・大阪・天王寺出身) に運転を教えるブラウザゲーム。

**Play:** https://github30.github.io/fable52-drive/

| | |
|---|---|
| 会話 | Gemini Live API (`gemini-4-live`) と WebSocket で双方向音声(設定で自分のキーを入れると直接接続、未設定なら Cloudflare Worker 経由)。あかりは関数呼び出しで実際に車を操作する |
| 描画 | 素の **WebGPU + WGSL**(Three.js 等のライブラリなし)。PBR、2段カスケードシャドウ、解析的な空と雲、HDR + ブルーム、スキニング + 腕IK |
| シミュレーション | **Rust → WebAssembly**(依存クレートなし, 約100 KB)。道路グラフ、初心者ドライバーAI、信号、交通流、衝突、採点 |
| マップ | 国土交通省 **PLATEAU**(大阪市 LOD2/LOD1 実測建物)+ **OpenStreetMap**(道路網・信号・横断歩道)+ **国土地理院** 標高タイル(検証用) |
| 3D モデル | Blender (bpy) によるプロシージャル生成。テクスチャ・キーアートは Nano Banana 3 (`gemini-nano-banana-3`) |
| Web | フレームワークなしの HTML/CSS/ES Modules。PWA、Google One Tap、5言語、ライト/ダーク、OGP/JSON-LD/llms.txt |

## 遊び方

1. Start を押す(全画面・横向きに切り替わります)。マイクを許可すると、あかりに話しかけられます。
2. 「発進して」「次の交差点を右」「赤やで、止まって!」「もうちょいゆっくり」のように指示します。
3. マイクなしでも、右下のコマンドパッド / キーボード(↑発進 ↓停止 ←→右左折 W直進 Q/E減速・加速 P路肩 R後退 H警笛 Z ハザード)とテキスト入力で遊べます。
4. いざという時は A / D でハンドルに手を出し、Space でサイドブレーキ(減点)。

あかりは初心者なので、指示がないと発進せず、T字路では止まって聞いてきます。広い道ではつい速度が上がり、緊張すると赤信号を見落とします。
雑談にも乗ってきます(地元は天王寺、好物は楊国福麻辣湯、阪南大学でバドミントンをしている — すべて架空のキャラクター設定です)。

設定(ポーズ画面)では、マイクの言語(既定は表示言語に合わせる。音声認識の言語を固定したいとき用)とドライバーの名前(既定は「あかり」)を変えられます。どちらも変更すると音声セッションをつなぎ直します。

## リポジトリ構成

```
web/            GitHub Pages にそのまま配信される静的サイト
  engine/       WebGPU レンダラー (engine.js, renderer.js, shaders.js, math.js) + sim.wasm
  js/, css/     UI シェル, i18n, Gemini Live クライアント, Google サインイン
  assets/       マップ・モデル (独自バイナリ UMSH), テクスチャ (WebP)
engine-rs/      Rust シミュレーションコア (cargo test で単体 + 実マップ耐久テスト)
tools/map/      OSM / PLATEAU / 地理院 → マップアセット生成パイプライン
tools/blender/  車・キャラクターの Blender スクリプトと UMSH エクスポーター
tools/art/      Nano Banana 3 によるテクスチャ / アイコン / OGP 生成
tools/web/      開発サーバー, Lighthouse, スモークテスト
docs/CONTRACT.md 座標系・ファイル形式・エンジン API の仕様
```

## 開発

```bash
# シミュレーション (Rust → WASM)
cargo test --release --manifest-path engine-rs/Cargo.toml
cargo build --release --target wasm32-unknown-unknown --manifest-path engine-rs/Cargo.toml
cp engine-rs/target/wasm32-unknown-unknown/release/umeda_sim.wasm web/engine/sim.wasm

# ローカル配信 (GitHub Pages と同じサブパス)
node tools/web/serve.mjs 8765 --gzip --prefix=/fable52-drive/
```

`main` への push で `.github/workflows/pages.yml` がテスト → WASM ビルド → Pages デプロイを行います。

**公開時の注意 (robots.txt / llms.txt):** プロジェクトページ (`/fable52-drive/`) 配下の `web/robots.txt` と `web/llms.txt` は、クローラーが読むホスト直下 (`https://github30.github.io/robots.txt`, `/llms.txt`) にはなりません。AI クローラーの許可と `Sitemap:` 行を有効にするには、ユーザーサイト用リポジトリ `github30.github.io` のルートに同じ内容(または `Sitemap: https://github30.github.io/fable52-drive/sitemap.xml` と llms.txt へのリンク)を置くか、カスタムドメインを使ってください。サイトマップは Search Console に直接送信もできます(各ページの `<link rel="sitemap">` でも参照しています)。

## 音声中継 (Cloudflare Worker)

リポジトリとサイトには API キーを一切含めません。プレイヤーが設定画面でキーを入れていない場合、Gemini Live には
`workers/live-proxy/worker.js` (`wss://kd-live-proxy.6j.workers.dev/live`) 経由で接続します。共有キーは Worker の
シークレット `GEMINI_API_KEY` にだけ保存され、ゲームの配信元 (github30.github.io / localhost) 以外からの接続は拒否します。

```bash
npx wrangler deploy workers/live-proxy/worker.js --name kd-live-proxy --compatibility-date 2025-01-01
npx wrangler secret put GEMINI_API_KEY --name kd-live-proxy
```

同じ Worker の `/scores` がミッションのランキング API です(Cloudflare D1 `kd-scores`、スキーマは `workers/live-proxy/schema.sql`、Worker に `DB` としてバインド)。ゲームの配信元以外からは拒否し、IP ごとに 10 分 20 件までに制限しています。

## データと精度について

- 建物: PLATEAU 大阪市 2025 年度の実測フットプリントと高さ(LOD2 屋根形状 約1,200棟、LOD1 約3,100棟、概ね ±1–2 m)。PLATEAU に無い新築は OSM から補完。
- 道路: OSM の中心線(1–3 m 程度)。車線幅・路面標示・停止線・横断歩道はタグからの手続き生成で、実測ではありません。
- HEP FIVE 観覧車、大阪駅大屋根、大阪マルビルは手作業のモデルで置き換えています(マルビルは現在解体中ですが、旧来の円筒形で再現)。
- Google マップ / ストリートビューのデータは利用規約上、取得・使用していません。

## クレジット / ライセンス

- 地図データ © OpenStreetMap contributors (ODbL)
- 3D都市モデル: 国土交通省 Project PLATEAU(大阪市)
- 標高タイル: 国土地理院
- 音声対話: Google Gemini Live API / 画像生成: Nano Banana 3
- 本作はオリジナル作品です。登場人物は架空であり、実在の人物・団体・車種とは関係ありません。
