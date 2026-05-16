"""
vlm_mapper.py
─────────────────────────────────────────
1. 사진 폴더에서 이미지 → Gemini VLM 분석 → photo_vlm_results 저장
2. photo_vlm_results ↔ transactions 룰 베이스 매핑
   매핑 기준 (12~16차 회의 확정):
     ① 결제시간 ↔ taken_at (같은 날, 시간 ±2시간)
     ② 가맹점 주소 ↔ GPS (거리 1km 이내)
     ③ 가맹점 업종 ↔ category, store_name (텍스트 유사도)
3. 매핑 결과 → photo_transaction_mapping 저장
─────────────────────────────────────────
실행: python3 vlm_mapper.py ./photos/
"""

import os
import sys
import json
import glob
import math
import re
import urllib.request
import pymysql

from dotenv import load_dotenv
from google import genai
from google.genai import types
from PIL import Image
from PIL.ExifTags import TAGS, GPSTAGS
import pillow_heif
pillow_heif.register_heif_opener()

import config

load_dotenv()


# ═══════════════════════════════════════
# 1. EXIF 추출
# ═══════════════════════════════════════

def extract_exif(image_path: str) -> dict:
    result = {"datetime": None, "gps": None}

    try:
        img = Image.open(image_path)
    except Exception:
        return result

    # 방법 1: getexif() (HEIC 포함 대부분 포맷 지원)
    try:
        exif = img.getexif()
        if exif:
            # 촬영 시간: tag 36867 = DateTimeOriginal, 306 = DateTime
            dt = exif.get(36867) or exif.get(306)
            if dt:
                result["datetime"] = dt.replace(":", "-", 2)

            # GPS: tag 34853 = GPSInfo
            gps_ifd = exif.get_ifd(34853)
            if gps_ifd:
                lat = _convert_gps(gps_ifd.get(2), gps_ifd.get(1))
                lon = _convert_gps(gps_ifd.get(4), gps_ifd.get(3))
                if lat and lon:
                    result["gps"] = {"latitude": lat, "longitude": lon}
    except Exception:
        pass

    # 방법 2: 방법1 실패 시 _getexif() 폴백 (JPEG용)
    if not result["datetime"] and not result["gps"]:
        try:
            exif_data = img._getexif()
            if exif_data:
                for tag_id, value in exif_data.items():
                    tag_name = TAGS.get(tag_id, tag_id)
                    if tag_name == "DateTimeOriginal":
                        result["datetime"] = value.replace(":", "-", 2)
                        break

                gps_info = {}
                for tag_id, value in exif_data.items():
                    tag_name = TAGS.get(tag_id, tag_id)
                    if tag_name == "GPSInfo":
                        for gps_tag_id, gps_value in value.items():
                            gps_tag_name = GPSTAGS.get(gps_tag_id, gps_tag_id)
                            gps_info[gps_tag_name] = gps_value
                        break

                if gps_info:
                    lat = _convert_gps(gps_info.get("GPSLatitude"), gps_info.get("GPSLatitudeRef"))
                    lon = _convert_gps(gps_info.get("GPSLongitude"), gps_info.get("GPSLongitudeRef"))
                    if lat and lon:
                        result["gps"] = {"latitude": lat, "longitude": lon}
        except Exception:
            pass

    return result


def _convert_gps(coords, ref):
    if not coords or not ref:
        return None
    try:
        d, m, s = float(coords[0]), float(coords[1]), float(coords[2])
        decimal = d + m / 60 + s / 3600
        if ref in ("S", "W"):
            decimal = -decimal
        return round(decimal, 6)
    except:
        return None


def reverse_geocode(lat, lon):
    try:
        url = (
            f"https://nominatim.openstreetmap.org/reverse?"
            f"lat={lat}&lon={lon}&format=json&accept-language=ko"
        )
        req = urllib.request.Request(url, headers={"User-Agent": "WONPick/1.0"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode())
            return data.get("display_name")
    except:
        return None


def parse_datetime(dt_str):
    """'2026-05-08 14:30:00' → (date='20260508', time='143000')"""
    if not dt_str:
        return None, None
    clean = dt_str.replace("-", "").replace(":", "").replace(" ", "")
    if len(clean) >= 14:
        return clean[:8], clean[8:14]
    elif len(clean) >= 8:
        return clean[:8], None
    return None, None


# ═══════════════════════════════════════
# 2. Gemini VLM 분석
# ═══════════════════════════════════════

EXTRACTION_PROMPT = """이 사진을 분석해서 소비 정보를 추출해줘.

반드시 아래 JSON 형식으로만 응답하고, 다른 텍스트는 절대 포함하지 마.

{
    "category": "요식업 | 카페/디저트 | 유통/마트 | 편의점 | 교통 | 문화/레져 | 의류/잡화 | 보건/의료 | 기타",
    "item_name": "품목 또는 메뉴 이름",
    "price": 금액(숫자만, 원 단위. 알 수 없으면 한국 일반 시세로 반드시 추정),
    "location_type": "장소 유형 (식당, 카페, 마트, 편의점, 온라인 등)",
    "store_name": "가게 이름 (알 수 없으면 null)",
    "description": "사진에 대한 한 줄 설명",
    "confidence": "high | medium | low"
}

중요 규칙:
- category는 반드시 하나만 선택해
- 영수증이면 금액을 정확히 읽어줘
- 음식 사진이면 한국 일반 시세 기준으로 가격을 반드시 추정해줘
- JSON만 출력해. 마크다운 코드블록도 쓰지 마"""


def get_gemini_client():
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        print("❌ .env에 GEMINI_API_KEY 설정 필요")
        sys.exit(1)
    return genai.Client(api_key=api_key)


def analyze_image(client, image_path):
    ext = image_path.lower().rsplit(".", 1)[-1]

    if ext == "heic":
        img = Image.open(image_path)
        # 이미지가 너무 크면 리사이즈
        img.thumbnail((1600, 1600))
        import io
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85)
        image_bytes = buf.getvalue()
        mime = "image/jpeg"
    else:
        with open(image_path, "rb") as f:
            image_bytes = f.read()
        mime = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp"}.get(ext, "image/jpeg")

    # 최대 3회 재시도
    import time
    for attempt in range(3):
        try:
            response = client.models.generate_content(
                model="gemini-2.5-flash-lite",
                contents=[
                    types.Part(inline_data=types.Blob(mime_type=mime, data=image_bytes)),
                    EXTRACTION_PROMPT,
                ],
                config=types.GenerateContentConfig(temperature=0.1),
            )
            break
        except Exception as e:
            if attempt < 2:
                time.sleep(3)
                continue
            return {"error": f"API 에러: {e}"}

    text = response.text.strip()
    try:
        cleaned = text
        if cleaned.startswith("```"):
            cleaned = cleaned.split("\n", 1)[1].rsplit("```", 1)[0]
        return json.loads(cleaned)
    except json.JSONDecodeError:
        return {"error": "JSON 파싱 실패", "raw": text}


# ═══════════════════════════════════════
# 3. DB 저장 + 매핑
# ═══════════════════════════════════════

def get_conn():
    return pymysql.connect(
        host=config.MYSQL_HOST, port=config.MYSQL_PORT,
        user=config.MYSQL_USER, password=config.MYSQL_PASSWORD,
        db=config.MYSQL_DATABASE, charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
    )


def save_vlm_result(cur, user_id, file_name, exif, vlm):
    date, time = parse_datetime(exif.get("datetime"))
    gps = exif.get("gps") or {}

    cur.execute("""
        INSERT INTO photo_vlm_results
            (user_id, file_name, taken_at_date, taken_at_time,
             latitude, longitude, address,
             category, item_name, price_estimate, location_type,
             store_name, description, confidence)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON DUPLICATE KEY UPDATE
            taken_at_date = VALUES(taken_at_date),
            taken_at_time = VALUES(taken_at_time),
            latitude = VALUES(latitude),
            longitude = VALUES(longitude),
            address = VALUES(address),
            category = VALUES(category),
            item_name = VALUES(item_name),
            price_estimate = VALUES(price_estimate),
            location_type = VALUES(location_type),
            store_name = VALUES(store_name),
            description = VALUES(description),
            confidence = VALUES(confidence)
    """, (
        user_id, file_name, date, time,
        gps.get("latitude"), gps.get("longitude"),
        exif.get("address"),
        vlm.get("category"), vlm.get("item_name"),
        vlm.get("price"), vlm.get("location_type"),
        vlm.get("store_name"), vlm.get("description"),
        vlm.get("confidence"),
    ))


def haversine_km(lat1, lon1, lat2, lon2):
    R = 6371
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat/2)**2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon/2)**2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1-a))


def fuzzy_match(a, b):
    if not a or not b:
        return 0
    a_clean = re.sub(r"\s+", "", a.lower())
    b_clean = re.sub(r"\s+", "", b.lower())
    if not a_clean or not b_clean:
        return 0
    common = sum(1 for c in a_clean if c in b_clean)
    return common / max(len(a_clean), len(b_clean))


def time_diff_minutes(t1, t2):
    try:
        h1, m1 = int(t1[:2]), int(t1[2:4])
        h2, m2 = int(t2[:2]), int(t2[2:4])
        return abs((h1 * 60 + m1) - (h2 * 60 + m2))
    except:
        return 9999


def match_photo_to_transactions(photo, transactions):
    """
    룰 베이스 매핑: 사진 1장 vs 찐 결제내역 전체
    점수 = 시간(50) + 위치(30) + 업종/가게명(20)
    """
    best_tx = None
    best_score = 0
    best_reason = ""

    p_date = photo.get("taken_at_date")
    p_time = photo.get("taken_at_time") or "120000"
    p_lat = photo.get("latitude")
    p_lon = photo.get("longitude")
    p_category = photo.get("category") or ""
    p_store = photo.get("store_name") or ""

    for tx in transactions:
        score = 0
        reasons = []

        # ── ① 시간 매칭 (최대 50점) ──
        if p_date and tx["payment_date"] == p_date:
            score += 30
            reasons.append("날짜일치")

            t_time = tx.get("payment_time") or "120000"
            diff = time_diff_minutes(p_time, t_time)
            if diff <= 30:
                score += 20
                reasons.append(f"시간차{diff}분")
            elif diff <= 120:
                score += 10
                reasons.append(f"시간차{diff}분")
        else:
            continue

        # ── ② 위치 매칭 (최대 30점) ──
        if p_lat and p_lon and tx.get("payment_address"):
            addr_score = fuzzy_match(photo.get("address", ""), tx["payment_address"])
            if addr_score > 0.3:
                score += 30
                reasons.append(f"주소유사{addr_score:.0%}")
            elif addr_score > 0.1:
                score += 15
                reasons.append(f"주소부분{addr_score:.0%}")

        # ── ③ 업종/가게명 매칭 (최대 20점) ──
        tx_place = tx.get("payment_place", "") or ""
        tx_category = tx.get("payment_category", "") or ""

        store_score = fuzzy_match(p_store, tx_place)
        if store_score > 0.4:
            score += 15
            reasons.append(f"가게명유사{store_score:.0%}")

        if p_category and tx_category:
            cat_score = fuzzy_match(p_category, tx_category)
            if cat_score > 0.3:
                score += 5
                reasons.append("업종일치")

        if score > best_score:
            best_score = score
            best_tx = tx
            best_reason = "+".join(reasons)

    if best_score >= 30 and best_tx:
        return best_tx["id"], best_score, best_reason

    return None, 0, "미매핑"


# ═══════════════════════════════════════
# 4. 메인 실행
# ═══════════════════════════════════════

def find_images(folder):
    images = []
    for ext in ["*.jpg", "*.JPG", "*.jpeg", "*.JPEG", "*.png", "*.PNG", "*.webp", "*.heic", "*.HEIC"]:
        images.extend(glob.glob(os.path.join(folder, ext)))
    return sorted(images)


def main():
    if len(sys.argv) < 2:
        print("사용법: python3 vlm_mapper.py <사진폴더경로> [user_id]")
        print("예시:   python3 vlm_mapper.py ./photos/ user_sua")
        sys.exit(1)

    photo_folder = sys.argv[1]
    user_id = sys.argv[2] if len(sys.argv) > 2 else "user_sua"

    images = find_images(photo_folder)
    if not images:
        print(f"❌ {photo_folder}에 이미지 파일이 없습니다")
        sys.exit(1)

    print(f"\n{'='*55}")
    print(f"📸 VLM 분석 + 결제내역 매핑 시작")
    print(f"   사진: {len(images)}장 | 사용자: {user_id}")
    print(f"{'='*55}")

    client = get_gemini_client()
    print("✅ Gemini API 연결 성공")

    conn = get_conn()
    cur = conn.cursor()

    # ── PHASE 1: VLM 분석 → DB 저장 ──
    print(f"\n📌 PHASE 1: VLM 분석 + photo_vlm_results 저장")
    print("-" * 40)

    for i, img_path in enumerate(images, 1):
        file_name = os.path.basename(img_path)
        print(f"  [{i}/{len(images)}] {file_name} ... ", end="", flush=True)

        exif = extract_exif(img_path)

        if exif.get("gps"):
            exif["address"] = reverse_geocode(exif["gps"]["latitude"], exif["gps"]["longitude"])

        vlm = analyze_image(client, img_path)

        if "error" in vlm:
            print(f"⚠️ {vlm['error']}")
            continue

        save_vlm_result(cur, user_id, file_name, exif, vlm)
        conn.commit()

        category = vlm.get("category", "?")
        price = vlm.get("price", "?")
        print(f"✅ {category} / {price}원")

    # ── PHASE 2: 룰 베이스 매핑 ──
    print(f"\n📌 PHASE 2: 결제내역 매핑")
    print("-" * 40)

    cur.execute("SELECT * FROM photo_vlm_results WHERE user_id = %s", (user_id,))
    photos = cur.fetchall()

    cur.execute("SELECT * FROM transactions WHERE user_id = %s", (user_id,))
    transactions = cur.fetchall()

    print(f"  사진: {len(photos)}장 | 찐 결제내역: {len(transactions)}건")

    cur.execute("DELETE FROM photo_transaction_mapping WHERE user_id = %s", (user_id,))

    matched_count = 0
    unmatched_count = 0

    for photo in photos:
        tx_id, score, reason = match_photo_to_transactions(photo, transactions)

        cur.execute("""
            INSERT INTO photo_transaction_mapping
                (user_id, photo_id, transaction_id, match_score, match_reason)
            VALUES (%s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE
                transaction_id = VALUES(transaction_id),
                match_score = VALUES(match_score),
                match_reason = VALUES(match_reason)
        """, (user_id, photo["id"], tx_id, score, reason))

        if tx_id:
            matched_count += 1
            print(f"  ✅ {photo['file_name']} → tx#{tx_id} (점수:{score}, {reason})")
        else:
            unmatched_count += 1
            print(f"  ❌ {photo['file_name']} → 미매핑")

    conn.commit()

    # ── 결과 요약 ──
    print(f"\n{'='*55}")
    print(f"📊 매핑 결과: 성공 {matched_count}건 / 실패 {unmatched_count}건")
    if (matched_count + unmatched_count) > 0:
        print(f"   매핑률: {matched_count/(matched_count+unmatched_count)*100:.0f}%")
    print(f"{'='*55}")

    print(f"\n💡 매핑 결과 확인:")
    print(f"   mysql -u root wonpick -e \"")
    print(f"     SELECT p.file_name, p.taken_at_date, p.category, p.store_name,")
    print(f"            t.payment_place, t.payment_out, m.match_score, m.match_reason")
    print(f"     FROM photo_transaction_mapping m")
    print(f"     JOIN photo_vlm_results p ON m.photo_id = p.id")
    print(f"     LEFT JOIN transactions t ON m.transaction_id = t.id")
    print(f"     ORDER BY m.match_score DESC;\"")

    cur.close()
    conn.close()


if __name__ == "__main__":
    main()