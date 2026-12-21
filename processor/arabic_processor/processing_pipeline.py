import os
import json
import time
import datetime
import re
import boto3
import logging
import google.generativeai as genai
from dotenv import load_dotenv
from dateutil import parser
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

# ===============================
# LOGGING
# ===============================
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger("arabic_pipeline")

load_dotenv()

# ===============================
# CONFIGURATION
# ===============================
BUCKET = os.getenv("AWS_BUCKET_NAME")
RAW_PREFIX = "raw/arabic/"
OUT_PREFIX = "processed/arabic/"
SEEN_LINKS_KEY = "processed/arabic/seen_links.json"

# ===============================
# DYNAMIC KEY LOADER (THE FIX)
# ===============================
API_KEYS = []

# 1. Check for standard key
k_main = os.getenv("GEMINI_API_KEY")
if k_main: API_KEYS.append(k_main)

# 2. Check for numbered keys (1 to Infinity)
i = 1
while True:
    k = os.getenv(f"GEMINI_API_KEY_{i}")
    if not k:
        break # Stop searching when a number is missing
    API_KEYS.append(k)
    i += 1

if not API_KEYS:
    raise RuntimeError("No GEMINI_API_KEYs found in environment variables!")

logger.info(f"✅ Loaded {len(API_KEYS)}")

# Adjust limit based on key count 

MAX_ARTICLES_PER_RUN = 30 * len(API_KEYS)
logger.info(f"Dynamic Limit set to: {MAX_ARTICLES_PER_RUN} articles/run")

MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
BATCH_SIZE = 10
BATCH_SLEEP = 65

s3 = boto3.client("s3")

# ===============================
# HELPERS
# ===============================
AR_MONTHS = {
    "يناير": "January", "فبراير": "February", "مارس": "March", "أبريل": "April",
    "ابريل": "April", "مايو": "May", "يونيو": "June", "يوليو": "July",
    "أغسطس": "August", "اغسطس": "August", "سبتمبر": "September", "أكتوبر": "October",
    "اكتوبر": "October", "نوفمبر": "November", "ديسمبر": "December",
}
AR_DAYS = ["السبت","الأحد","الاحد","الاثنين","الإثنين","الثلاثاء","الاربعاء","الأربعاء","الخميس","الجمعة"]

def normalize_date(dt_str):
    if not dt_str: return None
    s = str(dt_str).strip()
    for d in AR_DAYS: s = s.replace(d + "،", "").replace(d, "")
    s = s.replace("ص", "AM").replace("م", "PM").replace("صباحا", "AM").replace("مساء", "PM")
    for ar, en in AR_MONTHS.items(): s = s.replace(ar, en)
    if "|" in s: s = s.replace("|", " ").replace("-", "/")
    try:
        cleaned = re.sub(r"[^\dT:\-+Z/ :APM]", "", s)
        
        # Detect format: ISO (YYYY-MM-DD) vs DD-MM-YYYY
        is_iso = bool(re.match(r'^\d{4}[-T]', cleaned))
        
        if is_iso:
            dt = parser.parse(cleaned, dayfirst=False)  # ISO format
        else:
            dt = parser.parse(cleaned, dayfirst=True)   # DD-MM-YYYY format
        
        return dt.strftime("%A, %d %B %Y – %H:%M")
    except: return None

def clean_text(t):
    NOISE = ["تم التصميم والتطوير بواسطة", "الموضوعات المتعلقة", "اقرأ أيضا"]
    if not t: return ""
    for p in NOISE: t = t.replace(p, "")
    return t.strip()

def generate_with_rotation(prompt):
    for index, key in enumerate(API_KEYS):
        try:
            genai.configure(api_key=key)
            model = genai.GenerativeModel(MODEL_NAME)
            response = model.generate_content(prompt)
            return response.text
        except Exception as e:
            logger.warning(f"⚠️ Key {index+1} Failed: {e}")
            continue
    return None

def clean_and_repair_json(text):
    if not text: return None
    text = text.strip()
    if "```" in text:
        text = text.replace("```json", "").replace("```", "").strip()
    try:
        return json.loads(text)
    except:
        pass
    # Fallback Regex
    summary_match = re.search(r'"summary"\s*:\s*"(.*?)"', text, re.DOTALL)
    sentiment_match = re.search(r'"sentiment"\s*:\s*"(.*?)"', text, re.DOTALL)
    
    summary = summary_match.group(1) if summary_match else ""
    sentiment = sentiment_match.group(1) if sentiment_match else "Neutral"
    summary = summary.replace('"', "'")
    
    return {"summary": summary, "sentiment": sentiment}

def enrich_article(article):
    full_text = article.get("full_text", "").strip()
    if not full_text: return "", "Neutral"

    prompt = f"""
    You are an expert Arabic news analyst.
    Analyze the following text and provide a structured JSON output.
    
    TEXT:
    {full_text[:3000]}

    OUTPUT FORMAT (Strict JSON):
    {{
        "summary": "Write a comprehensive summary in Arabic (1-2 sentences). Use purely Arabic characters.",
        "sentiment": "Positive/Neutral/Negative"
    }}
    """

    txt = generate_with_rotation(prompt)
    data = clean_and_repair_json(txt)

    if not data: 
        return "", "Neutral"

    return data.get("summary", ""), data.get("sentiment", "Neutral")

# ===============================
# MAIN
# ===============================
def normalize(row):
    row["published_date"] = normalize_date(row.get("published_date"))
    row["scraped_at"] = normalize_date(row.get("scraped_at"))
    row["full_text"] = clean_text(row.get("full_text") or row.get("summary") or "")

if __name__ == "__main__":
    from batches import process
    process(s3, BUCKET, "arabic", normalize, enrich_article, MAX_ARTICLES_PER_RUN, BATCH_SLEEP)
