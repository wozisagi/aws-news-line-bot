import json
import logging
import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from nodes.fetch_news import fetch_aws_news
from nodes.summarize import summarize_articles
from nodes.line_notify import send_to_line
from nodes.errors import AwsNewsError, SummarizationTimeoutError


class JsonFormatter(logging.Formatter):
    """
    JSON形式でログを出力するためのフォーマッタ。
    CloudWatch Logsでの検索性を向上させるために使用します。
    """

    def format(self, record):
        """
        ログレコードをJSON形式の文字列に変換します。

        Args:
            record (logging.LogRecord): ログレコードオブジェクト

        Returns:
            str: JSON形式のログ文字列
        """
        log_record = {
            "timestamp": self.formatTime(record, self.datefmt),
            "level": record.levelname,
            "message": record.getMessage(),
            "logger": record.name,
            "module": record.module,
            "function": record.funcName,
            "line": record.lineno,
        }
        if record.exc_info:
            log_record["exception"] = self.formatException(record.exc_info)
        return json.dumps(log_record, ensure_ascii=False)


# ロガーの設定
logger = logging.getLogger()
logger.setLevel(logging.INFO)

# 既存のハンドラをクリアしてJSONフォーマッタを設定
if logger.handlers:
    for handler in logger.handlers:
        logger.removeHandler(handler)

handler = logging.StreamHandler()
handler.setFormatter(JsonFormatter())
logger.addHandler(handler)

# 定数定義
UTC = ZoneInfo("UTC")
PROJECT_NAME = os.environ.get("PROJECT_NAME", "aws-news-notifier")


def lambda_handler(event, context):
    """
    AWS Lambdaのエントリーポイント。
    Step Functionsから呼び出されることを想定しています。

    処理フロー:
    1. 前回チェック時刻をSSMから取得 (なければ24時間前)
    2. ニュース記事を取得 (fetch_aws_news) - 前回チェック時刻以降の記事のみ
    3. 記事を要約 (summarize_articles)
    4. LINEに通知 (send_to_line)
    5. 成功したら通知した記事の最新時刻をSSMに保存

    Args:
        event (dict): Lambdaイベントペイロード
        context (object): Lambdaコンテキストオブジェクト

    Returns:
        dict: 処理結果ステータスとメッセージ
    """
    # イベントペイロードの正規化
    _ = _extract_trigger_payload(event)

    # 現在時刻 (UTC)
    now_utc = datetime.now(UTC)

    try:
        # 1. 前回チェック時刻を取得
        last_checked_time = _get_last_checked_time(default_hours_ago=24)

        logger.info(
            "AWS News notifier started",
            extra={
                "last_checked_time": last_checked_time.isoformat(),
                "current_time": now_utc.isoformat(),
            },
        )

        # 2. RSSフィードから前回チェック時刻以降のAWSニュースを取得する
        news = fetch_aws_news(last_checked_time=last_checked_time)

        # 記事が0件でも "対象データなし" を通知するために後続処理へ進む
        if news is None:
            news = []

        if not news:
            logger.warning(
                "No new AWS articles found since last check", extra={"status": "warning"}
            )

        # 1回あたり10件ずつ処理する
        # fetch_aws_newsで古い順にソートされているため、ここでの先頭10件は「未通知の中で最も古い10件」となる
        if news:
            news = news[:10]

            # 3. 取得した記事一覧をLLMに渡して、読みやすい日本語の要約文を作成する
            summarized = summarize_articles(news)
        else:
            # 記事がない場合は空のリストを渡す
            summarized = []

        # 4. 出来上がった要約（または「なし」メッセージ）をLINEに送信する
        send_to_line(summarized)

        # 5. 処理が成功したら、通知した記事の最新時刻を次回の基準時刻として保存
        if summarized:
            # 通知した記事の中で最新の時刻を取得
            latest_article_time = _get_latest_article_time(summarized)
            _update_last_checked_time(latest_article_time)

        logger.info(
            "AWS News notifier completed successfully",
            extra={"count": len(summarized), "status": "success"},
        )
        return {"status": "success", "count": len(summarized)}

    except SummarizationTimeoutError:
        # タイムアウト時はリトライせず、今回の実行をスキップする
        # ユーザー定義により "Error" としてログ出力するが、処理自体は終了させる（Exit 0）
        logger.error(
            "Bedrock summarization timed out. Skipping this run.",
            extra={"status": "error"},
        )
        return {"status": "error", "message": "Skipped due to timeout"}

    except AwsNewsError:
        # 想定内のエラー
        logger.exception("AWS News notifier failed with a handled error")
        raise

    except Exception as exc:
        # 予期せぬエラー
        logger.exception("AWS News notifier failed with an unexpected error")
        raise AwsNewsError("予期せぬエラーが発生しました") from exc


def _extract_trigger_payload(event):
    """
    イベントペイロードを辞書形式に正規化します。

    Args:
        event (dict): Lambdaイベントオブジェクト

    Returns:
        dict: 正規化されたペイロード
    """
    payload = event or {}
    # EventBridgeからの詳細データが含まれている場合
    if isinstance(payload, dict) and "detail" in payload:
        payload = payload["detail"]

    # 文字列として渡された場合はJSONデコードを試みる
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError:
            logger.warning("Failed to decode payload string")
            return {}

    if not isinstance(payload, dict):
        return {}

    return payload


def _get_last_checked_time(default_hours_ago=24):
    """
    SSM Parameter Storeから前回チェック時刻を取得します。
    パラメータが存在しない場合は、現在時刻から指定時間前を返します。

    Args:
        default_hours_ago (int): パラメータ取得失敗時のデフォルト遡及時間（時間単位）

    Returns:
        datetime: 前回チェック時刻 (UTC)
    """
    import boto3
    from botocore.exceptions import ClientError

    ssm = boto3.client("ssm")
    param_name = "/line/last_checked_time"

    try:
        response = ssm.get_parameter(Name=param_name)
        value = response["Parameter"]["Value"]
        # ISOフォーマット文字列をdatetimeオブジェクトに変換
        dt = datetime.fromisoformat(value)
        # タイムゾーン情報がない場合はUTCとする
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(UTC)

    except ssm.exceptions.ParameterNotFound:
        logger.info("Last checked time parameter not found. Using default.")
        return datetime.now(UTC) - timedelta(hours=default_hours_ago)
    except (ClientError, ValueError) as e:
        logger.warning(f"Failed to get last checked time: {e}. Using default.")
        return datetime.now(UTC) - timedelta(hours=default_hours_ago)


def _get_latest_article_time(articles):
    """
    記事リストから最新の記事の時刻を取得します。

    Args:
        articles (list): 記事の辞書リスト

    Returns:
        datetime: 最新記事の時刻 (UTC)
    """
    from email.utils import parsedate_to_datetime

    latest_time = None
    for article in articles:
        raw_date = article.get("date", "")
        if raw_date:
            try:
                dt = parsedate_to_datetime(raw_date)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=UTC)
                dt_utc = dt.astimezone(UTC)

                if latest_time is None or dt_utc > latest_time:
                    latest_time = dt_utc
            except (TypeError, ValueError):
                continue

    return latest_time if latest_time else datetime.now(UTC)


def _update_last_checked_time(dt):
    """
    SSM Parameter Storeに今回チェック時刻を保存します。

    Args:
        dt (datetime): 保存する日時 (UTC)
    """
    import boto3

    ssm = boto3.client("ssm")
    param_name = "/line/last_checked_time"

    try:
        ssm.put_parameter(
            Name=param_name,
            Value=dt.isoformat(),
            Type="String",
            Overwrite=True,
            Description="Last time the AWS News Bot checked for updates",
        )
        logger.info(f"Updated last checked time to {dt.isoformat()}")
    except Exception as e:
        # ここでの失敗はメイン処理の失敗（通知失敗）とは扱わないが、ログには残す
        logger.error(f"Failed to update last checked time: {e}")

