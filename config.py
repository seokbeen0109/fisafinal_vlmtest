import os
from dotenv import load_dotenv

load_dotenv()

# ── CODEF API ──
CODEF_CLIENT_ID     = os.getenv("CODEF_CLIENT_ID")
CODEF_CLIENT_SECRET = os.getenv("CODEF_CLIENT_SECRET")
CODEF_PUBLIC_KEY    = os.getenv("CODEF_PUBLIC_KEY")
CODEF_BASE_URL      = "https://development.codef.io"
CODEF_TOKEN_URL     = "https://oauth.codef.io/oauth/token"

# ── MySQL ──
MYSQL_HOST     = os.getenv("MYSQL_HOST", "127.0.0.1")
MYSQL_PORT     = int(os.getenv("MYSQL_PORT", "3306"))
MYSQL_USER     = os.getenv("MYSQL_USER", "root")
MYSQL_PASSWORD = os.getenv("MYSQL_PASSWORD", "")
MYSQL_DATABASE = "wonpick"

# ── 계정 목록 (.env에서 ACCOUNT_N 파싱) ──
def _load_accounts():
    accounts = []
    for i in range(1, 100):
        raw = os.getenv(f"ACCOUNT_{i}")
        if not raw:
            break
        parts = raw.split(",")
        if len(parts) != 5:
            print(f"⚠️ ACCOUNT_{i} 형식 오류 (5개 필드 필요): {raw}")
            continue
        user_id, biz_type, org, login_id, login_pw = parts
        accounts.append({
            "user_id": user_id.strip(),
            "business_type": biz_type.strip(),
            "organization": org.strip(),
            "login_id": login_id.strip(),
            "login_pw": login_pw.strip(),
            "accounts": [],
        })
    return accounts

ACCOUNTS = _load_accounts()

# ── 조회 기간 ──
START_DATE = "20260501"
END_DATE   = "20260515"