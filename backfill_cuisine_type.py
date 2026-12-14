import json
import os
import re
import sys
import time
import random
import logging
import importlib.util
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

"""
Bổ sung 'cuisineType' (loại hình tiệm: Spa/Thẩm mỹ viện/...) cho các bản ghi ĐÃ CÓ url
Google Maps nhưng đang thiếu cuisineType - áp dụng cho cả 738 tiệm Apify cũ lẫn tiệm mới
cào bằng map_scraper_hanoi_spa.py trước đây (lúc selector còn lỗi).

Cách dùng:
    python backfill_cuisine_type.py [target_file.json] [log_file.log]
Mặc định: data.json / backfill_cuisine.log

Chạy song song 2 worker (tùy chọn), giống hệt mô hình split_remaining.py + email_harvester_v3.py:
    python split_missing_cuisine.py
    python backfill_cuisine_type.py data_cuisine_top.json backfill_top.log
    python backfill_cuisine_type.py data_cuisine_bottom.json backfill_bottom.log
    python watch_and_merge_cuisine.py
"""

TARGET_JSON_FILE = sys.argv[1] if len(sys.argv) > 1 else "data.json"
LOG_FILE = sys.argv[2] if len(sys.argv) > 2 else "backfill_cuisine.log"
SHOW_BROWSER = "--show-browser" in sys.argv  # mặc định headless=True (giống email_harvester_v3.py), truyền cờ này để debug có màn hình
CHECKPOINT_EVERY = 10
MIN_DELAY, MAX_DELAY = 2.0, 4.0

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
]
VIEWPORTS = [{"width": 1366, "height": 768}, {"width": 1440, "height": 900}]

logging.basicConfig(filename=LOG_FILE, level=logging.INFO,
                     format="%(asctime)s [%(levelname)s] %(message)s", encoding="utf-8")


def log(msg, level="info"):
    print(msg)
    getattr(logging, level)(msg)


def load_map_scraper_functions():
    """Import extract_category() và clean_text() trực tiếp từ map_scraper_hanoi_spa.py để dùng
    ĐÚNG 1 nơi duy nhất định nghĩa selector - sửa 1 chỗ, cả 2 công cụ cùng được lợi."""
    script_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "map_scraper_hanoi_spa.py")
    if not os.path.exists(script_path):
        log("[!] Không tìm thấy map_scraper_hanoi_spa.py cùng thư mục - cần file này để lấy hàm extract_category.", "error")
        sys.exit(1)
    spec = importlib.util.spec_from_file_location("mapscraper_mod", script_path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.extract_category, m.clean_text


extract_category, clean_text = load_map_scraper_functions()


def human_delay(a=MIN_DELAY, b=MAX_DELAY):
    time.sleep(random.uniform(a, b))


def new_stealth_context(browser):
    context = browser.new_context(user_agent=random.choice(USER_AGENTS), viewport=random.choice(VIEWPORTS), locale="vi-VN")
    context.add_init_script("Object.defineProperty(navigator, 'webdriver', { get: () => undefined });")
    return context


def safe_goto(page, url, timeout=20000, retries=2):
    for attempt in range(1, retries + 2):
        try:
            page.goto(url, timeout=timeout, wait_until="domcontentloaded")
            return True
        except PWTimeout:
            log(f"   [!] Timeout khi tải {url} (lần {attempt})", "warning")
        except Exception as e:
            log(f"   [!] Lỗi khi tải {url}: {e} (lần {attempt})", "warning")
        if attempt <= retries:
            human_delay(2, 4)
    return False


def atomic_save(records, target_file):
    tmp_file = target_file + ".tmp"
    with open(tmp_file, "w", encoding="utf-8") as f:
        json.dump(records, f, ensure_ascii=False, indent=2)
    os.replace(tmp_file, target_file)


def _release_lock(lock_path):
    try:
        if os.path.exists(lock_path):
            os.remove(lock_path)
    except Exception:
        pass


def backfill():
    target_file = TARGET_JSON_FILE
    if not os.path.exists(target_file):
        log(f"[!] Không tìm thấy {target_file}.", "error")
        return

    # ── An toàn: khóa file để tránh 2 tiến trình cùng ghi 1 file JSON cùng lúc
    # (vd chạy nhầm email_harvester_v3.py / clean_data.py trên CHÍNH file này cùng lúc) ──
    lock_file = target_file + ".lock"
    if os.path.exists(lock_file):
        log(f"[!] File '{target_file}' đang bị khóa bởi 1 tiến trình khác (lock: {lock_file}).", "error")
        log(f"    Đợi tiến trình đó chạy xong, hoặc xóa tay '{lock_file}' nếu chắc chắn là lock mồ côi.", "error")
        return
    try:
        with open(lock_file, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
    except Exception as e:
        log(f"[!] Không tạo được file khóa: {e}", "warning")
    import atexit
    atexit.register(_release_lock, lock_file)

    stale_marker = target_file + ".done"
    if os.path.exists(stale_marker):
        os.remove(stale_marker)
        log(f"[*] Đã xóa cờ hoàn thành CŨ '{stale_marker}' từ lần chạy trước.")

    with open(target_file, "r", encoding="utf-8") as f:
        records = json.load(f)

    to_process = [r for r in records if (r.get("url") or "").strip() and not (r.get("cuisineType") or "").strip()]
    log(f"[*] Tổng số bản ghi: {len(records)}")
    log(f"[*] Số bản ghi có URL nhưng thiếu cuisineType: {len(to_process)}")

    if not to_process:
        log("[*] Không còn bản ghi nào cần bổ sung cuisineType.")
        return

    success_count = 0
    processed_since_checkpoint = 0

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not SHOW_BROWSER)
        context = new_stealth_context(browser)
        page = context.new_page()

        for idx, item in enumerate(to_process):
            title = item.get("title", "Không rõ tên")
            url = item.get("url", "")
            log(f"\n[{idx + 1}/{len(to_process)}] Đang lấy loại hình cho: {title}...")

            try:
                if safe_goto(page, url):
                    human_delay()
                    category = extract_category(page)
                    if category:
                        item["cuisineType"] = category
                        success_count += 1
                        log(f"✓ Loại hình: {category}")
                    else:
                        log("[-] Không lấy được loại hình (selector có thể chưa khớp trang này).")
            except Exception as e:
                log(f"   [!] Lỗi không mong muốn: {e}", "error")

            processed_since_checkpoint += 1
            if processed_since_checkpoint >= CHECKPOINT_EVERY:
                atomic_save(records, target_file)
                processed_since_checkpoint = 0
                log(f"[*] Đã ghi checkpoint vào {target_file}.")

            human_delay()

        context.close()
        browser.close()

    atomic_save(records, target_file)
    log(f"\n[+] HOÀN THÀNH! Đã bổ sung cuisineType cho {success_count}/{len(to_process)} bản ghi.")

    try:
        with open(target_file + ".done", "w", encoding="utf-8") as f:
            json.dump({"success_count": success_count, "total_processed": len(to_process)}, f)
    except Exception as e:
        log(f"[!] Không ghi được file .done: {e}", "warning")


if __name__ == "__main__":
    backfill()
