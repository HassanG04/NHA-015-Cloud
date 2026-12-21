import os
import json
import psycopg2
import boto3
import logging
import numpy as np
from dotenv import load_dotenv
from sentence_transformers import SentenceTransformer
from pgvector.psycopg2 import register_vector

# --------------------------
# LOGGING CONFIG
# --------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger("etl_rds_loader")

load_dotenv()

# --------------------------
# CONFIG
# --------------------------
PG_HOST = os.getenv("RDS_HOST")
PG_PORT = os.getenv("RDS_PORT", "5432")
PG_DB = os.getenv("RDS_DB")
PG_USER = os.getenv("RDS_USER")
PG_PASSWORD = os.getenv("RDS_PASSWORD")

AWS_REGION = os.getenv("AWS_REGION", "eu-north-1")
S3_BUCKET = os.getenv("AWS_BUCKET_NAME", "sentiment-data-lake")

SIMILARITY_THRESHOLD = 0.85 

s3 = boto3.client("s3", region_name=AWS_REGION)

logger.info("Loading the model (MiniLM-L12)...")
model = SentenceTransformer('paraphrase-multilingual-MiniLM-L12-v2')
logger.info("Model Loaded.")

# -------------------------------------------------
# DATABASE HELPERS 
# -------------------------------------------------
def get_pg_conn(register_vec=True):
    conn = psycopg2.connect(
        host=PG_HOST,
        port=PG_PORT,
        user=PG_USER,
        password=PG_PASSWORD,
        database=PG_DB, sslmode='require', connect_timeout=8
    )
    
    if register_vec:
        try:
            register_vector(conn)
        except Exception as e:
            logger.warning(f"Could not register vector type (First Run?): {e}")
    
    return conn

def is_semantically_unique(cursor, vector, title):
    sql = """
    SELECT title, 1 - (embedding <=> %s) as similarity
    FROM news
    WHERE inserted_at > NOW() - INTERVAL '48 hours'
    ORDER BY similarity DESC
    LIMIT 1;
    """
    
    try:
        cursor.execute(sql, (np.array(vector),))
        result = cursor.fetchone()

        if result:
            existing_title, similarity = result
            if similarity >= SIMILARITY_THRESHOLD:
                logger.info(f"🚫 Duplicate (Sim: {similarity:.2f}): '{title[:30]}...'")
                return False 
    except Exception as e:
        raise RuntimeError("Vector query failed, retry the batch") from e

    return True 

# -------------------------------------------------
# READERS
# -------------------------------------------------
def load_json_from_s3(key):
    obj = s3.get_object(Bucket=S3_BUCKET, Key=key)
    return json.loads(obj["Body"].read().decode("utf-8"))

# -------------------------------------------------
# INSERT LOOP
# -------------------------------------------------
def process_and_insert(rows, key):
    if not rows: return
    logger.info(f"Processing {len(rows)} articles...")

     
    conn = get_pg_conn(register_vec=True)
    cur = conn.cursor()

    cur.execute("INSERT INTO loaded_batches(object_key) VALUES (%s) ON CONFLICT DO NOTHING RETURNING object_key", (key,))
    if not cur.fetchone():
        conn.close()
        return
    inserted = 0
    skipped = 0

    for row in rows:
        url = row.get("url")
        title = row.get("title", "") or ""
        summary = row.get("summary", "") or ""
        
        # 1. Exact Check (URL)
        cur.execute("SELECT 1 FROM news WHERE url = %s", (url,))
        if cur.fetchone():
            skipped += 1
            continue 

        # 2. Semantic Check
        text_blob = f"{title} {summary}"
        vector = model.encode(text_blob).tolist()

        if not is_semantically_unique(cur, vector, title):
            skipped += 1
            continue

        # 3. Insert
        sql = """
        INSERT INTO news (
            source, language, category, title, url, summary, full_text,
            image_url, published_date, scraped_at, sentiment, embedding
        )
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (url) DO NOTHING
        """
        cur.execute(sql, (
            row.get("source"),
            row.get("language"),
            row.get("category"),
            title,
            url,
            summary,
            row.get("full_text"),
            row.get("image_url"),
            row.get("published_date"),
            row.get("scraped_at"),
            row.get("sentiment"),
            vector
        ))
        inserted += cur.rowcount

    conn.commit()
    cur.close()
    conn.close()

    logger.info(f"Batch Complete. Inserted: {inserted} | Skipped: {skipped}")

# -------------------------------------------------
# MAIN
# -------------------------------------------------
def run_etl():
    logger.info("Starting Smart ETL...")
    with get_pg_conn(register_vec=False) as db, db.cursor() as cur:
        cur.execute("SELECT object_key FROM loaded_batches")
        loaded = {row[0] for row in cur.fetchall()}
    db.close()
    for language in ("arabic", "english"):
        pages = s3.get_paginator("list_objects_v2").paginate(
            Bucket=S3_BUCKET, Prefix=f"processed/{language}/batches/")
        for page in pages:
            for obj in page.get("Contents", []):
                key = obj["Key"]
                if key not in loaded and key.endswith(".json"):
                    process_and_insert(load_json_from_s3(key)["rows"], key)


if __name__ == "__main__":
    run_etl()
