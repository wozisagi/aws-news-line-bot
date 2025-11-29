"""
summarize.py
AWSの最新情報をLLMで日本語要約する
"""
import concurrent.futures
import logging
import time

import boto3
from botocore.config import Config
from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    ConnectTimeoutError,
    ReadTimeoutError,
)

from nodes.errors import SummarizationError, SummarizationTimeoutError


logger = logging.getLogger(__name__)


def check_deepseek_health(bedrock_client):
    """
    Deepseekモデルのヘルスチェックを行います。
    "Hi" を送信し、10秒以内に応答があればHealthyとみなします。

    Args:
        bedrock_client (boto3.client): Bedrockランタイムクライアント

    Returns:
        bool: ヘルスチェック成功ならTrue、失敗ならFalse
    """
    try:
        start = time.perf_counter()
        bedrock_client.converse(
            modelId="deepseek.v3-v1:0",
            messages=[{"role": "user", "content": [{"text": "Hi"}]}],
            inferenceConfig={"maxTokens": 10, "temperature": 0.1},
        )
        elapsed = time.perf_counter() - start
        logger.info("Deepseek health check passed in %.2fs", elapsed)
        return True
    except Exception as e:
        logger.warning("Deepseek health check failed: %s", e)
        return False


def summarize_articles(articles):
    """
    ニュース記事のリストを受け取り、Bedrockを使用して日本語の要約を生成します。
    並列処理を行い、全体の処理時間を短縮します。

    Args:
        articles (list[dict]): ニュース記事の辞書リスト

    Returns:
        list[dict]: 要約（summaryキー）が追加された記事リスト

    Raises:
        SummarizationError: Bedrock呼び出しに失敗した場合
        SummarizationTimeoutError: Bedrock呼び出しがタイムアウトした場合
    """
    import concurrent.futures

    try:
        # Bedrockランタイムに接続するクライアントを生成
        # タイムアウトを少し長めに設定して、大きなモデルの応答待ちに対応
        # ただしヘルスチェック時は別途短いタイムアウトが必要だが、boto3のconfigはクライアント単位
        # そのため、ヘルスチェック用には別途クライアントを作るか、converse呼び出し側で制御できないため
        # ここでは全体のタイムアウト設定(120s)を使用し、計測時間で判断する
        config = Config(read_timeout=120)
        bedrock = boto3.client(
            "bedrock-runtime", region_name="ap-northeast-1", config=config
        )
    except (BotoCoreError, ClientError) as exc:
        logger.exception("Bedrock client initialization failed")
        raise SummarizationError("Bedrockクライアントの初期化に失敗しました") from exc

    # ヘルスチェック実行
    # boto3のconverseには直接タイムアウトを指定できないため、
    # 厳密に「3秒で切る」にはクライアント再作成が必要だが、
    # 簡易的に「応答が返ってきた時間」または「例外」で判断する。
    # 本当に3秒で切りたい場合は signal 等が必要だがLambdaでは制限があるため、
    # ここでは「ヘルスチェック用の短いタイムアウトを持つクライアント」を一時的に作る
    try:
        health_config = Config(
            read_timeout=10, connect_timeout=10, retries={"max_attempts": 0}
        )
        health_client = boto3.client(
            "bedrock-runtime", region_name="ap-northeast-1", config=health_config
        )
        is_deepseek_healthy = check_deepseek_health(health_client)
    except Exception:
        is_deepseek_healthy = False

    if is_deepseek_healthy:
        model_id = "deepseek.v3-v1:0"
        logger.info("Using Primary Model: %s", model_id)
    else:
        model_id = "openai.gpt-oss-120b-1:0"
        logger.warning(
            "Deepseek is unhealthy. Switching to Fallback Model: %s", model_id
        )

    summarized = []
    overall_start = time.perf_counter()
    count = len(articles)
    logger.info(
        "Summarizing %d articles with Bedrock model %s (Parallel)", count, model_id
    )

    def _process_single_article(article):
        """1記事分の要約処理を行う内部関数"""
        url = article.get("link") or article.get("url") or ""
        prompt = (
            "以下のAWSニュースを自然な日本語で600文字以内に要約してください。"
            "初学者にもわかるように丁寧に説明して。\n"
            "重要な技術内容・リリース内容を具体的に含めてください。\n"
            "**重要: Markdown記法（**太字**など）は絶対に使わないでください。プレーンテキストのみで出力してください。**\n\n"
            f"タイトル: {article['title']}\nURL: {url}\n"
        )

        item_start = time.perf_counter()
        try:
            res = bedrock.converse(
                modelId=model_id,
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"maxTokens": 1200, "temperature": 0.7},
            )

            # 柔軟なレスポンスパース（Deepseek/Claude と OpenAI の両方に対応）
            summary = ""
            try:
                content_list = res["output"]["message"]["content"]
                # リスト内の各ブロックを確認
                for content_item in content_list:
                    # 1. 標準形式 / OpenAIのテキストブロック: {"text": "..."}
                    if "text" in content_item:
                        # reasoningContentが含まれていない、またはtextがメインのブロックを採用
                        # OpenAIの場合、reasoningContentだけのブロックには text キーがないことが多いが、
                        # もしあっても除外したい場合はここでチェック可能。
                        # 現状のログでは reasoningContent ブロックは {"reasoningContent": ...} のみで text キーがない。
                        # text ブロックは {"text": "..."} となっている。
                        summary = content_item["text"].strip()
                        if summary:
                            break

                    # 2. 万が一 text キーがなく、直接文字列の場合（稀なケース）
                    elif isinstance(content_item, str):
                        summary = content_item.strip()
                        break

                # ループしても見つからなかった場合のフォールバック（通常ここには来ないはず）
                if not summary:
                    # 念のため最初の要素の text を取ろうとしてみる、あるいは全体をダンプ
                    if content_list and "text" in content_list[0]:
                        summary = content_list[0]["text"].strip()
                    else:
                        logger.warning(
                            "No 'text' field found in Bedrock response content: %s",
                            content_list,
                        )
                        summary = str(content_list)

            except Exception as e:
                logger.error(f"Failed to parse Bedrock response: {e}")
                # 最終手段: 全体を文字列化
                try:
                    summary = str(res["output"]["message"]["content"]).strip()
                except Exception:
                    summary = "要約の取得に失敗しました"

            # Markdown除去（念のため）
            summary = _strip_markdown(summary)

            item_elapsed = time.perf_counter() - item_start
            if item_elapsed > 10:
                logger.warning(
                    "Bedrock summary took %.2fs (>10s) for title='%s'",
                    item_elapsed,
                    article.get("title"),
                )
            else:
                logger.debug(
                    "Bedrock summary finished in %.2fs for title='%s'",
                    item_elapsed,
                    article.get("title"),
                )
            return {**article, "summary": summary}

        except (ReadTimeoutError, ConnectTimeoutError) as exc:
            logger.error(
                "Bedrock summarization timed out for article: %s", article.get("title")
            )
            raise SummarizationTimeoutError(
                f"Timeout for {article.get('title')}"
            ) from exc

        except (BotoCoreError, ClientError, KeyError, IndexError) as exc:
            logger.error(
                "Bedrock summarization failed for article: %s", article.get("title")
            )
            raise SummarizationError(f"Failed for {article.get('title')}") from exc

    # 並列実行
    # max_workers=5 程度にしてスロットリングを回避しつつ高速化
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
        # futureと記事の対応付け
        future_to_article = {
            executor.submit(_process_single_article, a): a for a in articles
        }

        completed_count = 0
        for future in concurrent.futures.as_completed(future_to_article):
            article = future_to_article[future]
            try:
                result = future.result()
                summarized.append(result)
                completed_count += 1
                # 進捗ログ: 5件ごとまたは全件完了時に出力
                if completed_count % 5 == 0 or completed_count == count:
                    logger.info(
                        "Progress: %d/%d articles summarized", completed_count, count
                    )
            except Exception as exc:
                # 1つでも失敗したらループを抜けて例外を上に投げる（Step Functionsでリトライさせるため）
                logger.error(
                    "Error processing article '%s': %s", article.get("title"), exc
                )
                raise exc

    # まとめて要約した結果の統計を残す
    total_elapsed = time.perf_counter() - overall_start
    avg_per_article = total_elapsed / count if count else 0
    avg_per_20 = avg_per_article * 20 if count else 0
    logger.info(
        "Summaries completed in %.2fs for %d articles (avg %.2fs/article, %.2fs/20 articles)",
        total_elapsed,
        count,
        avg_per_article,
        avg_per_20,
    )

    return summarized


def _strip_markdown(text):
    """
    テキストからMarkdown記法を簡易的に除去します。
    LINE通知でレイアウトが崩れるのを防ぐため。

    Args:
        text (str): Markdownを含むテキスト

    Returns:
        str: Markdownを除去したテキスト
    """
    import re

    if not text:
        return ""

    # 太字 (**text** or __text__)
    text = re.sub(r"\*\*(.*?)\*\*", r"\1", text)
    text = re.sub(r"__(.*?)__", r"\1", text)

    # イタリック (*text* or _text_)
    text = re.sub(r"\*(.*?)\*", r"\1", text)
    text = re.sub(r"_(.*?)_", r"\1", text)

    # リンク [text](url) -> text
    text = re.sub(r"\[(.*?)\]\(.*?\)", r"\1", text)

    # 見出し (# Header) -> Header
    text = re.sub(r"^#+\s*", "", text, flags=re.MULTILINE)

    # リストマーカー (- Item) -> ・Item
    text = re.sub(r"^\s*[-*]\s+", "・", text, flags=re.MULTILINE)

    # コードブロック (```)
    text = text.replace("```", "")

    return text.strip()
