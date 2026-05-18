#!/bin/bash
# Secrets are loaded from .env (not committed to git)
set -a
source /home/admin01/kanasta-email-ai/.env
set +a
echo "--- RUN $(date '+%Y-%m-%d %H:%M:%S') ---" >> /home/admin01/kanasta-email-ai/email_ai.log 2>&1
python3 /home/admin01/kanasta-email-ai/email_ai.py >> /home/admin01/kanasta-email-ai/email_ai.log 2>&1
