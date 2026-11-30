import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests

BASE_DIR = Path(__file__).resolve().parent
ACCOUNTS_DIR = BASE_DIR / "accounts"
DOMEN = os.getenv("CATPLAY_DOMEN", "catplay.org")
HOME_URL = f"https://{DOMEN}/"
CLAIM_URL = f"https://{DOMEN}/api/rewards/claim"
AUTH_COOKIE = "__Secure-better-auth.session_token"
LOGIN_TIMEOUT = int(os.getenv("ACCOUNT_MANAGER_TIMEOUT", "600"))
CLAIM_TIMEOUT = (5, 15)

