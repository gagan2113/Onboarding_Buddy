import os
from dotenv import load_dotenv

load_dotenv()

SLACK_BOT_TOKEN = os.environ.get("SLACK_BOT_TOKEN")
SLACK_APP_TOKEN = os.environ.get("SLACK_APP_TOKEN")
SLACK_WELCOME_CHANNEL = os.environ.get("SLACK_WELCOME_CHANNEL")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY")

_DECOMMISSIONED_MODEL_MAP = {
	"llama3-8b-8192": "llama-3.1-8b-instant",
}

_raw_model = os.environ.get("GROQ_MODEL", "llama-3.1-8b-instant")
GROQ_MODEL = _DECOMMISSIONED_MODEL_MAP.get(_raw_model, _raw_model)
