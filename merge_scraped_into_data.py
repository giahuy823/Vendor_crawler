import json
import os
import importlib.util

"""
Gộp file kết quả của map_scraper_hanoi_spa.py (data-hanoi-spa-new.json) vào data.json chính.
- Loại trùng lặp dựa trên URL Google Maps (giống cơ chế extract_unique_key trong map_scraper).
- Đánh lại số thứ tự (stt) liên tục từ 1.
- Ghi atomic (an toàn, không hỏng file nếu bị ngắt giữa chừng).
"""

MAIN_FILE = "data.json"
SCRAPED_FILE = "data-hanoi-spa-new.json"
LOCK_FILE = MAIN_FILE + ".lock"
LOCK_WAIT_TIMEOUT = 300
LOCK_POLL_INTERVAL = 5


def acquire_lock():
    """Xin khóa data.json.lock - dùng chung cơ chế với clean_data.py/backfill_cuisine_type.py/run.py
    để tránh 2 tiến trình cùng ghi đè data.json và làm mất dữ liệu của nhau."""
    import time
    waited = 0
    while os.path.exists(LOCK_FILE):
        if waited == 0:
            print(f"[!] '{MAIN_FILE}' đang bị khóa bởi tiến trình khác. Đợi tối đa {LOCK_WAIT_TIMEOUT}s...")
        if waited >= LOCK_WAIT_TIMEOUT:
            print(f"[!] Hết thời gian chờ khóa. Bỏ qua lần gộp này để tránh ghi đè dữ liệu.")
            return False
        time.sleep(LOCK_POLL_INTERVAL)
        waited += LOCK_POLL_INTERVAL
    try:
        with open(LOCK_FILE, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
        return True
    except Exception as e:
        print(f"[!] Không tạo được file khóa: {e}")
        return False


def release_lock():
    try:
        if os.path.exists(LOCK_FILE):
            os.remove(LOCK_FILE)
    except Exception:
        pass


# --- Import extract_unique_key từ map_scraper_hanoi_spa.py (cùng cơ chế importlib.util như split_map_queries.py) ---
def _load_extract_unique_key():
    script_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "map_scraper_hanoi_spa.py")
    spec = importlib.util.spec_from_file_location("mapscraper_mod", script_path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.extract_unique_key

extract_key = _load_extract_unique_key()


def atomic_save(records, path):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(records, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def main():
    if not os.path.exists(SCRAPED_FILE):
        print(f"[*] Không tìm thấy '{SCRAPED_FILE}' -> không có gì để gộp, bỏ qua bước này.")
        return

    if not acquire_lock():
        return
    try:
        _do_merge()
    finally:
        release_lock()


def _do_merge():
    main_records = []
    if os.path.exists(MAIN_FILE):
        with open(MAIN_FILE, "r", encoding="utf-8") as f:
            main_records = json.load(f)

    with open(SCRAPED_FILE, "r", encoding="utf-8") as f:
        scraped_records = json.load(f)

    existing_keys = set()
    for r in main_records:
        k = extract_key(r.get("url", ""))
        if k:
            existing_keys.add(k)

    added = 0
    for item in scraped_records:
        k = extract_key(item.get("url", ""))
        if k and k in existing_keys:
            continue  # đã có sẵn trong data.json, bỏ qua
        # đảm bảo đủ các field chuẩn của data.json (phòng khi thiếu field nào) - "source"
        # (link nơi email được tìm thấy) MỚI được email_harvester_v3.py thêm vào, chưa có
        # ở các bản ghi map_scraper cũ nên cần setdefault để giữ schema đồng nhất
        for field in ("cuisineType", "email", "facebook", "instagram", "source"):
            item.setdefault(field, "")
        main_records.append(item)
        if k:
            existing_keys.add(k)
        added += 1

    for idx, item in enumerate(main_records):
        item["stt"] = idx + 1

    atomic_save(main_records, MAIN_FILE)

    print(f"[+] Đã gộp xong: thêm {added} địa điểm mới vào '{MAIN_FILE}'.")
    print(f"[+] Tổng số bản ghi hiện tại trong '{MAIN_FILE}': {len(main_records)}")

    # Đổi tên file scraped đã gộp để tránh gộp trùng lần sau
    try:
        os.replace(SCRAPED_FILE, SCRAPED_FILE + ".merged")
    except Exception:
        pass


if __name__ == "__main__":
    main()
