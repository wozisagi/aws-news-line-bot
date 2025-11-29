"""
fetch_news.py
AWSの最新情報をRSSフィードから取得する統括モジュール
"""
import logging
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

from nodes.errors import NewsFetchError
from nodes.parsers.aws_blog_rss import fetch_aws_blog_rss
from nodes.parsers.aws_new_rss import fetch_aws_new_rss


logger = logging.getLogger(__name__)


def fetch_aws_news(last_checked_time, max_articles_per_site=100):
    """
    AWS What's New と AWS News Blog のRSSをまとめて取得し、
    指定された時刻（last_checked_time）以降に公開された記事のみをフィルタリングして返します。

    Args:
        last_checked_time (datetime): この時刻より新しい記事を取得する (UTC)
        max_articles_per_site (int): 各サイトから取得する最大記事数

    Returns:
        list[dict]: フィルタリングされた記事のリスト。
                    各記事は辞書形式で、title, link, date, source キーを持つ。

    Raises:
        NewsFetchError: ニュース取得中に予期せぬエラーが発生した場合
    """
    # 処理全体の計測に使うタイマー。遅い箇所が分かる
    start_time = time.perf_counter()
    all_articles = []

    try:
        # What's NewのRSSを読み込み、取得件数や所要時間をログに残す
        logger.info("Fetching AWS What's New RSS (limit=%d)", max_articles_per_site)
        feed_start = time.perf_counter()
        new_articles = fetch_aws_new_rss(max_articles_per_site)
        logger.info(
            "Fetched %d items from AWS What's New in %.2fs",
            len(new_articles),
            time.perf_counter() - feed_start,
        )
        all_articles.extend(new_articles)

        # AWS News Blog側も同じように読み込む
        logger.info("Fetching AWS News Blog RSS (limit=%d)", max_articles_per_site)
        feed_start = time.perf_counter()
        blog_articles = fetch_aws_blog_rss(max_articles_per_site)
        logger.info(
            "Fetched %d items from AWS News Blog in %.2fs",
            len(blog_articles),
            time.perf_counter() - feed_start,
        )
        all_articles.extend(blog_articles)

        # UTCタイムゾーン
        utc = ZoneInfo("UTC")

        # last_checked_time が timezone aware でない場合は UTC を付与
        if last_checked_time.tzinfo is None:
            last_checked_time = last_checked_time.replace(tzinfo=utc)
        else:
            last_checked_time = last_checked_time.astimezone(utc)

        logger.info("Filtering articles newer than %s", last_checked_time)

        for article in all_articles:
            # RSS内の日付文字列をdatetimeにし、UTCに変換した値を一時的に持たせる
            raw_date = article.get("date", "")
            parsed_dt = None
            if raw_date:
                try:
                    parsed_dt = parsedate_to_datetime(raw_date)
                    if parsed_dt.tzinfo is None:
                        parsed_dt = parsed_dt.replace(tzinfo=timezone.utc)
                except (TypeError, ValueError):
                    parsed_dt = None

            if parsed_dt:
                date_utc_dt = parsed_dt.astimezone(utc)
                article["_date_utc_dt"] = date_utc_dt
                article["date_utc"] = date_utc_dt.strftime("%Y-%m-%d %H:%M:%S")
                logger.debug(
                    "candidate_date_raw=%s -> utc=%s", raw_date, article["date_utc"]
                )
            else:
                article["_date_utc_dt"] = None
                article["date_utc"] = ""
                logger.debug("candidate_date_raw=%s -> utc=unparsed", raw_date)

        # 変換済みの日時情報を元に、前回チェック時刻より新しい記事だけを残す
        target_articles = [
            a
            for a in all_articles
            if a.get("_date_utc_dt") and a["_date_utc_dt"] > last_checked_time
        ]

        # 日付順でソート（古い順）
        # 1回あたり10件ずつ処理するため、古いものから順に処理してParameter Storeを更新していく
        target_articles.sort(key=lambda x: x.get("_date_utc_dt"), reverse=False)

        # 呼び出し側に余計な内部フィールドを見せないよう削除
        for article in target_articles:
            article.pop("_date_utc_dt", None)

        # 全体の所要時間や平均処理時間をログ出力。遅延検知に役立つ
        total_elapsed = time.perf_counter() - start_time
        raw_count = len(all_articles)
        target_count = len(target_articles)
        avg_per_article = total_elapsed / raw_count if raw_count else 0
        avg_per_20 = avg_per_article * 20 if raw_count else 0
        logger.info(
            "RSS fetch finished in %.2fs (raw=%d, target=%d, avg %.2fs/article, %.2fs/20 articles)",
            total_elapsed,
            raw_count,
            target_count,
            avg_per_article,
            avg_per_20,
        )

        return target_articles

    except Exception as exc:
        logger.exception("Failed to fetch AWS news feeds")
        raise NewsFetchError("AWSニュースの取得に失敗しました") from exc
