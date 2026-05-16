"""
codef_to_mysql.py
─────────────────────────────────────────
CODEF API → MySQL 수집 파이프라인
- 보유 계좌 조회   → bank_accounts
- 계좌 거래내역    → bank_transactions
- 보유 카드 조회   → cards
- 카드 승인내역    → card_transactions
─────────────────────────────────────────
실행: python codef_to_mysql.py
"""
import ssl
import asyncio
import aiohttp
import aiomysql
import base64
import json
import logging
from datetime import datetime
from urllib.parse import unquote

from Crypto.PublicKey import RSA
from Crypto.Cipher import PKCS1_v1_5

import config

# ─── 로깅 설정 ───
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)


# ════════════════════════════════════════
# 1. CODEF 유틸리티
# ════════════════════════════════════════

def encrypt_rsa(plain_text: str) -> str:
    """RSA 공개키로 비밀번호 암호화"""
    pub_key_bytes = base64.b64decode(config.CODEF_PUBLIC_KEY)
    pub_key = RSA.import_key(pub_key_bytes)
    cipher = PKCS1_v1_5.new(pub_key)
    encrypted = cipher.encrypt(plain_text.encode("utf-8"))
    return base64.b64encode(encrypted).decode("utf-8")


async def get_access_token(session: aiohttp.ClientSession) -> str:
    """OAuth 토큰 발급"""
    credentials = base64.b64encode(
        f"{config.CODEF_CLIENT_ID}:{config.CODEF_CLIENT_SECRET}".encode()
    ).decode()

    async with session.post(
        config.CODEF_TOKEN_URL,
        headers={
            "Authorization": f"Basic {credentials}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        data={"grant_type": "client_credentials", "scope": "read"},
    ) as res:
        data = await res.json()
        return data["access_token"]


async def codef_request(
    session: aiohttp.ClientSession,
    token: str,
    endpoint: str,
    payload: dict,
) -> dict | None:
    """CODEF API 공통 호출 + URL 디코딩 + 에러 핸들링"""
    url = f"{config.CODEF_BASE_URL}{endpoint}"
    async with session.post(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        json=payload,
    ) as res:
        raw = await res.text()
        decoded = unquote(raw)
        data = json.loads(decoded)

        code = data.get("result", {}).get("code", "")
        msg = data.get("result", {}).get("message", "")

        if code != "CF-00000":
            log.error(f"API 실패 [{code}] {msg} | endpoint={endpoint}")
            return None

        return data.get("data", {})


# ════════════════════════════════════════
# 2. Connected ID 생성
# ════════════════════════════════════════

async def create_connected_id(
    session: aiohttp.ClientSession,
    token: str,
    acct: dict,
) -> str | None:
    """계정 등록 → connectedId 반환 (loginType 자동 판별: 1 시도 → 실패 시 0 재시도)"""
    for login_type in ["1", "0"]:
        payload = {
            "accountList": [
                {
                    "countryCode": "KR",
                    "businessType": acct["business_type"],
                    "clientType": "P",
                    "organization": acct["organization"],
                    "loginType": login_type,
                    "id": acct["login_id"],
                    "password": encrypt_rsa(acct["login_pw"]),
                }
            ]
        }
        data = await codef_request(session, token, "/v1/account/create", payload)
        if data:
            cid = data.get("connectedId")
            log.info(f"✅ Connected ID 발급 (loginType={login_type}): {acct['organization']} → {cid[:20]}...")
            return cid
        # 첫 시도 실패 시 다른 loginType으로 재시도
        if login_type == "1":
            log.info(f"🔄 loginType=1 실패, loginType=0으로 재시도: {acct['organization']}")
            continue
        else:
            log.error(f"❌ loginType 0, 1 모두 실패: {acct['organization']}")
    return None

# ════════════════════════════════════════
# 3. 은행 API (보유계좌 + 거래내역)
# ════════════════════════════════════════

async def fetch_bank_accounts(session, token, connected_id, org_code):
    """보유 계좌 목록 조회"""
    payload = {
        "organization": org_code,
        "connectedId": connected_id,
    }
    data = await codef_request(
        session, token, "/v1/kr/bank/p/account/account-list", payload
    )
    if data:
        # 우리은행 등은 resDepositTrust 키로 내려옴
        accounts = (
            data.get("resAccountList")
            or data.get("resBankAccountList")
            or data.get("resDepositTrust")
            or []
        )
        if isinstance(data, list):
            accounts = data
        log.info(f"📋 보유 계좌 {len(accounts)}개 조회됨")
        return accounts, data
    return [], {}


async def fetch_bank_transactions(session, token, connected_id, org_code, account_num):
    """수시입출 거래내역 조회"""
    payload = {
        "organization": org_code,
        "connectedId": connected_id,
        "account": account_num,
        "startDate": config.START_DATE,
        "endDate": config.END_DATE,
        "orderBy": "0",
        "inquiryType": "1",
    }
    data = await codef_request(
        session, token, "/v1/kr/bank/p/account/transaction-list", payload
    )
    if data:
        txs = data.get("resTrHistoryList", [])
        log.info(f"💳 계좌 {account_num} 거래 {len(txs)}건 조회됨")
        return txs, data
    return [], {}


# ════════════════════════════════════════
# 4. 카드 API (보유카드 + 승인내역)
# ════════════════════════════════════════

async def fetch_card_list(session, token, connected_id, org_code):
    """보유 카드 목록 조회"""
    payload = {
        "organization": org_code,
        "connectedId": connected_id,
        "inquiryType": "0",
    }
    data = await codef_request(
        session, token, "/v1/kr/card/p/account/card-list", payload
    )
    if data:
        if isinstance(data, list):
            cards = data
        else:
            cards = data.get("resCardList", data.get("resList", []))
        log.info(f"💳 보유 카드 {len(cards)}장 조회됨")
        return cards
    return []


async def fetch_card_approval_list(session, token, connected_id, org_code, card_no=""):
    """카드 승인내역 조회"""
    payload = {
        "organization": org_code,
        "connectedId": connected_id,
        "startDate": config.START_DATE,
        "endDate": config.END_DATE,
        "orderBy": "0",
        "inquiryType": "1",
        "memberStoreInfoType": "1",
    }
    if card_no:
        payload["cardNo"] = card_no

    data = await codef_request(
        session, token, "/v1/kr/card/p/account/approval-list", payload
    )
    if data:
        if isinstance(data, list):
            txs = data
        else:
            txs = data.get("resApprovalList", data.get("resList", []))
        log.info(f"🧾 카드 승인내역 {len(txs)}건 조회됨")
        return txs
    return []


# ════════════════════════════════════════
# 5. MySQL 저장
# ════════════════════════════════════════

async def get_pool():
    """MySQL 커넥션 풀 생성"""
    return await aiomysql.create_pool(
        host=config.MYSQL_HOST,
        port=config.MYSQL_PORT,
        user=config.MYSQL_USER,
        password=config.MYSQL_PASSWORD,
        db=config.MYSQL_DATABASE,
        charset="utf8mb4",
        autocommit=True,
        minsize=1,
        maxsize=5,
    )


async def save_bank_accounts(pool, user_id, org_code, connected_id, accounts, raw_data):
    """보유 계좌 → bank_accounts 테이블 UPSERT"""
    sql = """
        INSERT INTO bank_accounts
            (user_id, organization, connected_id, res_account, res_account_display,
             res_account_name, res_account_balance, res_account_deposit,
             res_account_currency, res_account_start_date, res_last_tran_date)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON DUPLICATE KEY UPDATE
            connected_id = VALUES(connected_id),
            res_account_display = VALUES(res_account_display),
            res_account_name = VALUES(res_account_name),
            res_account_balance = VALUES(res_account_balance),
            res_account_deposit = VALUES(res_account_deposit),
            res_account_currency = VALUES(res_account_currency),
            res_account_start_date = VALUES(res_account_start_date),
            res_last_tran_date = VALUES(res_last_tran_date),
            fetched_at = CURRENT_TIMESTAMP
    """
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            count = 0
            for a in accounts:
                await cur.execute(sql, (
                    user_id, org_code, connected_id,
                    a.get("resAccount", ""),
                    a.get("resAccountDisplay", ""),
                    a.get("resAccountName", ""),
                    a.get("resAccountBalance", ""),
                    a.get("resAccountDeposit", ""),
                    a.get("resAccountCurrency", ""),
                    a.get("resAccountStartDate", ""),
                    a.get("resLastTranDate", ""),
                ))
                count += 1
            log.info(f"💾 bank_accounts {count}건 저장 완료")


async def save_bank_transactions(pool, user_id, org_code, account_num, txs):
    """계좌 거래내역 → bank_transactions 테이블 UPSERT"""
    sql = """
        INSERT INTO bank_transactions
            (user_id, organization, account, res_account_tr_date, res_account_tr_time,
             res_account_out, res_account_in, res_account_desc1, res_account_desc2,
             res_account_desc3, res_account_desc4, res_after_tran_balance)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON DUPLICATE KEY UPDATE
            res_account_desc1 = VALUES(res_account_desc1),
            res_account_desc2 = VALUES(res_account_desc2),
            res_account_desc3 = VALUES(res_account_desc3),
            res_account_desc4 = VALUES(res_account_desc4),
            res_after_tran_balance = VALUES(res_after_tran_balance),
            fetched_at = CURRENT_TIMESTAMP
    """
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            count = 0
            for tx in txs:
                await cur.execute(sql, (
                    user_id, org_code, account_num,
                    tx.get("resAccountTrDate", ""),
                    tx.get("resAccountTrTime", ""),
                    tx.get("resAccountOut", ""),
                    tx.get("resAccountIn", ""),
                    tx.get("resAccountDesc1", ""),
                    tx.get("resAccountDesc2", ""),
                    tx.get("resAccountDesc3", ""),
                    tx.get("resAccountDesc4", ""),
                    tx.get("resAfterTranBalance", ""),
                ))
                count += 1
            log.info(f"💾 bank_transactions {count}건 저장 완료 (계좌: {account_num})")


async def save_cards(pool, user_id, org_code, connected_id, cards_list):
    """보유 카드 → cards 테이블 UPSERT"""
    sql = """
        INSERT INTO cards
            (user_id, organization, connected_id, res_card_no, res_card_name,
             res_card_type, res_sleep_yn, res_traffic_yn, res_image_link, res_state)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON DUPLICATE KEY UPDATE
            connected_id = VALUES(connected_id),
            res_card_name = VALUES(res_card_name),
            res_card_type = VALUES(res_card_type),
            res_sleep_yn = VALUES(res_sleep_yn),
            res_traffic_yn = VALUES(res_traffic_yn),
            res_image_link = VALUES(res_image_link),
            res_state = VALUES(res_state),
            fetched_at = CURRENT_TIMESTAMP
    """
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            count = 0
            for c in cards_list:
                await cur.execute(sql, (
                    user_id, org_code, connected_id,
                    c.get("resCardNo", ""),
                    c.get("resCardName", ""),
                    c.get("resCardType", ""),
                    c.get("resSleepYN", ""),
                    c.get("resTrafficYN", ""),
                    c.get("resImageLink", ""),
                    c.get("resState", ""),
                ))
                count += 1
            log.info(f"💾 cards {count}건 저장 완료")


async def save_card_transactions(pool, user_id, org_code, txs):
    """카드 승인내역 → card_transactions 테이블 UPSERT"""
    sql = """
        INSERT INTO card_transactions
            (user_id, organization, res_used_date, res_used_time, res_card_no,
             res_card_no1, res_card_name, res_member_store_name, res_used_amount,
             res_payment_type, res_installment_month, res_approval_no,
             res_payment_due_date, res_home_foreign_type,
             res_member_store_corp_no, res_member_store_type,
             res_member_store_addr, res_member_store_no,
             res_cancel_yn, res_cancel_amount, res_krw_amt, res_account_currency)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON DUPLICATE KEY UPDATE
            res_card_name = VALUES(res_card_name),
            res_member_store_name = VALUES(res_member_store_name),
            res_used_amount = VALUES(res_used_amount),
            res_member_store_corp_no = VALUES(res_member_store_corp_no),
            res_member_store_type = VALUES(res_member_store_type),
            res_member_store_addr = VALUES(res_member_store_addr),
            res_member_store_no = VALUES(res_member_store_no),
            res_cancel_yn = VALUES(res_cancel_yn),
            fetched_at = CURRENT_TIMESTAMP
    """
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            count = 0
            for tx in txs:
                # 승인번호가 없으면 스킵 (중복 제거 키이므로)
                approval_no = tx.get("resApprovalNo", "")
                if not approval_no:
                    continue
                await cur.execute(sql, (
                    user_id, org_code,
                    tx.get("resUsedDate", ""),
                    tx.get("resUsedTime", ""),
                    tx.get("resCardNo", ""),
                    tx.get("resCardNo1", ""),
                    tx.get("resCardName", ""),
                    tx.get("resMemberStoreName", ""),
                    tx.get("resUsedAmount", ""),
                    tx.get("resPaymentType", ""),
                    tx.get("resInstallmentMonth", ""),
                    approval_no,
                    tx.get("resPaymentDueDate", ""),
                    tx.get("resHomeForeignType", ""),
                    tx.get("resMemberStoreCorpNo", ""),
                    tx.get("resMemberStoreType", ""),
                    tx.get("resMemberStoreAddr", ""),
                    tx.get("resMemberStoreNo", ""),
                    tx.get("resCancelYN", ""),
                    tx.get("resCancelAmount", ""),
                    tx.get("resKRWAmt", ""),
                    tx.get("resAccountCurrency", ""),
                ))
                count += 1
            log.info(f"💾 card_transactions {count}건 저장 완료")


# ════════════════════════════════════════
# 6. 메인 파이프라인
# ════════════════════════════════════════

async def process_bank_account(session, token, pool, acct):
    """은행 계정 하나를 처리: connected ID → 보유계좌 → 거래내역"""
    user_id = acct["user_id"]
    org_code = acct["organization"]

    cid = await create_connected_id(session, token, acct)
    if not cid:
        return

    # 보유 계좌 조회 + 저장
    accounts, raw = await fetch_bank_accounts(session, token, cid, org_code)
    if accounts:
        await save_bank_accounts(pool, user_id, org_code, cid, accounts, raw)

    # 거래내역 조회 + 저장 (설정된 계좌번호 OR 보유계좌 전체)
    account_nums = acct.get("accounts", [])
    if not account_nums and accounts:
        account_nums = [a.get("resAccount", "") for a in accounts if a.get("resAccount")]

    for acc_num in account_nums:
        txs, _ = await fetch_bank_transactions(session, token, cid, org_code, acc_num)
        if txs:
            await save_bank_transactions(pool, user_id, org_code, acc_num, txs)


async def process_card_account(session, token, pool, acct):
    """카드사 계정 하나를 처리: connected ID → 보유카드 → 승인내역"""
    user_id = acct["user_id"]
    org_code = acct["organization"]

    cid = await create_connected_id(session, token, acct)
    if not cid:
        return

    # 보유 카드 조회 + 저장
    cards_list = await fetch_card_list(session, token, cid, org_code)
    if cards_list:
        await save_cards(pool, user_id, org_code, cid, cards_list)

    # 승인내역 조회 + 저장
    txs = await fetch_card_approval_list(session, token, cid, org_code)
    if txs:
        await save_card_transactions(pool, user_id, org_code, txs)


async def main():
    log.info("=" * 60)
    log.info("🚀 CODEF → MySQL 수집 파이프라인 시작")
    log.info("=" * 60)

    pool = await get_pool()
    log.info("✅ MySQL 연결 완료")
    ssl_ctx = ssl.create_default_context()
    ssl_ctx.check_hostname = False
    ssl_ctx.verify_mode = ssl.CERT_NONE
    connector = aiohttp.TCPConnector(ssl=ssl_ctx)
    async with aiohttp.ClientSession(connector=connector) as session:
        token = await get_access_token(session)
        log.info("🔑 CODEF 토큰 발급 완료")

        for acct in config.ACCOUNTS:
            biz = acct["business_type"]
            org = acct["organization"]
            log.info(f"\n{'─'*40}")
            log.info(f"📡 처리 중: {biz} / 기관코드={org}")
            log.info(f"{'─'*40}")

            try:
                if biz == "BK":
                    await process_bank_account(session, token, pool, acct)
                elif biz == "CD":
                    await process_card_account(session, token, pool, acct)
                else:
                    log.warning(f"⚠️ 알 수 없는 business_type: {biz}")
            except Exception as e:
                log.error(f"❌ 처리 중 오류: {e}", exc_info=True)

    pool.close()
    await pool.wait_closed()

    log.info("\n" + "=" * 60)
    log.info("✅ 전체 수집 완료!")
    log.info("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
