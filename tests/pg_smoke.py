"""Isolated Docker test. Requires the locally built mokhber-web:local image."""
import subprocess
import uuid
import time
import secrets

tag="mokhber-check-"+uuid.uuid4().hex[:10]
password=secrets.token_hex(16)
def docker(*args):
    subprocess.run(["docker",*args],check=True)

if __name__=="__main__":
    docker("network","create","--internal",tag)
    try:
        docker("run","-d","--rm","--network",tag,"--name",tag,
               "-e","POSTGRES_USER=dbadmin","-e","POSTGRES_DB=mokhber","-e","POSTGRES_PASSWORD="+password,
               "--entrypoint","bash","pgvector/pgvector:pg17","-ec",
               "openssl req -x509 -nodes -newkey rsa:2048 -keyout /tmp/db.key -out /tmp/db.crt "
               "-subj /CN=test -days 1 2>/dev/null && chown postgres /tmp/db.key && chmod 600 /tmp/db.key && "
               "exec docker-entrypoint.sh postgres -c ssl=on -c ssl_cert_file=/tmp/db.crt -c ssl_key_file=/tmp/db.key")
        for _ in range(60):
            if subprocess.run(["docker","exec",tag,"pg_isready","-h","127.0.0.1","-U","dbadmin","-d","mokhber"],
                              stdout=subprocess.DEVNULL).returncode==0:
                break
            time.sleep(1)
        else:
            docker("logs",tag)
            raise RuntimeError("Database did not start")
        def app(*cmd):
            docker("run","--rm","--network",tag,"-e","RDS_HOST="+tag,"-e","RDS_DB=mokhber","-e","RDS_USER=reader",
                   "-e","RDS_PASSWORD="+password,"-e","WRITER_PASSWORD="+password,"-e","READER_PASSWORD="+password,
                   "-e","PUBLIC_ORIGIN=https://test.example","mokhber-web:local","python",*cmd)
        app("migrate.py")
        app("migrate.py")
        app("-c", """from streamlit.testing.v1 import AppTest
a=AppTest.from_file('app.py').run(timeout=45)
assert not a.exception and not a.error
print("Empty database test passed")""")
        docker("exec",tag,"psql","-v","ON_ERROR_STOP=1","-U","dbadmin","-d","mokhber","-c",
               """SET ROLE writer;
               INSERT INTO news (title,url,source,language,summary,category,sentiment,published_date,scraped_at)
               SELECT 'Report '||i,'https://example.org/'||i,'BBC','english','Sample news','World','Neutral',now()::text,now()::text
               FROM generate_series(1,4) i ON CONFLICT (url) DO NOTHING;""")
        app("-c", """from streamlit.testing.v1 import AppTest
a=AppTest.from_file('app.py').run(timeout=45)
print(a.exception,a.error)
assert not a.exception and not a.error and len(a.tabs)>=3
print("Database and dashboard smoke test passed")""")
    finally:
        subprocess.run(["docker","stop",tag],check=False)
        docker("network","rm",tag)

