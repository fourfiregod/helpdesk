"""
快捷启动入口

python server.py          → http://localhost:8000
python server.py --port 9000
"""
import sys
from src.api.server import start

if __name__ == "__main__":
    port = 8000
    if "--port" in sys.argv:
        idx = sys.argv.index("--port")
        if idx + 1 < len(sys.argv):
            port = int(sys.argv[idx + 1])
    start(port=port)
