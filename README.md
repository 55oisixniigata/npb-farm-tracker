# NPBファーム 集客トラッカー

NPBファーム公式戦の観客動員数を自動収集・可視化するダッシュボード。

## 🔄 自動更新

GitHub Actionsで **毎日JST 15:00** に自動実行：

1. NPB公式サイトの試合データを取得（Cloudflare Worker経由）。直近7日分は毎回見直し、掲載が遅れた試合も拾う
2. その年のデータのファイルに追記
3. GitHub Pagesに自動デプロイ

## 📁 ファイル構成

```
├── index.html              # 画面（全部の年で共通）
├── seasons.json            # 年ごとの設定（開幕日、終了日、保存先、祝日）
├── data.json               # 2026年の試合データ
├── data-2027.json          # 2027年の試合データ（開幕後に自動で作られる）
├── oisix_home.csv          # オイシックスのホーム試合（2026年）
├── oisix_home_2027.csv     # 同じく2027年（開幕後に自動で作られる）
├── scripts/
│   ├── scraper.py          # 試合データの取得
│   └── build_html.py       # データの内容の確認
└── .github/workflows/
    └── update.yml          # GitHub Actions定義
```

## 📅 新しい年を足すとき

`seasons.json` に1年分を書き足すだけです。

- `start`：ファーム・リーグの開幕日。日程が発表されたら必ず合わせる（それより前の試合は取り込まない）
- `end`：取り込みを終える日
- `holidays`：[内閣府の祝日一覧](https://www8.cao.go.jp/chosei/shukujitsu/gaiyou.html)の祝日と休日

最初の試合が入ると、画面に年の切り替えボタンが出ます。`?year=2026` を付けたURLは、その年を直接開きます。

## 🚀 GitHub Pagesの設定

1. リポジトリの **Settings → Pages**
2. Source: **Deploy from a branch**
3. Branch: **main** / **/ (root)**
4. Save

## ⚙️ 手動実行

```bash
pip install requests
python scripts/scraper.py
python scripts/build_html.py
```

## 📊 データについて

- データソース: [NPB公式サイト](https://npb.jp/farm/)
- 収録期間: 2026年3月14日（開幕）〜
- 前年比較: 前の年の同じ試合数の時点での平均と比較
