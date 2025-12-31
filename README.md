# Onboarding Buddy

A Slack bot that uses Groq API to help with onboarding.

## Setup

1.  Clone the repository.
2.  Install dependencies:
    ```bash
    pip install -r requirements.txt
    ```
3.  Copy `.env.example` to `.env` and fill in your credentials. Set `SLACK_WELCOME_CHANNEL` to the channel ID where public welcome messages should be posted.
4.  Run the bot:
    ```bash
    python main.py
    ```
