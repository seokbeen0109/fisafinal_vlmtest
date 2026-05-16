-- ================================================
-- WON Pick: 전체 DB 스키마 (7개 테이블)
-- 실행: mysql -u root < setup.sql
-- ================================================

CREATE DATABASE IF NOT EXISTS wonpick
  DEFAULT CHARACTER SET utf8mb4
  DEFAULT COLLATE utf8mb4_unicode_ci;

USE wonpick;

-- ─────────────────────────────────────────
-- 1. 보유 계좌 (bank_accounts)
-- ─────────────────────────────────────────
CREATE TABLE IF NOT EXISTS bank_accounts (
    id                  BIGINT AUTO_INCREMENT PRIMARY KEY,
    user_id             VARCHAR(50)   NOT NULL DEFAULT 'default_user',
    organization        VARCHAR(10)   NOT NULL COMMENT '기관코드 (0020=우리, 0088=신한 등)',
    connected_id        VARCHAR(100)  NOT NULL,
    res_account         VARCHAR(50)   NOT NULL COMMENT '계좌번호 (순수숫자)',
    res_account_display VARCHAR(50)   NULL     COMMENT '계좌번호 (표시용, 하이픈 포함)',
    res_account_name    VARCHAR(100)  NULL     COMMENT '상품명 (계좌종류)',
    res_account_balance VARCHAR(20)   NULL     COMMENT '현재잔액',
    res_account_deposit VARCHAR(10)   NULL     COMMENT '예금구분 (11:수시입출, 12:정기 등)',
    res_account_currency VARCHAR(10)  NULL     COMMENT '통화코드',
    res_account_start_date VARCHAR(20) NULL    COMMENT '신규일',
    res_last_tran_date  VARCHAR(20)   NULL     COMMENT '최종거래일',
    fetched_at          DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_account (user_id, organization, res_account)
) ENGINE=InnoDB;

-- ─────────────────────────────────────────
-- 2. 계좌 거래내역 (bank_transactions)
-- ─────────────────────────────────────────
CREATE TABLE IF NOT EXISTS bank_transactions (
    id                      BIGINT AUTO_INCREMENT PRIMARY KEY,
    user_id                 VARCHAR(50)   NOT NULL DEFAULT 'default_user',
    organization            VARCHAR(10)   NOT NULL,
    account                 VARCHAR(50)   NOT NULL COMMENT '계좌번호',
    res_account_tr_date     VARCHAR(8)    NOT NULL COMMENT '거래일자 YYYYMMDD',
    res_account_tr_time     VARCHAR(6)    NULL     COMMENT '거래시간 HHMMSS',
    res_account_out         VARCHAR(20)   NULL     COMMENT '출금액',
    res_account_in          VARCHAR(20)   NULL     COMMENT '입금액',
    res_account_desc1       VARCHAR(200)  NULL     COMMENT '적요1',
    res_account_desc2       VARCHAR(200)  NULL     COMMENT '거래수단/유형',
    res_account_desc3       VARCHAR(200)  NULL     COMMENT '거래상대방 (가맹점명)',
    res_account_desc4       VARCHAR(200)  NULL     COMMENT '거래채널/지점',
    res_after_tran_balance  VARCHAR(20)   NULL     COMMENT '거래후잔액',
    fetched_at              DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_bank_tx (user_id, organization, account, res_account_tr_date, res_account_tr_time, res_account_out, res_account_in)
) ENGINE=InnoDB;

-- ─────────────────────────────────────────
-- 3. 보유 카드 (cards)
-- ─────────────────────────────────────────
CREATE TABLE IF NOT EXISTS cards (
    id                BIGINT AUTO_INCREMENT PRIMARY KEY,
    user_id           VARCHAR(50)   NOT NULL DEFAULT 'default_user',
    organization      VARCHAR(10)   NOT NULL COMMENT '카드사 기관코드',
    connected_id      VARCHAR(100)  NOT NULL,
    res_card_no       VARCHAR(50)   NOT NULL COMMENT '카드번호 (마스킹)',
    res_card_name     VARCHAR(200)  NULL     COMMENT '카드명',
    res_card_type     VARCHAR(50)   NULL     COMMENT '카드구분 (본인/체크/신용 등)',
    res_sleep_yn      VARCHAR(5)    NULL     COMMENT '휴면카드여부 Y/N',
    res_traffic_yn    VARCHAR(50)   NULL     COMMENT '교통카드여부',
    res_image_link    VARCHAR(500)  NULL     COMMENT '카드이미지링크',
    res_state         VARCHAR(50)   NULL     COMMENT '카드상태',
    fetched_at        DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_card (user_id, organization, res_card_no)
) ENGINE=InnoDB;

-- ─────────────────────────────────────────
-- 4. 카드 승인내역 (card_transactions)
-- ─────────────────────────────────────────
CREATE TABLE IF NOT EXISTS card_transactions (
    id                        BIGINT AUTO_INCREMENT PRIMARY KEY,
    user_id                   VARCHAR(50)   NOT NULL DEFAULT 'default_user',
    organization              VARCHAR(10)   NOT NULL,
    res_used_date             VARCHAR(8)    NOT NULL COMMENT '사용일자 YYYYMMDD',
    res_used_time             VARCHAR(6)    NULL     COMMENT '사용시간 HHMMSS',
    res_card_no               VARCHAR(50)   NOT NULL COMMENT '카드번호 (마스킹)',
    res_card_no1              VARCHAR(50)   NULL     COMMENT '카드번호1 (매출전표)',
    res_card_name             VARCHAR(200)  NULL     COMMENT '카드명',
    res_member_store_name     VARCHAR(200)  NULL     COMMENT '가맹점명',
    res_used_amount           VARCHAR(20)   NULL     COMMENT '이용금액',
    res_payment_type          VARCHAR(5)    NULL     COMMENT '결제방법 1:일시불 2:할부 3:그외',
    res_installment_month     VARCHAR(5)    NULL     COMMENT '할부개월',
    res_approval_no           VARCHAR(50)   NOT NULL COMMENT '승인번호',
    res_payment_due_date      VARCHAR(20)   NULL     COMMENT '결제예정일',
    res_home_foreign_type     VARCHAR(5)    NULL     COMMENT '국내/외 1:국내 2:해외',
    res_member_store_corp_no  VARCHAR(50)   NULL     COMMENT '가맹점 사업자번호',
    res_member_store_type     VARCHAR(100)  NULL     COMMENT '가맹점 업종',
    res_member_store_addr     VARCHAR(500)  NULL     COMMENT '가맹점 주소',
    res_member_store_no       VARCHAR(50)   NULL     COMMENT '가맹점번호',
    res_cancel_yn             VARCHAR(5)    NULL     COMMENT '취소여부 0:정상 1:취소 2:부분취소 3:거절',
    res_cancel_amount         VARCHAR(20)   NULL     COMMENT '취소금액',
    res_krw_amt               VARCHAR(20)   NULL     COMMENT '원화금액',
    res_account_currency      VARCHAR(10)   NULL     COMMENT '통화코드',
    fetched_at                DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_card_tx (user_id, organization, res_used_date, res_approval_no, res_card_no)
) ENGINE=InnoDB;

-- ─────────────────────────────────────────
-- 5. 찐 결제내역 (transactions)
-- ─────────────────────────────────────────
CREATE TABLE IF NOT EXISTS transactions (
    id                    BIGINT AUTO_INCREMENT PRIMARY KEY,
    user_id               VARCHAR(50)   NOT NULL,
    payment_date          VARCHAR(8)    NOT NULL COMMENT '결제일 YYYYMMDD',
    payment_time          VARCHAR(6)    NULL     COMMENT '결제시간 HHMMSS',
    payment_out           BIGINT        NULL     COMMENT '출금액 (원)',
    payment_in            BIGINT        NULL     COMMENT '입금액 (원)',
    payment_place         VARCHAR(200)  NULL     COMMENT '결제처 (가맹점명)',
    payment_category      VARCHAR(100)  NULL     COMMENT '소비카테고리 (카드 업종)',
    payment_address       VARCHAR(500)  NULL     COMMENT '가맹점 주소',
    source                VARCHAR(10)   NOT NULL COMMENT 'card / bank',
    source_id             BIGINT        NULL     COMMENT '원본 테이블 PK',
    approval_no           VARCHAR(50)   NULL     COMMENT '카드 승인번호 / 계좌 BK_{id}',
    card_no               VARCHAR(50)   NULL     COMMENT '카드번호',
    organization          VARCHAR(10)   NULL     COMMENT '기관코드',
    fetched_at            DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_tx_card (user_id, approval_no, card_no),
    INDEX idx_tx_date (user_id, payment_date)
) ENGINE=InnoDB;

-- ─────────────────────────────────────────
-- 6. VLM 사진 분석 결과 (photo_vlm_results)
-- ─────────────────────────────────────────
CREATE TABLE IF NOT EXISTS photo_vlm_results (
    id                BIGINT AUTO_INCREMENT PRIMARY KEY,
    user_id           VARCHAR(50)   NOT NULL,
    file_name         VARCHAR(500)  NOT NULL,
    taken_at_date     VARCHAR(8)    NULL     COMMENT '촬영일 YYYYMMDD',
    taken_at_time     VARCHAR(6)    NULL     COMMENT '촬영시간 HHMMSS',
    latitude          DOUBLE        NULL,
    longitude         DOUBLE        NULL,
    address           VARCHAR(500)  NULL     COMMENT '역지오코딩 주소',
    category          VARCHAR(100)  NULL     COMMENT 'VLM 추출 카테고리',
    item_name         VARCHAR(200)  NULL     COMMENT 'VLM 추출 품목명',
    price_estimate    BIGINT        NULL     COMMENT 'VLM 추정 가격',
    location_type     VARCHAR(100)  NULL     COMMENT '장소 유형',
    store_name        VARCHAR(200)  NULL     COMMENT 'VLM 추출 가게명',
    description       TEXT          NULL     COMMENT '사진 한 줄 설명',
    confidence        VARCHAR(10)   NULL     COMMENT 'high/medium/low',
    created_at        DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_photo (user_id, file_name)
) ENGINE=InnoDB;

-- ─────────────────────────────────────────
-- 7. 사진 ↔ 결제내역 매핑 (photo_transaction_mapping)
-- ─────────────────────────────────────────
CREATE TABLE IF NOT EXISTS photo_transaction_mapping (
    id                BIGINT AUTO_INCREMENT PRIMARY KEY,
    user_id           VARCHAR(50)   NOT NULL,
    photo_id          BIGINT        NOT NULL COMMENT 'photo_vlm_results.id',
    transaction_id    BIGINT        NULL     COMMENT 'transactions.id (NULL이면 미매핑)',
    match_score       DECIMAL(5,2)  NULL     COMMENT '매핑 신뢰도 점수 (0~100)',
    match_reason      VARCHAR(200)  NULL     COMMENT '매핑 근거',
    created_at        DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_mapping (photo_id),
    INDEX idx_tx (transaction_id)
) ENGINE=InnoDB;