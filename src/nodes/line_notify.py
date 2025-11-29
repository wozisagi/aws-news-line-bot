"""
line_notify.py
AI要約結果をLINEメッセージとして送信するモジュール
"""
import logging
from datetime import datetime, timezone

import boto3
import requests
from botocore.exceptions import BotoCoreError, ClientError

from nodes.errors import LineNotifyError


logger = logging.getLogger(__name__)


def send_to_line(messages):
    """
    要約済みのニュース記事をLINE Messaging APIを使用して送信します。

    SSM Parameter Storeからアクセストークンと送信先ユーザーIDを取得し、
    各記事を個別のメッセージとしてプッシュ通知します。

    Args:
        messages (list[dict]): 送信する記事データのリスト。空の場合は「データなし」を通知。

    Raises:
        LineNotifyError: パラメータ取得やLINE API呼び出しに失敗した場合
    """
    try:
        # SSM Parameter Storeからアクセストークンと送信先ユーザーIDを取り出す
        ssm = boto3.client("ssm")

        # アクセストークン（SecureStringなので復号化が必要）
        token_resp = ssm.get_parameter(Name="/line/access_token", WithDecryption=True)
        token = token_resp["Parameter"]["Value"]

        # 送信先ユーザーID
        user_id_resp = ssm.get_parameter(Name="/line/user_id")
        user_id = user_id_resp["Parameter"]["Value"]

    except (BotoCoreError, ClientError, KeyError) as exc:
        logger.exception("Failed to load LINE notification parameters from SSM")
        raise LineNotifyError("LINE送信用パラメータの取得に失敗しました") from exc

    # UTCでの日付を取得してフォーマット
    # 例: 2024-01-01 (UTC)
    now_utc = datetime.now(timezone.utc)
    date_str = now_utc.strftime("%Y-%m-%d (UTC)")

    # メッセージリストが空の場合の処理
    if not messages:
        _send_no_data_message(token, user_id, date_str)
        return

    for m in messages:
        url = m.get("url") or m.get("link") or ""
        article_date = m.get("date_utc", "")  # 記事の日付を使用

        # 1件分の通知メッセージを整形。LINEの文字数制限（5000文字）を考慮してカット
        text = (
            f"📅 {article_date} (UTC)\n"
            f"📢 {m['title']}\n\n"
            f"📝 {m['summary'][:4900]}\n"  # 安全マージン
            f"🔗 {url}"
        )

        _push_message(token, user_id, text)


def _send_no_data_message(token, user_id, date_str):
    """
    対象データが存在しない旨を通知します。

    Args:
        token (str): LINEアクセストークン
        user_id (str): 送信先ユーザーID
        date_str (str): 日付文字列
    """
    text = (
        f"📅 {date_str}\n"
        "📢 対象データなし\n\n"
        "現在の取得対象ニュースはありませんでした。"
    )
    _push_message(token, user_id, text)


def _push_message(token, user_id, text):
    """
    LINE Push APIを呼び出してメッセージを送信します。

    Args:
        token (str): LINEアクセストークン
        user_id (str): 送信先ユーザーID
        text (str): 送信するメッセージ本文

    Raises:
        LineNotifyError: APIリクエストが失敗した場合
    """
    try:
        response = requests.post(
            "https://api.line.me/v2/bot/message/push",
            headers={"Authorization": f"Bearer {token}"},
            json={"to": user_id, "messages": [{"type": "text", "text": text}]},
            timeout=10,
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        logger.exception("Failed to push LINE notification")
        raise LineNotifyError("LINE通知の送信に失敗しました") from exc
