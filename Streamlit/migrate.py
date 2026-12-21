"""Run once per environment before starting the service. Never expose the master secret to web tasks."""
import os
import psycopg2
from psycopg2 import sql

if __name__ == "__main__":
    db = psycopg2.connect(host=os.environ["RDS_HOST"], dbname="mokhber", user="dbadmin",
                          password=os.environ["RDS_PASSWORD"], sslmode="require")
    with db, db.cursor() as cur:
        cur.execute("""
            CREATE EXTENSION IF NOT EXISTS vector;
            CREATE TABLE IF NOT EXISTS news (
              id serial primary key, source text, language text, category text, title text,
              url text not null unique, summary text, full_text text, image_url text,
              published_date text, scraped_at text, sentiment text, embedding vector(384),
              inserted_at timestamp default now());
            CREATE INDEX IF NOT EXISTS news_embedding_idx ON news USING hnsw (embedding vector_cosine_ops);
            CREATE TABLE IF NOT EXISTS loaded_batches (object_key text PRIMARY KEY, loaded_at timestamptz default now());
            REVOKE CREATE ON SCHEMA public FROM PUBLIC;
        """)
        for name in ("reader","writer"):
            cur.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (name,))
            if not cur.fetchone():
                cur.execute(sql.SQL("CREATE ROLE {} LOGIN").format(sql.Identifier(name)))
            cur.execute(sql.SQL("ALTER ROLE {} PASSWORD %s").format(sql.Identifier(name)),
                        (os.environ[name.upper()+"_PASSWORD"],))
        cur.execute("""
            GRANT SELECT (id, source, language, category, title, url, summary, image_url,
                published_date, scraped_at, sentiment, embedding) ON news TO reader;
            GRANT SELECT,INSERT ON news,loaded_batches TO writer;
            GRANT USAGE ON SEQUENCE news_id_seq TO writer;
        """)
    db.close()
