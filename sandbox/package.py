import tarfile
from pathlib import Path
from stack import template
import json
base=Path(__file__).resolve().parent
(base/"cloud-foundations.json").write_text(json.dumps(template(),indent=2)+"\n")
with tarfile.open(base/"app.tar.gz","w:gz") as tar:
    for p in (base.parent/"Streamlit").rglob("*"):
        if p.suffix in (".py",".txt") and p.is_file():
            tar.add(p,arcname=str(p.relative_to(base.parent)))
    tar.add(base/"feed.py",arcname="feed.py")
with tarfile.open(base/"mokhber-lab.tar.gz","w:gz") as tar:
    for f in ["app.tar.gz","run.py","check.py","smoke.py","edge.py","downloads.py","upgrade.py","recover.py","library_check.py","scores.py","cloud-foundations.json"]:
        tar.add(base/f,arcname="mokhber/"+f)

