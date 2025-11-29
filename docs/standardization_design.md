# 標準化実装設計書

## 1. はじめに
本ドキュメントは、`aws-news-line-bot` プロジェクトにおける実装の標準化指針を定めたものです。
開発者は本指針に従い、コードの品質、可読性、保守性を維持してください。

## 2. コーディング規約 (Python)

### 2.1 スタイルガイド
- **PEP 8** に準拠することを基本とします。
- インデントは **スペース4つ** を使用します。
- 1行の文字数は **88文字** (Black標準) または **120文字** 以内を目安とします。

### 2.2 型ヒント (Type Hints)
- Python 3.9以降の型ヒント記法を使用します。
- すべての関数の引数と戻り値に型ヒントを付与することを推奨します。
- `typing` モジュール (`List`, `Dict`, `Optional`, `Any` 等) を適切に使用してください。

```python
def process_data(items: list[str]) -> dict[str, int]:
    ...
```

### 2.3 ドキュメンテーション (Docstrings)
- すべてのモジュール、クラス、関数に Docstring を記述してください。
- 形式は **Google Style** を採用します。
- 日本語で記述し、以下の要素を含めてください。
    - **概要**: 何をする関数/クラスなのか
    - **Args**: 引数の説明と型
    - **Returns**: 戻り値の説明と型
    - **Raises**: 送出される可能性のある例外

```python
def fetch_news(limit: int = 10) -> list[dict]:
    """
    ニュース記事を取得します。

    Args:
        limit (int): 取得する記事の上限数

    Returns:
        list[dict]: 記事辞書のリスト

    Raises:
        NewsFetchError: 取得に失敗した場合
    """
```

### 2.4 インポート順序
以下の順序でグループ化し、アルファベット順にソートしてください。
1. 標準ライブラリ (`import os`, `import json` 等)
2. サードパーティライブラリ (`import boto3`, `import requests` 等)
3. ローカルアプリケーションモジュール (`from nodes.errors import ...` 等)

## 3. ログ設計

### 3.1 ログフォーマット
- CloudWatch Logs での検索・分析を容易にするため、**JSON形式** で出力します。
- 以下のフィールドを含めます。
    - `timestamp`: タイムスタンプ
    - `level`: ログレベル (INFO, ERROR, etc.)
    - `message`: ログ本文
    - `logger`: ロガー名
    - `module`: 発生モジュール名
    - `function`: 発生関数名
    - `line`: 行番号
    - `exception`: 例外情報（エラー時のみ）

### 3.2 ログレベル運用
- **DEBUG**: 開発時のデバッグ情報。詳細な変数の中身など。
- **INFO**: 正常な処理の流れ（開始、終了、主要なイベント、統計情報）。
- **WARNING**: 継続可能だが注意が必要な状態（例: 記事が0件、Deepseekヘルスチェック失敗）。
- **ERROR**: 処理の継続が困難、または一部機能が失敗した状態（例: APIエラー、タイムアウト）。

## 4. エラーハンドリング

### 4.1 例外設計
- アプリケーション独自の基底例外クラス `AwsNewsError` を定義し、全てのカスタム例外はこれを継承してください。
- 各機能ごとに具体的な例外クラスを定義してください。
    - `NewsFetchError`: ニュース取得失敗
    - `SummarizationError`: 要約失敗
    - `SummarizationTimeoutError`: 要約タイムアウト
    - `LineNotifyError`: 通知失敗

### 4.2 終了ステータス
Lambda関数の戻り値として、以下のステータスを返却します。

| ステータス | 定義 | Step Functionsでの扱い |
| :--- | :--- | :--- |
| `success` | 正常終了（記事あり） | 次のステップへ（あれば） |
| `warning` | 警告終了（記事なし）| 成功扱い、「対象データなし」を通知 |
| `error` | 異常終了（タイムアウト等） | リトライせず終了（または通知） |

## 5. ディレクトリ構成

機能単位でモジュールを分割する **Nodesパターン** を採用しています。

```
src/
├── main.py                  # コントローラー
├── nodes/
│   ├── fetch_news.py        # ニュース取得
│   ├── summarize.py         # 要約
│   ├── line_notify.py       # 通知
│   ├── errors.py            # 例外定義
│   └── parsers/             # RSSパーサー
│       ├── aws_new_rss.py
│       └── aws_blog_rss.py
```

## 6. 環境変数と設定

- 機密情報（APIキー、トークン等）は **SSM Parameter Store** で管理し、環境変数には含めないでください。
- アプリケーションの動作設定（プロジェクト名など）は環境変数で管理します。
