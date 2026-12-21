"""Ask the deployed Streamlit server to render the dashboard via the public ALB."""
import run

# Use the same client protocol as the installed Streamlit release on the EC2 node.
probe = """set -e
cd /opt/news/Streamlit
/opt/venv/bin/python - <<'PY'
import asyncio
from streamlit.proto.BackMsg_pb2 import BackMsg
from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
from websockets.asyncio.client import connect

async def check():
    ws = await connect("ALB_ADDRESS/_stcore/stream", subprotocols=["streamlit"], open_timeout=10)
    request = BackMsg()
    request.rerun_script.query_string = ""
    await ws.send(request.SerializeToString())
    cards = 0
    caption = ""
    while True:
        data = await ws.recv()
        if data is None:
            raise RuntimeError("Connection closed before page finished")
        event = ForwardMsg.FromString(data)
        if event.HasField("script_finished"):
            print("Finished",event.script_finished,caption,"cards",cards)
            if not cards or not caption or event.script_finished != 0:
                raise RuntimeError("Headline render incomplete")
            break
        element = event.delta.new_element
        if element.HasField("exception"):
            raise RuntimeError(element.exception.type)
        body = element.markdown.body
        if 'class="news-title"' in body:
            cards += 1
        if 'Showing ' in body and ' articles' in body:
            caption = body
    await ws.close()

asyncio.run(asyncio.wait_for(check(),timeout=35))
PY"""

if __name__ == "__main__":
    p = run.params(run.stack())
    targets = run.S.client("elbv2").describe_target_health(TargetGroupArn=p["Targets"])
    healthy = [t["Target"]["Id"] for t in targets["TargetHealthDescriptions"]
               if t["TargetHealth"]["State"] == "healthy"]
    if len(healthy) < 2:
        raise SystemExit("Wait until two targets are healthy")
    run.command(healthy[0], probe.replace("ALB_ADDRESS", p["URL"].replace("http://", "ws://")))

