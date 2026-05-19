# 데이터 수집 파이프라인

CODEF API로 은행/카드 실 거래 데이터를 수집하여 MySQL에 저장하고,
Gemini VLM으로 사진을 분석하여 결제내역과 매핑하는 파이프라인입니다.

## 환경 설정

### 1. MySQL 설치 및 DB 생성

```bash
brew install mysql
brew services start mysql
mysql -u root < setup.sql
```

### 2. Python 의존성

```bash
pip3 install -r requirements.txt
```

### 3. .env 파일 생성

`.env.example`을 복사하여 `.env`를 만들고 본인 정보를 입력하세요.

```bash
cp .env.example .env
```

## 실행 방법

```bash
# 1. CODEF 데이터 수집 (보유계좌/카드 + 거래내역)
python3 codef_to_mysql.py

# 2. 찐 결제내역 생성 (카드+계좌 중복 제거 통합)
python3 merge_transactions.py

# 3. VLM 사진 분석 + 결제내역 매핑
python3 vlm_mapper.py ./photos/ user_id
```

## 파일 구조

| 파일 | 설명 |
| --- | --- |
| `config.py` | .env에서 설정값 로드 |
| `codef_to_mysql.py` | CODEF 4개 API → MySQL 수집 |
| `merge_transactions.py` | 찐 결제내역 매핑 (카드+계좌 통합) |
| `vlm_mapper.py` | Gemini VLM 분석 + 결제내역 매핑 |
| `setup.sql` | MySQL DDL (7개 테이블) |

## DB 테이블

| 테이블 | 설명 |
| --- | --- |
| `bank_accounts` | 보유 계좌 |
| `bank_transactions` | 계좌 거래내역 |
| `cards` | 보유 카드 |
| `card_transactions` | 카드 승인내역 |
| `transactions` | 찐 결제내역 (통합) |
| `photo_vlm_results` | VLM 사진 분석 결과 |
| `photo_transaction_mapping` | 사진 ↔ 결제내역 매핑 |

## 기관코드 (CODEF)

### 은행 (business_type: BK)

| 코드 | 은행명 |
| --- | --- |
| 0002 | KDB산업은행 |
| 0003 | IBK기업은행 |
| 0004 | KB국민은행 |
| 0007 | 수협은행 |
| 0011 | NH농협은행 |
| 0020 | 우리은행 |
| 0023 | SC제일은행 |
| 0027 | 한국씨티은행 |
| 0031 | 대구은행 |
| 0032 | 부산은행 |
| 0034 | 광주은행 |
| 0035 | 제주은행 |
| 0037 | 전북은행 |
| 0039 | 경남은행 |
| 0045 | 새마을금고 |
| 0048 | 신협 |
| 0071 | 우체국 |
| 0081 | 하나은행 |
| 0088 | 신한은행 |
| 0089 | 케이뱅크 |
| 0090 | 카카오뱅크 |
| 0092 | 토스뱅크 |

### 카드사 (business_type: CD)

| 코드 | 카드사명 |
| --- | --- |
| 0301 | KB국민카드 |
| 0302 | 현대카드 |
| 0303 | 삼성카드 |
| 0304 | NH카드 |
| 0305 | BC카드 |
| 0306 | 신한카드 |
| 0307 | 씨티카드 |
| 0309 | 우리카드 |
| 0311 | 롯데카드 |
| 0313 | 하나카드 |
| 0315 | 전북카드 |
| 0316 | 광주카드 |
| 0320 | 수협카드 |
| 0321 | 제주카드 |
