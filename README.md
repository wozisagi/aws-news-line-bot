# AWS News Line Bot

AWSの最新情報（What's New, News Blog）を自動的に収集・要約し、LINEに通知するサーバーレスアプリケーションです。
毎日のAWS情報のキャッチアップを効率化するために開発されました。

![Architecture Diagram](docs/images/architecture_diagram.png)
*(Note: You may need to place an architecture diagram image at this path)*

## 特徴

*   **自動収集**: AWS公式のRSSフィードから最新記事を自動取得。
*   **AI要約**: Amazon Bedrock (Deepseek v3) を使用して、記事の内容を日本語で分かりやすく要約。
*   **LINE通知**: 要約されたニュースをLINEでプッシュ通知。
*   **サーバーレス**: AWS Lambda, Step Functions, EventBridge Schedulerを使用した完全サーバーレス構成。
*   **差分更新**: 前回チェック時以降の記事のみを通知するため、重複がありません。

## アーキテクチャ

*   **Trigger**: Amazon EventBridge Scheduler (毎日 07:30, 12:15, 18:00 JST)
*   **Orchestration**: AWS Step Functions
*   **Compute**: AWS Lambda (Python 3.12)
*   **AI Model**: Amazon Bedrock (Deepseek v3) / Fallback: GPT Series
*   **State Management**: AWS Systems Manager Parameter Store
*   **Notification**: LINE Messaging API

## 前提条件

*   AWSアカウント
*   LINE Messaging API アカウント（LINE公式アカウント）
*   Amazon Bedrockでのモデル有効化（Deepseek v3など）
*   AWS SAM CLI のインストール

## セットアップ

### 1. リポジトリのクローン
```bash
git clone https://github.com/your-username/aws-news-line-bot.git
cd aws-news-line-bot
```

### 2. パラメータの設定
AWS Systems Manager Parameter Storeに以下のパラメータを作成してください（SecureString推奨）。

*   `/line/access_token`: LINE Messaging APIのチャネルアクセストークン
*   `/line/secret`: LINE Messaging APIのチャネルシークレット（※現状コードでは未使用ですが、署名検証等で将来的に必要になる可能性があります）
*   `/line/user_id`: 通知先のLINEユーザーID（またはグループID）

### 3. デプロイ
AWS SAMを使用してデプロイします。

```bash
sam build
sam deploy --guided
```

デプロイ時のプロンプトで、スタック名やリージョン、パラメータプレフィックスなどを指定してください。

## 開発

### ローカルテスト
```bash
# 依存ライブラリのインストール
pip install -r src/requirements.txt

# テスト実行
python -m unittest discover tests
```

## ライセンス

[MIT License](LICENSE)
