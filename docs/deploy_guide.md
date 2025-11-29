# デプロイ手順書

## 1. 前提条件
以下のツールがインストールされていること。
- AWS CLI
- AWS SAM CLI
- Docker (SAMビルド用)
- Python 3.12

## 2. 事前準備 (SSM Parameter Store)
デプロイ前に、LINE Messaging APIの認証情報をAWS Systems Manager Parameter Storeに登録する。

```bash
# LINE チャネルアクセストークン (SecureString)
aws ssm put-parameter \
    --name "/line/access_token" \
    --value "YOUR_CHANNEL_ACCESS_TOKEN" \
    --type "SecureString"

# LINE ユーザーID (String)
aws ssm put-parameter \
    --name "/line/user_id" \
    --value "YOUR_USER_ID" \
    --type "String"

# LINE チャネルシークレット (SecureString) - ※現状コードでは未使用だが予約
aws ssm put-parameter \
    --name "/line/secret" \
    --value "YOUR_CHANNEL_SECRET" \
    --type "SecureString"

# (Optional) 前回チェック時刻の手動設定
# 初回実行時は自動で「24時間前」が設定されるが、特定の日時から開始したい場合は手動設定可能
# aws ssm put-parameter \
#     --name "/line/last_checked_time" \
#     --value "2024-01-01T00:00:00+09:00" \
#     --type "String"
```

## 3. ビルドとデプロイ

### 3.1 ビルド
プロジェクトルートで以下のコマンドを実行する。
```bash
sam build --use-container
```

### 3.2 デプロイ
初回デプロイ時は `--guided` オプションを使用する。
```bash
sam deploy --guided
```

**パラメータ設定例**:
- **Stack Name**: `aws-news-line-bot`
- **AWS Region**: `ap-northeast-1`
- **ProjectName**: `aws-news-notifier`
- **NotificationEmail**: `your-email@example.com` (エラー通知先)
- **Confirm changes before deploy**: `Y`
- **Allow SAM CLI IAM role creation**: `Y`
- **Save arguments to configuration file**: `Y`

2回目以降は以下のみで可。
```bash
sam deploy
```

## 4. デプロイ後の確認

### 4.1 SNSサブスクリプション確認
デプロイ完了後、指定したメールアドレスにAWSから「AWS Notification - Subscription Confirmation」という件名のメールが届く。
メール内の **"Confirm subscription"** リンクを必ずクリックすること。これを行わないとエラー通知が届かない。

### 4.2 動作確認
AWSマネジメントコンソールから Step Functions を開き、ステートマシン `aws-news-notifier-state-machine` を手動実行して動作を確認する。
