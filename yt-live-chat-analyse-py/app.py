"""Flask 启动入口。

    python app.py
或  flask --app app run --port 80
"""

import config
from yt_live_chat_analyse import create_app

app = create_app()

if __name__ == "__main__":
    app.run(host=config.HOST, port=config.PORT, debug=config.DEBUG, threaded=True)
