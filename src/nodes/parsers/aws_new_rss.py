"""
aws_new_rss.py
AWS What's New（RSS）フィードから記事を取得
"""
import feedparser


def fetch_aws_new_rss(limit=10):
    """
    AWS What's NewのRSSフィードを取得します。

    Args:
        limit (int): 取得する記事の上限数

    Returns:
        list[dict]: 記事のリスト
    """
    url = "https://aws.amazon.com/new/feed/"
    articles = []

    try:
        feed = feedparser.parse(url)
        for entry in feed.entries[:limit]:
            articles.append(
                {
                    "source": feed.feed.get("title", "AWS What's New"),
                    "title": entry.get("title", "No Title"),
                    "link": entry.get("link", ""),
                    "date": entry.get("published", ""),
                }
            )
    except Exception as e:
        print(f"[ERROR] fetch_aws_new_rss: {e}")

    return articles
