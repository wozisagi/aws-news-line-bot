"""
aws_blog_rss.py
AWS公式ブログ（News Blog）のRSSフィードから記事を取得
"""
import feedparser


def fetch_aws_blog_rss(limit=5):
    """
    AWS News BlogのRSSフィードを取得します。

    Args:
        limit (int): 取得する記事の上限数

    Returns:
        list[dict]: 記事のリスト
    """
    url = "https://aws.amazon.com/blogs/aws/feed/"
    articles = []

    try:
        feed = feedparser.parse(url)
        for entry in feed.entries[:limit]:
            articles.append(
                {
                    "source": feed.feed.get("title", "AWS Blog"),
                    "title": entry.get("title", "No Title"),
                    "link": entry.get("link", ""),
                    "date": entry.get("published", ""),
                }
            )
    except Exception as e:
        print(f"[ERROR] fetch_aws_blog_rss: {e}")

    return articles
