# 基本設計書

## 1. システム構成図
本システムの全体アーキテクチャは以下の通りである。AWSサーバーレスサービスを活用し、運用負荷の低い構成とする。

```mermaid
graph TD
    Scheduler[EventBridge Scheduler] -->|毎日 07:30, 12:30, 18:00 JST| SFn[Step Functions]
    SFn -->|Invoke| Lambda[AWS Lambda\n(AwsNewsFunction)]
    
    subgraph AWS Cloud
        Lambda -->|Get/Put LastTime| SSM[SSM Parameter Store]
        Lambda -->|Invoke Model| Bedrock[Amazon Bedrock\n(Deepseek v3 / GPT-OSS)]
        Lambda -->|Fetch RSS| RSS[AWS RSS Feeds]
        
        SFn -.->|Catch Error| SNS[Amazon SNS]
    end
    
    Lambda -->|Push Message| LINE[LINE Messaging API]
    SNS -->|Email| Admin[管理者メールアドレス]
    RSS -->|News Data| Lambda
```
![Architecture Diagram](images/architecture_diagram.png)

## 2. コンポーネント定義

| コンポーネント | 役割 | 備考 |
| --- | --- | --- |
| **EventBridge Scheduler** | 定期実行のトリガー | 毎日 07:30, 12:30, 18:00 JSTにStep Functionsを起動 |
| **Step Functions** | 処理のオーケストレーション | エラーハンドリングを担当 |
| **AWS Lambda** | メイン処理ロジック | ニュース取得、要約指示、LINE通知を実行 |
| **Amazon Bedrock** | 生成AI基盤 | ニュース記事の要約生成に使用 (Deepseek v3 / GPT-OSS) |
| **SSM Parameter Store** | 設定値・機密情報管理 | LINEトークン等を安全に保存 |
| **Amazon SNS** | エラー通知 | 処理失敗時に管理者へメール送信 |
| **CloudWatch Logs** | ログ出力 | アプリケーションログおよび実行ログの保存 |

## 3. データフロー

1. **起動**: EventBridge Schedulerがスケジュール通りにStep Functionsステートマシンを実行開始する。
2. **処理実行**: Step FunctionsがLambda関数を呼び出す。
3. **前回時刻取得**: LambdaがSSM Parameter Storeから「前回チェック時刻」を取得する（存在しない場合は24時間前とする）。
4. **ニュース取得**: LambdaがAWS公式のRSSフィード（What's New, Blog）にアクセスし、データを取得する。
5. **フィルタリング**: Lambda内で、「前回チェック時刻」より新しい記事のみを抽出する。
6. **要約生成**: 対象記事がある場合、LambdaからBedrock APIを呼び出し、記事の要約を生成する。記事がない場合はスキップ。
7. **通知送信**:
   - LambdaがSSM Parameter StoreからLINEアクセストークンを取得する。
   - LINE Messaging APIを呼び出し、要約結果（記事あり）または「現在の取得対象ニュースはありませんでした」メッセージ（記事なし）をユーザーに送信する。
8. **時刻更新**: 処理成功時、以下のように `last_checked_time` をSSMに保存（更新）。
   - **記事あり**: 通知した記事の中で最も新しい記事の時刻 (UTC)
   - **記事なし**: 現在時刻 (UTC)
9. **終了**: Lambdaが処理結果（処理件数など）を返し、Step Functionsが正常終了する。

## 4. 外部インターフェース

### 4.1 入力（データソース）
- **AWS What's New RSS**: `https://aws.amazon.com/new/feed/`
- **AWS News Blog RSS**: `https://aws.amazon.com/blogs/aws/feed/`

### 4.2 出力（通知先）
- **LINE Messaging API**:
  - エンドポイント: `https://api.line.me/v2/bot/message/push`
  - メソッド: POST
  - 認証: Bearer Token (SSMより取得)

### 4.3 AIサービス
- **Amazon Bedrock**:
  - メインモデル: `deepseek.v3-v1:0`
  - フォールバックモデル: `openai.gpt-oss-120b-1:0`
  - インターフェース: `bedrock-runtime.converse` API

## 5. エラー処理方針
- **タイムアウト**: Bedrockの応答待ち等でタイムアウトした場合は、**リトライを行わず**、その回の実行をスキップする（ログにはErrorとして記録されるが、Step Functionsは成功扱いとする）。
- **致命的なエラー**: コードのバグや外部サービスの完全停止など、継続不可能なエラーは失敗とし、SNSを通じて管理者にメール通知を行う。
