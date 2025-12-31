from app.config import SLACK_APP_TOKEN
from app.slack_app import app as slack_bolt_app
from slack_bolt.adapter.socket_mode import SocketModeHandler
import app.handlers # Import handlers to register them

if __name__ == "__main__":
    SocketModeHandler(slack_bolt_app, SLACK_APP_TOKEN).start()
