"""
errors.py
AWSニュース通知パイプラインで使用するカスタム例外クラス定義
"""


class AwsNewsError(Exception):
    """
    AWS News Notifierのベースとなる例外クラス。
    全てのカスタム例外はこのクラスを継承します。
    """


class NewsFetchError(AwsNewsError):
    """
    RSSフィードの取得に失敗した場合に発生する例外。
    """


class SummarizationError(AwsNewsError):
    """
    Bedrockによる要約処理が失敗した場合に発生する例外。
    """


class SummarizationTimeoutError(SummarizationError):
    """
    Bedrockによる要約処理がタイムアウトした場合に発生する例外。
    """


class LineNotifyError(AwsNewsError):
    """
    LINEへの通知送信に失敗した場合に発生する例外。
    """
