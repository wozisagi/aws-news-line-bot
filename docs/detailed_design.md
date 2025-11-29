# 詳細設計書

## 1. ディレクトリ構成
ソースコードは `src/` 配下に配置し、機能ごとにモジュール分割を行う。

```
src/
├── main.py                  # Lambdaエントリーポイント（コントローラー）
├── nodes/
│   ├── fetch_news.py        # ニュース取得ロジック
│   ├── summarize.py         # AI要約ロジック
│   ├── line_notify.py       # LINE通知ロジック
│   ├── errors.py            # カスタム例外定義
│   └── parsers/             # RSSパーサー
│       ├── aws_new_rss.py
│       └── aws_blog_rss.py
└── requirements.txt         # 依存ライブラリ
```

## 2. モジュール詳細設計

### 2.1 `main.py`
- **役割**: 処理全体の制御。Step Functionsからのイベントを受け取り、各ノード関数を順次呼び出す。
- **関数 `lambda_handler(event, context)`**:
  1. `_extract_trigger_payload` でイベントからパラメータを抽出。
  2. SSMから `last_checked_time` (UTC) を取得。
  3. `fetch_aws_news` を呼び出し、記事リストを取得（古い順）。
  4. 記事が0件でも処理を続行（「データなし」通知のため）。
  5. 記事がある場合のみ、先頭から **最大10件** に絞り込み、`summarize_articles` を呼び出し要約を作成。記事がない場合は要約処理をスキップし、空のリストを使用。
  6. `send_to_line` を呼び出し通知を実行（記事がある場合は要約結果、ない場合は「現在の取得対象ニュースはありませんでした」メッセージ）。
  7. 処理成功時、`last_checked_time` をSSMに保存（更新）。
     - **記事あり**: 通知した記事の中で最も新しい記事の時刻 (UTC)
     - **記事なし**: 現在時刻 (UTC)
  8. 例外処理:
     - `SummarizationTimeoutError`: エラーログ (`status="error"`) を出力し、**正常終了 (Exit 0)** する（スキップ）。Parameter Storeは更新しない。
     - その他エラー: エラーログを出力し `raise`。

### 2.2 `nodes/fetch_news.py`
- **役割**: RSSフィードの取得と日付フィルタリング。
- **関数 `fetch_aws_news(last_checked_time, max_articles_per_site=100)`**:
  - What's New と Blog のRSSを取得（各サイト最大100件）。
  - 取得した記事の日付を **UTC** に統一。
  - `last_checked_time` より新しい記事のみを抽出。
  - **日付の古い順（昇順）**にソートして返却。
- **データ構造（記事辞書）**:
  ```python
  {
      "title": "記事タイトル",
      "link": "記事URL",
      "date": "元の公開日時文字列",
      "date_utc": "YYYY-MM-DD HH:MM:SS (UTC)",
      ...
  }
  ```

### 2.3 `nodes/summarize.py`
- **役割**: Amazon Bedrockを使用した要約生成。
- **関数 `summarize_articles(articles)`**:
  - **ヘルスチェック**:
    - 処理開始時に Deepseek (`deepseek.v3-v1:0`) に "Hi" を送信。
    - **10秒**以内に応答がない場合、**OpenAI GPT-OSS 120B** (`openai.gpt-oss-120b-1:0`) に切り替える。
  - `boto3` で `bedrock-runtime` クライアントを初期化（読み込みタイムアウト120秒）。
  - `ThreadPoolExecutor` (max_workers=5) を使用して並列処理。
  - プロンプト: "以下のAWSニュースを自然な日本語で600文字以内に要約してください..."
  - タイムアウト時は `SummarizationTimeoutError` を送出。

### 2.4 `nodes/line_notify.py`
- **役割**: LINEへのメッセージ送信。
- **関数 `send_to_line(messages)`**:
  - SSM Parameter Storeからアクセストークン等を取得。
  - **記事がある場合**: 記事の日付 (`date_utc`) を使用してメッセージを作成。
  - **記事がない場合**: 現在のUTC日付と「現在の取得対象ニュースはありませんでした」メッセージを送信。
  - フォーマット（記事あり）:
    ```
    📅 YYYY-MM-DD HH:MM:SS (UTC)
    📢 記事タイトル
    
    📝 要約本文...
    🔗 記事URL
    ```
  - フォーマット（記事なし）:
    ```
    📅 YYYY-MM-DD (UTC)
    📢 対象データなし
    
    現在の取得対象ニュースはありませんでした。
    ```

## 3. 運用設計

### 3.1 終了ステータス定義

| ステータス | 終了コード | 定義 | ログ出力例 | CloudWatch アラーム |
| :--- | :--- | :--- | :--- | :--- |
| **正常終了 (Normal)** | 0 (Success) | 記事の取得・要約・通知が成功 | `status="success"` | 不要 |
| **警告終了 (Warning)** | 0 (Success) | **新着記事なし (0件)** | `status="warning"` | 不要（静観） |
| **異常終了 (Error)** | 0 (Success) | **タイムアウト** (スキップ) | `status="error"` | 要確認 (リトライなし) |
| **異常終了 (Error)** | 1 (Error) | その他継続不可能なエラー | `status="error"` | **要通知** |

※ タイムアウト時は「スキップ」扱いとするため、ログはErrorだが終了コードは0とし、Step Functionsでのリトライは行わない。

### 3.2 ログ設計 (CloudWatch Logs)

JSON形式で構造化ログを出力します。

**共通フィールド:**
```json
{
  "timestamp": "2025-11-24 12:00:00,000",
  "level": "INFO",
  "message": "ログメッセージ",
  "logger": "logger_name",
  "module": "module_name",
  "function": "function_name",
  "line": 123,
  "status": "success"  // 完了時のみ
}
```

**主なログパターンとフィルタリング:**

1. **正常終了 (Success)**
   - フィルター: `{ $.status = "success" }`
   - 意味: 記事の通知が完了した。

2. **警告 (Warning)**
   - フィルター: `{ $.status = "warning" }`
   - 意味: 新着記事がなかった (No Data)。

3. **異常 (Error)**
   - フィルター: `{ $.status = "error" }` または `{ $.level = "ERROR" }`
   - 意味: タイムアウト（スキップ）またはその他の障害が発生した。

### 3.3 LINE通知メッセージパターン

**パターンA: 記事あり**
```text
📅 2025-11-24 10:00:00 (UTC)
📢 [AWS] Amazon EC2 が新しいインスタンスタイプを追加

📝 Amazon EC2に新しいインスタンスタイプ...（要約）...
🔗 https://aws.amazon.com/...
```

**パターンB: 記事なし**
```text
📅 2025-11-24 (UTC)
📢 対象データなし

現在の取得対象ニュースはありませんでした。
```

## 4. 環境変数

| 変数名 | 説明 | デフォルト値 |
| --- | --- | --- |
| `PROJECT_NAME` | プロジェクト名 | `aws-news-notifier` |
