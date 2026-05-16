"""
merge_transactions.py (v2)
─────────────────────────────────────────
bank_transactions + card_transactions
→ 중복 제거 → transactions (찐 결제내역)

매핑 로직 (15~16차 회의 확정):
1. 카드: 취소 건 제거
2. 계좌: 취소 건 제거 + 본인 간 이체 제거 (날짜+시간+입출금 금액 일치 쌍)
3. 카드 ↔ 계좌 날짜+시간+금액 일치 → 일치하는 계좌 내역 삭제, 카드(체크) INSERT
4. 남은 카드(신용카드) INSERT
5. 남은 계좌: 입금 중 '캐시백','이자' 포함 → 삭제
6. 나머지 계좌 내역 INSERT (단순 이체, 정산금, @, 모바일페이)
─────────────────────────────────────────
"""

import pymysql
import re
from collections import defaultdict

import config


def get_conn():
    return pymysql.connect(
        host=config.MYSQL_HOST,
        port=config.MYSQL_PORT,
        user=config.MYSQL_USER,
        password=config.MYSQL_PASSWORD,
        db=config.MYSQL_DATABASE,
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
    )


def clean_store_name(name: str) -> str:
    """가맹점명 정규화: 전각공백, +, 특수문자 제거"""
    if not name:
        return ""
    name = name.replace("\u3000", " ")
    name = name.replace("+", " ")
    name = re.sub(r"\s+", " ", name).strip()
    return name


def parse_amount(val) -> int:
    """문자열 금액 → 정수"""
    if not val:
        return 0
    cleaned = re.sub(r"[^\d]", "", str(val))
    return int(cleaned) if cleaned else 0


def merge():
    conn = get_conn()
    cur = conn.cursor()

    # 기존 데이터 초기화 (매번 새로 빌드)
    cur.execute("DELETE FROM transactions")
    conn.commit()

    # ═══════════════════════════════════════
    # 데이터 로드
    # ═══════════════════════════════════════
    cur.execute("SELECT * FROM card_transactions")
    all_card_txs = cur.fetchall()

    cur.execute("SELECT * FROM bank_transactions")
    all_bank_txs = cur.fetchall()

    print(f"📦 원본 데이터: 카드 {len(all_card_txs)}건, 계좌 {len(all_bank_txs)}건")

    # ═══════════════════════════════════════
    # STEP 1: 카드 — 취소 건 제거
    # ═══════════════════════════════════════
    card_txs = [
        tx for tx in all_card_txs
        if tx.get("res_cancel_yn") in ("0", "", None)
    ]
    card_cancelled = len(all_card_txs) - len(card_txs)
    print(f"\n📌 STEP 1: 카드 취소 건 {card_cancelled}건 제거 → {len(card_txs)}건 남음")

    # ═══════════════════════════════════════
    # STEP 2: 계좌 — 취소 건 제거 + 본인 간 이체 제거
    # ═══════════════════════════════════════

    # 2-1. 출금=0, 입금=0인 무의미 건 제거
    bank_txs = []
    for tx in all_bank_txs:
        out_amt = parse_amount(tx.get("res_account_out"))
        in_amt = parse_amount(tx.get("res_account_in"))
        if out_amt == 0 and in_amt == 0:
            continue
        bank_txs.append(tx)

    # 2-2. 본인 간 이체 제거
    #   같은 user_id에서 날짜+시간+금액이 일치하는 입금/출금 쌍 제거
    remove_ids = set()

    # user별로 출금/입금 그룹핑
    user_out_map = defaultdict(list)  # key: (user_id, date, time, amount) → [tx]
    user_in_map = defaultdict(list)

    for tx in bank_txs:
        uid = tx["user_id"]
        date = tx.get("res_account_tr_date", "")
        time = tx.get("res_account_tr_time", "")
        out_amt = parse_amount(tx.get("res_account_out"))
        in_amt = parse_amount(tx.get("res_account_in"))

        if out_amt > 0:
            user_out_map[(uid, date, time, out_amt)].append(tx)
        if in_amt > 0:
            user_in_map[(uid, date, time, in_amt)].append(tx)

    # 출금 키와 입금 키가 일치하면 → 본인 간 이체 → 양쪽 다 제거
    for key, out_list in user_out_map.items():
        if key in user_in_map:
            in_list = user_in_map[key]
            # 쌍으로 제거 (1:1 매칭)
            pairs = min(len(out_list), len(in_list))
            for i in range(pairs):
                remove_ids.add(out_list[i]["id"])
                remove_ids.add(in_list[i]["id"])

    bank_self_transfer = len(remove_ids)
    bank_txs = [tx for tx in bank_txs if tx["id"] not in remove_ids]
    print(f"📌 STEP 2: 계좌 본인 간 이체 {bank_self_transfer}건 제거 → {len(bank_txs)}건 남음")

    # ═══════════════════════════════════════
    # STEP 3: 카드 ↔ 계좌 매칭 (날짜+시간+금액 일치)
    #   체크카드 결제 시 카드+계좌 양쪽에 잡힘 → 계좌 쪽 삭제, 카드 우선
    # ═══════════════════════════════════════

    # 카드 데이터 인덱스: (user_id, date, amount) → [card_tx]
    # 시간은 카드/계좌가 몇 초 차이날 수 있으므로 date+amount로 1차 매칭, 시간은 ±5분 허용
    card_index = defaultdict(list)
    for tx in card_txs:
        uid = tx["user_id"]
        date = tx.get("res_used_date", "")
        amount = parse_amount(tx.get("res_used_amount"))
        card_index[(uid, date, amount)].append(tx)

    matched_bank_ids = set()

    for tx in bank_txs:
        out_amt = parse_amount(tx.get("res_account_out"))
        if out_amt == 0:
            continue

        uid = tx["user_id"]
        date = tx.get("res_account_tr_date", "")
        bank_time = tx.get("res_account_tr_time", "") or "000000"

        key = (uid, date, out_amt)
        if key in card_index:
            # 시간 비교 (±5분 허용, 카드사/은행 시간차 보정)
            for card_tx in card_index[key]:
                card_time = card_tx.get("res_used_time", "") or "000000"
                try:
                    bt = int(bank_time[:4])  # HHMM
                    ct = int(card_time[:4])
                    if abs(bt - ct) <= 5:
                        matched_bank_ids.add(tx["id"])
                        break
                except (ValueError, TypeError):
                    # 시간 파싱 실패 시 날짜+금액만으로 매칭
                    matched_bank_ids.add(tx["id"])
                    break

    bank_txs = [tx for tx in bank_txs if tx["id"] not in matched_bank_ids]
    print(f"📌 STEP 3: 카드↔계좌 중복 {len(matched_bank_ids)}건 제거 → 계좌 {len(bank_txs)}건 남음")

    # ═══════════════════════════════════════
    # STEP 4: 카드 전체 INSERT (체크+신용 모두)
    # ═══════════════════════════════════════
    card_inserted = 0
    for tx in card_txs:
        amount = parse_amount(tx.get("res_used_amount"))
        place = clean_store_name(tx.get("res_member_store_name", ""))
        approval = tx.get("res_approval_no", "")
        if not approval:
            continue

        cur.execute("""
            INSERT INTO transactions
                (user_id, payment_date, payment_time, payment_out, payment_in,
                 payment_place, payment_category, payment_address,
                 source, source_id, approval_no, card_no, organization)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON DUPLICATE KEY UPDATE
                payment_place = VALUES(payment_place),
                payment_category = VALUES(payment_category),
                fetched_at = CURRENT_TIMESTAMP
        """, (
            tx["user_id"],
            tx.get("res_used_date", ""),
            tx.get("res_used_time", ""),
            amount,
            0,
            place,
            tx.get("res_member_store_type", ""),
            tx.get("res_member_store_addr", ""),
            "card",
            tx["id"],
            approval,
            tx.get("res_card_no", ""),
            tx.get("organization", ""),
        ))
        card_inserted += 1

    conn.commit()
    print(f"📌 STEP 4: 카드 {card_inserted}건 INSERT 완료")

    # ═══════════════════════════════════════
    # STEP 5: 남은 계좌 — 입금 중 '캐시백','이자' 포함 → 삭제
    # ═══════════════════════════════════════
    SKIP_KEYWORDS = ["캐시백", "이자"]

    before_count = len(bank_txs)
    filtered_bank_txs = []
    for tx in bank_txs:
        in_amt = parse_amount(tx.get("res_account_in"))
        desc3 = tx.get("res_account_desc3", "") or ""

        # 입금 건에서 캐시백/이자 키워드 포함 → 스킵
        if in_amt > 0:
            if any(kw in desc3 for kw in SKIP_KEYWORDS):
                continue

        filtered_bank_txs.append(tx)

    cashback_removed = before_count - len(filtered_bank_txs)
    bank_txs = filtered_bank_txs
    print(f"📌 STEP 5: 캐시백/이자 {cashback_removed}건 제거 → 계좌 {len(bank_txs)}건 남음")

    # ═══════════════════════════════════════
    # STEP 6: 남은 계좌 내역 INSERT
    # ═══════════════════════════════════════
    bank_inserted = 0
    for tx in bank_txs:
        out_amt = parse_amount(tx.get("res_account_out"))
        in_amt = parse_amount(tx.get("res_account_in"))
        desc3 = clean_store_name(tx.get("res_account_desc3", ""))
        bank_approval_key = f"BK_{tx['id']}"

        cur.execute("""
            INSERT INTO transactions
                (user_id, payment_date, payment_time, payment_out, payment_in,
                 payment_place, payment_category, payment_address,
                 source, source_id, approval_no, card_no, organization)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON DUPLICATE KEY UPDATE
                payment_place = VALUES(payment_place),
                fetched_at = CURRENT_TIMESTAMP
        """, (
            tx["user_id"],
            tx.get("res_account_tr_date", ""),
            tx.get("res_account_tr_time", ""),
            out_amt,
            in_amt,
            desc3,
            None,
            None,
            "bank",
            tx["id"],
            bank_approval_key,
            None,
            tx.get("organization", ""),
        ))
        bank_inserted += 1

    conn.commit()

    print(f"📌 STEP 6: 계좌 {bank_inserted}건 INSERT 완료")

    # ═══════════════════════════════════════
    # 최종 결과
    # ═══════════════════════════════════════
    cur.execute("SELECT COUNT(*) as cnt FROM transactions")
    total = cur.fetchone()["cnt"]

    cur.execute("SELECT COUNT(*) as cnt FROM transactions WHERE source='card'")
    total_card = cur.fetchone()["cnt"]

    cur.execute("SELECT COUNT(*) as cnt FROM transactions WHERE source='bank'")
    total_bank = cur.fetchone()["cnt"]

    print(f"\n{'='*50}")
    print(f"✅ 찐 결제내역 완성! 총 {total}건")
    print(f"   카드: {total_card}건 | 계좌: {total_bank}건")
    print(f"{'='*50}")

    cur.close()
    conn.close()


if __name__ == "__main__":
    merge()