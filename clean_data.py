#!/usr/bin/env python3
"""
clean_data.py – Data-quality fixer for Google Maps spa scrape (data.json).

Fixes applied:
  1. Deduplicate by query_place_id (keep record with most filled fields)
  2. Split concatenated phone numbers (keep first number)
  3. Resolve multi-value emails (remove exact duplicates, keep all distinct ones)
  4. Reclassify social-media / messaging websites
  5. Strip leading newlines from addresses
  6. Re-number STT sequentially

LƯU Ý QUAN TRỌNG VỀ THỨ TỰ CHẠY:
  Nên chạy script này SAU KHI email_harvester_v3.py đã xử lý xong (hoặc gần xong).
  Bước 4 dưới đây dọn cột "website" và chuyển sang cột "facebook"/"instagram" tương
  ứng - harvester vẫn đọc được các cột này (xem crawl_facebook_for_email /
  crawl_instagram_for_email trong email_harvester_v3.py) nên không mất dữ liệu, nhưng
  để tránh rủi ro trùng thời điểm ghi file, cứ ưu tiên chạy clean_data.py sau cùng,
  không chạy đồng thời với harvester trên CÙNG 1 data.json.

LƯU Ý VỀ AN TOÀN DỮ LIỆU:
  Script sẽ từ chối chạy nếu phát hiện file .lock đang tồn tại (nghĩa là 1 tiến trình
  khác - email_harvester_v3.py hoặc backfill_cuisine_type.py - đang ghi trực tiếp vào
  CHÍNH data.json này). Điều này tránh 2 tiến trình cùng ghi đè lẫn nhau.
"""

import json
import os
import re
import shutil
import sys
import importlib.util
from collections import defaultdict

from web_classify import is_facebook, is_instagram, is_messaging_link, is_shortener
from location_filter import build_dynamic_filter, is_valid_location, auto_detect_target_province

# Cấu hình hiển thị đúng tiếng Việt UTF-8 trên Terminal Windows
if sys.platform.startswith('win'):
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except AttributeError:
        pass

# ── paths ────────────────────────────────────────────────────────────────────
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(SCRIPT_DIR, "data.json")
BACKUP_FILE = DATA_FILE + ".backup"
TMP_FILE = DATA_FILE + ".tmp"
LOCK_FILE = DATA_FILE + ".lock"

# ── helpers ──────────────────────────────────────────────────────────────────

def _load_extract_unique_key():
    """
    Import extract_unique_key() TRỰC TIẾP từ map_scraper_hanoi_spa.py - giống hệt cách
    run.py / merge_scraped_into_data.py / backfill_cuisine_type.py đang làm.

    TRƯỚC ĐÂY: file này tự định nghĩa 1 hàm extract_place_id() riêng, chỉ khớp
    'query_place_id=' - trong khi extract_unique_key() còn xử lý thêm 'place_id=',
    mã FID (!1s0x...:0x...), CID, và fallback normalize URL. Kết quả là 2 nơi tính
    "khóa duy nhất" của cùng 1 địa điểm KHÁC NHAU -> clean_data.py bỏ sót nhiều
    trường hợp trùng lặp mà run.py lại phát hiện được (đúng loại lỗi mà
    web_classify.py đã cảnh báo, nhưng tái diễn ở logic dedup URL).
    BÂY GIỜ: dùng chung 1 hàm duy nhất, sửa 1 nơi thì mọi script đều nhất quán.
    """
    script_path = os.path.join(SCRIPT_DIR, "map_scraper_hanoi_spa.py")
    if not os.path.exists(script_path):
        print(f"[!] Không tìm thấy map_scraper_hanoi_spa.py cùng thư mục '{SCRIPT_DIR}'.")
        print("    Cần file này để lấy hàm extract_unique_key (khóa chống trùng URL).")
        sys.exit(1)
    spec = importlib.util.spec_from_file_location("mapscraper_mod", script_path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.extract_unique_key

extract_key = _load_extract_unique_key()


def filled_count(record: dict) -> int:
    """Count non-empty string fields in a record."""
    return sum(1 for v in record.values() if isinstance(v, str) and v.strip())


def split_phone(phone: str) -> str:
    """
    Nếu chuỗi phone quá dài (> 15 ký tự) và không phải dạng đã nối bằng ' - '
    (dữ liệu cũ bị nối dính do bug), thì tách và cách nhau bằng ' - '.
    Dữ liệu mới từ scraper đã có dạng '0912345678 - 0243926364' nên không cần xử lý nữa.
    Vietnamese phone formats:
      - 0xx … (10–11 digits starting with 0)
      - +84xx … (starts with +84, often stored without +)
      - 024… (Hanoi landline prefix)
    """
    # Nếu đã có dấu ' - ' (scraper mới đã tách đúng) → giữ nguyên
    if ' - ' in phone:
        return phone
    # Nếu độ dài bình thường → không đụng
    if len(phone) <= 15:
        return phone

    # Dữ liệu cũ bị nối dính: tách tại vị trí bắt đầu của số mới (bắt đầu bằng '0')
    parts = []
    start = 0
    for i in range(1, len(phone)):
        if phone[i] == '0' and i - start >= 9:
            parts.append(phone[start:i])
            start = i
    parts.append(phone[start:])

    # Lọc các phần có độ dài hợp lệ (9-15 ký tự)
    valid = [p for p in parts if 9 <= len(p) <= 15]
    if valid:
        return ' - '.join(valid)

    # Fallback: giữ 11 ký tự đầu
    return phone[:11]


# ── main ─────────────────────────────────────────────────────────────────────

def main():
    # Load
    if not os.path.exists(DATA_FILE):
        print(f"ERROR: {DATA_FILE} not found.")
        sys.exit(1)

    # ── An toàn: từ chối chạy nếu 1 tiến trình khác đang giữ lock trên data.json
    # (email_harvester_v3.py / backfill_cuisine_type.py ghi trực tiếp vào file này) ──
    if os.path.exists(LOCK_FILE):
        print(f"[!] Phát hiện file khóa '{LOCK_FILE}'.")
        print("    Có thể 1 tiến trình khác (email_harvester_v3.py / backfill_cuisine_type.py)")
        print("    đang chạy trực tiếp trên chính data.json này. Hãy đợi tiến trình đó xong.")
        print("    (Nếu chắc chắn đây là lock 'mồ côi' còn sót lại từ lần chạy bị crash trước,")
        print(f"     hãy xóa tay file '{LOCK_FILE}' rồi chạy lại.)")
        sys.exit(1)

    # Tự giữ khóa trong lúc chạy, để email_harvester_v3.py / backfill_cuisine_type.py
    # (2 script cũng kiểm tra CHÍNH file khóa này) biết mà không khởi động chồng lên.
    try:
        with open(LOCK_FILE, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
    except Exception as e:
        print(f"[!] Không tạo được file khóa: {e}")
    import atexit
    atexit.register(lambda: os.path.exists(LOCK_FILE) and os.remove(LOCK_FILE))

    with open(DATA_FILE, "r", encoding="utf-8") as f:
        data: list[dict] = json.load(f)

    total_before = len(data)
    print(f"{'='*60}")
    print(f"  Data Cleaning – {DATA_FILE}")
    print(f"{'='*60}")
    print(f"\n📊  BEFORE cleaning: {total_before} records\n")

    # ── 0. Backup ────────────────────────────────────────────────────────
    shutil.copy2(DATA_FILE, BACKUP_FILE)
    print(f"✅  Backup saved to {BACKUP_FILE}")

    # ── 1. Deduplicate by query_place_id ─────────────────────────────────
    groups: dict[str, list[dict]] = defaultdict(list)
    no_pid = []
    for rec in data:
        pid = extract_key(rec.get("url", ""))
        if pid:
            groups[pid].append(rec)
        else:
            no_pid.append(rec)

    deduped = []
    dup_removed = 0
    for pid, recs in groups.items():
        best = max(recs, key=filled_count)
        deduped.append(best)
        dup_removed += len(recs) - 1

    deduped.extend(no_pid)
    # keep original ordering (by stt)
    deduped.sort(key=lambda r: r.get("stt", 0))

    print(f"\n🔄  Deduplication:")
    print(f"    Unique place IDs : {len(groups)}")
    print(f"    Records w/o ID   : {len(no_pid)}")
    print(f"    Duplicates removed: {dup_removed}")
    print(f"    Records remaining : {len(deduped)}")

    # ── 1b. Đảm bảo mọi bản ghi đều có field "instagram" và "source" (mặc định rỗng) để
    # schema đồng nhất trên toàn bộ data.json, không chỉ những bản ghi vừa được reclassify/
    # vừa được email_harvester_v3.py xử lý bằng phiên bản mới ──
    for rec in deduped:
        rec.setdefault("instagram", "")
        rec.setdefault("source", "")


    # ── 2. Fix concatenated phones ───────────────────────────────────────
    phone_fixed = 0
    for rec in deduped:
        phone = rec.get("phone", "")
        if phone and len(phone) > 14:
            new_phone = split_phone(phone)
            if new_phone != phone:
                rec["phone"] = new_phone
                phone_fixed += 1

    print(f"\n📞  Phone fix (cố định số lưu đúng định dạng): {phone_fixed} records")

    # ── 3. Fix multi-value emails ──────────────────────────────────────────
    email_fixed = 0
    for rec in deduped:
        email = rec.get("email", "")
        if " - " in email:
            # Giữ TẤT CẢ email, chỉ loại trùng lặp
            parts = [e.strip() for e in email.split(" - ") if e.strip()]
            seen_e = set()
            unique = []
            for e in parts:
                if e not in seen_e:
                    seen_e.add(e)
                    unique.append(e)
            new_val = " - ".join(unique)
            if new_val != email:
                rec["email"] = new_val
                email_fixed += 1

    print(f"📧  Email fix (xóa trùng trong multi-value, giữ hết): {email_fixed} records")

    # ── 4. Reclassify social-media websites ──────────────────────────────
    # LƯU Ý: "instagram" giờ là field chuẩn của schema (giống "facebook"), được
    # email_harvester_v3.py đọc trực tiếp - xem crawl_instagram_for_email(). Nếu
    # website là link Instagram, ta chuyển nó qua field "instagram" thay vì để
    # lẫn trong "website" (tránh harvester tưởng nhầm đây là 1 website thường).
    fb_moved = 0
    ig_moved = 0
    msg_cleared = 0
    short_cleared = 0

    for rec in deduped:
        ws = rec.get("website", "").strip()
        if not ws:
            continue

        if is_facebook(ws):
            if not rec.get("facebook", "").strip():
                rec["facebook"] = ws
            rec["website"] = ""
            fb_moved += 1
        elif is_instagram(ws):
            if not rec.get("instagram", "").strip():
                rec["instagram"] = ws
            rec["website"] = ""
            ig_moved += 1
        elif is_messaging_link(ws):
            rec["website"] = ""
            msg_cleared += 1
        elif is_shortener(ws):
            rec["website"] = ""
            short_cleared += 1

    print(f"\n🌐  Website reclassification:")
    print(f"    facebook.com → facebook field  : {fb_moved}")
    print(f"    instagram.com → instagram field: {ig_moved}")
    print(f"    wa.me / zalo.me → cleared      : {msg_cleared}")
    print(f"    bit.ly / tinyurl → cleared     : {short_cleared}")
    print(f"    Total reclassified             : {fb_moved + ig_moved + msg_cleared + short_cleared}")

    # ── 5. Clean addresses (strip leading newlines) ──────────────────────
    addr_cleaned = 0
    for rec in deduped:
        addr = rec.get("address", "")
        stripped = addr.lstrip("\n\r")
        if stripped != addr:
            rec["address"] = stripped
            addr_cleaned += 1

    print(f"\n🏠  Address leading-newline stripped: {addr_cleaned} records")

    # ── 5b. Dynamic Location Filtering (Foreign & Out-of-region) ────────
    if len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
        target_province = sys.argv[1]
    else:
        target_province = auto_detect_target_province(records=deduped)
    
    target_whitelist, active_blacklist = build_dynamic_filter(target_province)

    filtered_records = []
    removed_records = []
    foreign_removed = 0
    province_removed = 0

    for rec in deduped:
        valid, reason = is_valid_location(rec, target_whitelist, active_blacklist)
        if valid:
            filtered_records.append(rec)
        else:
            rec["_remove_reason"] = reason
            removed_records.append(rec)
            if "Foreign" in reason:
                foreign_removed += 1
            else:
                province_removed += 1

    deduped = filtered_records

    # ── 5c. Accommodation Type Filter (Loại bỏ triệt để địa điểm rác không lưu trú) ──
    try:
        spec = importlib.util.spec_from_file_location("mapscraper_mod", os.path.join(SCRIPT_DIR, "map_scraper_hanoi_spa.py"))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        is_acc_func = m.is_accommodation

        acc_filtered = []
        trash_removed = 0
        for rec in deduped:
            t = rec.get("title", "")
            c = rec.get("cuisineType", "")
            if is_acc_func(t, c):
                acc_filtered.append(rec)
            else:
                rec["_remove_reason"] = f"Non-accommodation / Trash location filter (title: '{t}', category: '{c}')"
                removed_records.append(rec)
                trash_removed += 1

        deduped = acc_filtered
        print(f"🗑️  Trash Non-accommodation records removed : {trash_removed}")
    except Exception as e:
        print(f"[!] Không thể áp dụng lọc loại hình lưu trú trong clean_data.py: {e}")

    print(f"\n📍  Location Filter (Target: '{target_province}'):")
    print(f"    Foreign country records removed: {foreign_removed}")
    print(f"    Other province records removed  : {province_removed}")
    print(f"    Total location records removed : {len(removed_records)}")

    if removed_records:
        removed_file = os.path.join(SCRIPT_DIR, "data_removed_locations.json")
        with open(removed_file, "w", encoding="utf-8") as f:
            json.dump(removed_records, f, ensure_ascii=False, indent=2)
        print(f"    💾 Backup of removed records saved to '{removed_file}'")

    # ── 6. Re-number STT ─────────────────────────────────────────────────
    for i, rec in enumerate(deduped, start=1):
        rec["stt"] = i

    print(f"🔢  STT re-numbered: 1 … {len(deduped)}")

    # ── Summary ──────────────────────────────────────────────────────────
    total_after = len(deduped)
    print(f"\n{'='*60}")
    print(f"  AFTER cleaning: {total_after} records  (removed {total_before - total_after})")
    print(f"{'='*60}")

    # Quick field-fill stats
    fields = ["title", "email", "source", "phone", "address", "website", "facebook", "instagram"]
    print(f"\n📈  Field fill rates (after cleaning):")
    for fld in fields:
        filled = sum(1 for r in deduped if r.get(fld, "").strip())
        pct = filled / total_after * 100 if total_after else 0
        print(f"    {fld:12s}: {filled:5d} / {total_after}  ({pct:.1f}%)")

    # ── 7. Atomic save ───────────────────────────────────────────────────
    with open(TMP_FILE, "w", encoding="utf-8") as f:
        json.dump(deduped, f, ensure_ascii=False, indent=2)

    os.replace(TMP_FILE, DATA_FILE)
    print(f"\n💾  Saved to {DATA_FILE}  (atomic write)")
    print("✅  Done!\n")


if __name__ == "__main__":
    main()
