import os
import json
import time
import datetime
import boto3
import logging
import pytz
import re
import numpy as np
from dateutil import parser
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from llama_cpp import Llama 
from dotenv import load_dotenv

# ===============================
# LOGGING
# ===============================
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger("english_pipeline")

# ===============================
# CONFIG
# ===============================
load_dotenv()

BUCKET = os.getenv("AWS_BUCKET_NAME", "sentiment-data-lake")
RAW_PREFIX = "raw/english/"
OUT_PREFIX = "processed/english/"
SEEN_LINKS_KEY = "processed/english/seen_links.json"

# AI Model Settings
MODEL_PATH = "/app/model.gguf"

s3 = boto3.client("s3")

# ===============================
# LOAD LOCAL BRAIN (QWEN)
# ===============================
logger.info("🧠 Loading Local AI Model (Qwen 2.5)...")
try:
    llm = Llama(
        model_path=MODEL_PATH,
        n_ctx=2048,
        n_threads=2, 
        verbose=False
    )
    logger.info("✅ Model Loaded!")
except Exception as e:
    logger.error(f"❌ Failed to load model: {e}")
    raise e

# ===============================
# HELPERS
# ===============================
def normalize_date(dt_str):
    """Parses English dates to ISO 8601 UTC"""
    if not dt_str: return None
    try:
        dt = parser.parse(str(dt_str))
        # If timezone naive, assume UTC (Guardian/BBC usually provide TZ)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.isoformat()
    except:
        return None

def enrich_article(article):
    # Prefer full text, fallback to summary
    text_source = article.get("full_text") or article.get("summary") or ""
    if not text_source: return "", "Neutral"

    # SMART TRUNCATION LOGIC
    # If text is huge (e.g. Live Blog), take first 1000 chars + last 500 chars
    # This captures the "Headlines" and the "Latest Updates"
    if len(text_source) > 1500:
        text_input = text_source[:1000] + "\n... [middle removed] ...\n" + text_source[-500:]
    else:
        text_input = text_source

    prompt = f"""<|im_start|>system
You are a senior news analyst.
1. Summarize the text in 3 concise sentences. Focus on the main event.
2. Classify sentiment as: Positive, Neutral, or Negative.

Output format:
SUMMARY: ...
SENTIMENT: ...
<|im_end|>
<|im_start|>user
Text:
{text_input}
<|im_end|>
<|im_start|>assistant
"""
    try:
        # Increased context window slightly to 2048 in initialization
        # Max tokens 200 is enough for summary
        output = llm(prompt, max_tokens=200, stop=["<|im_end|>"], temperature=0.1)
        txt = output["choices"][0]["text"].strip()
        
        summary = ""
        sentiment = "Neutral"
        
        if "SUMMARY:" in txt:
            parts = txt.split("SUMMARY:")[1].split("SENTIMENT:")
            summary = parts[0].strip()
            if len(parts) > 1:
                sentiment = parts[1].strip()
        elif "SENTIMENT:" in txt:
             sentiment = txt.split("SENTIMENT:")[1].strip()
            
        # Fallback if AI returns original text as summary (rare hallucination)
        if not summary or len(summary) < 10:
             return "", "Neutral"
            
        return summary, sentiment
    except Exception as e:
        logger.error(f"AI Error: {e}")
        return "", "Neutral"

# ===============================
# MAIN 
# ===============================
def normalize(row):
    row["published_date"] = normalize_date(row.get("published_date"))
    row["scraped_at"] = normalize_date(row.get("scraped_at"))

if __name__ == "__main__":
    from batches import process
    process(s3, BUCKET, "english", normalize, enrich_article, int(os.getenv("MAX_ENGLISH_ARTICLES", "10")))
