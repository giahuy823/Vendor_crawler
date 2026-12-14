import json
import os
import sys
import subprocess
import time
import shutil
import re
import argparse
import importlib.util

# Cấu hình hiển thị UTF-8 trên Windows Terminal
if sys.platform.startswith('win'):
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except AttributeError:
        pass

MAIN_FILE = "data.json"
BACKFILL_SCRIPT = "backfill_cuisine_type.py"
MAP_SCRAPER_SCRIPT = "map_scraper_hanoi_spa.py"
MAIN_LOCK_FILE = MAIN_FILE + ".lock"
LOCK_WAIT_TIMEOUT = 300      # tối đa 5 phút chờ lock
LOCK_POLL_INTERVAL = 5

def acquire_main_lock(wait=True):
    waited = 0
    while os.path.exists(MAIN_LOCK_FILE):
        if not wait:
            return False
        if waited == 0:
            print(f"[!] '{MAIN_FILE}' đang bị khóa bởi tiến trình khác. Đợi tối đa {LOCK_WAIT_TIMEOUT}s để merge an toàn...")
        if waited >= LOCK_WAIT_TIMEOUT:
            print(f"[!] Hết thời gian chờ khóa '{MAIN_LOCK_FILE}'. BỎ merge lần này.")
            return False
        time.sleep(LOCK_POLL_INTERVAL)
        waited += LOCK_POLL_INTERVAL
    try:
        with open(MAIN_LOCK_FILE, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
        return True
    except Exception as e:
        print(f"[!] Không tạo được file khóa '{MAIN_LOCK_FILE}': {e}")
        return False

def release_main_lock():
    try:
        if os.path.exists(MAIN_LOCK_FILE):
            os.remove(MAIN_LOCK_FILE)
    except Exception:
        pass

def load_maps_scraper_module():
    script_path = os.path.join(os.getcwd(), MAP_SCRAPER_SCRIPT)
    if os.path.exists(script_path):
        spec = importlib.util.spec_from_file_location("mapscraper_mod", script_path)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m
    return None

maps_mod = load_maps_scraper_module()

def get_extract_key_func():
    if maps_mod and hasattr(maps_mod, "extract_unique_key"):
        return maps_mod.extract_unique_key
    def extract_unique_key(url):
        if not url:
            return ""
        match = re.search(r'place_id=([^&]+)', url)
        return match.group(1) if match else url
    return extract_unique_key

extract_key = get_extract_key_func()

def split_list(lst, n):
    k, m = divmod(len(lst), n)
    return [lst[i*k+min(i, m):(i+1)*k+min(i+1, m)] for i in range(n)]

def run_parallel_backfill(num_workers, show_browser):
    print("=" * 60)
    print(f"  BẮT ĐẦU CÀO BÙ CUISINETYPE ĐA LUỒNG ({num_workers} WORKERS)")
    print("=" * 60)

    if not os.path.exists(MAIN_FILE):
        print(f"[!] Không tìm thấy tệp gốc {MAIN_FILE}.")
        return

    with open(MAIN_FILE, "r", encoding="utf-8") as f:
        records = json.load(f)

    # Lọc ra các dòng thiếu cuisineType
    missing = [r for r in records if (r.get("url") or "").strip() and not (r.get("cuisineType") or "").strip()]
    print(f"[*] Tổng số địa điểm: {len(records)}")
    print(f"[*] Số địa điểm thiếu cuisineType cần cào bù: {len(missing)}")

    if not missing:
        print("[*] Tất cả các địa điểm đã có cuisineType. Kết thúc!")
        return

    # Chia dữ liệu cho các worker
    partitions = split_list(missing, num_workers)
    processes = []
    worker_files = []

    print(f"[*] Đang khởi chạy {num_workers} luồng trình duyệt song song cào bù...")
    for idx, part in enumerate(partitions):
        # Đảo ngược thứ tự quét cho các worker lẻ
        if idx % 2 == 1:
            part = part[::-1]

        filename = f"data_cuisine_worker_{idx + 1}.json"
        log_name = f"backfill_cuisine_worker_{idx + 1}.log"
        
        with open(filename, "w", encoding="utf-8") as f:
            json.dump(part, f, ensure_ascii=False, indent=2)

        # Xóa file .done cũ của worker này nếu có
        done_marker = filename + ".done"
        if os.path.exists(done_marker):
            try: os.remove(done_marker)
            except Exception: pass

        worker_files.append(filename)

        # Command chạy backfill_cuisine_type.py
        cmd = [sys.executable, BACKFILL_SCRIPT, filename, log_name]
        if show_browser:
            cmd.append("--show-browser")

        p = subprocess.Popen(cmd, creationflags=subprocess.CREATE_NEW_CONSOLE if sys.platform == 'win32' else 0)
        processes.append(p)
        print(f"    - Worker {idx + 1} chạy với tệp: {filename} -> log: {log_name}")
        time.sleep(2)

    print("\n[*] Đang giám sát các worker cào bù... (Nhấn Ctrl+C để dừng và gộp kết quả ngay)")
    try:
        while True:
            all_done = True
            status_strs = []
            for idx, p in enumerate(processes):
                poll = p.poll()
                if poll is None:
                    all_done = False
                    status_strs.append(f"Worker {idx+1}: Đang chạy")
                else:
                    status_strs.append(f"Worker {idx+1}: Xong (Exit:{poll})")
            
            print(f"[{time.strftime('%H:%M:%S')}] " + " | ".join(status_strs))
            if all_done:
                break
            time.sleep(10)
    except KeyboardInterrupt:
        print("\n[!] Dừng cào sớm theo yêu cầu. Đang đóng các Worker...")
        for p in processes:
            try: p.terminate()
            except Exception: pass

    # Gộp kết quả cào cuisineType
    merge_backfill_results(worker_files)

def merge_backfill_results(worker_files):
    if not acquire_main_lock():
        return
    try:
        _do_merge_backfill_results(worker_files)
    finally:
        release_main_lock()

def _do_merge_backfill_results(worker_files):
    if not os.path.exists(MAIN_FILE):
        return

    with open(MAIN_FILE, "r", encoding="utf-8") as f:
        source_records = json.load(f)

    # Lập chỉ mục theo URL
    by_key = {}
    for r in source_records:
        k = extract_key(r.get("url", ""))
        if k:
            by_key[k] = r

    new_cuisine_count = 0
    skipped_no_key = 0
    per_worker_added = {}

    for wf in worker_files:
        if not os.path.exists(wf):
            continue
        try:
            with open(wf, "r", encoding="utf-8") as f:
                worker_data = json.load(f)
        except Exception:
            continue

        added_here = 0
        for item in worker_data:
            k = extract_key(item.get("url", ""))
            target = by_key.get(k) if k else None
            if not target:
                skipped_no_key += 1
                continue

            w_val = (item.get("cuisineType") or "").strip()
            o_val = (target.get("cuisineType") or "").strip()
            if w_val and not o_val:
                target["cuisineType"] = w_val
                new_cuisine_count += 1
                added_here += 1

        per_worker_added[wf] = added_here

    # Đánh lại STT liên tục
    for idx, item in enumerate(source_records):
        item["stt"] = idx + 1

    # Lưu atomic
    tmp = MAIN_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(source_records, f, ensure_ascii=False, indent=2)
    os.replace(tmp, MAIN_FILE)

    print("\n" + "=" * 60)
    print("✅ GỘP CUISINETYPE MỚI THÀNH CÔNG!")
    for wf, cnt in per_worker_added.items():
        print(f"   - {wf}: bổ sung {cnt} cuisineType mới")
    print(f"   - Tổng cộng thêm mới vào tệp chính {MAIN_FILE}: {new_cuisine_count}")
    if skipped_no_key:
        print(f"   - [!] Bỏ qua {skipped_no_key} bản ghi không khớp khóa URL.")
    print("=" * 60)

    # Dọn dẹp tệp tạm
    for wf in worker_files:
        try:
            if os.path.exists(wf):
                shutil.move(wf, wf + ".merged")
            done_file = wf + ".done"
            if os.path.exists(done_file):
                os.remove(done_file)
        except Exception:
            pass

def main():
    parser = argparse.ArgumentParser(description="Bộ điều phối đa luồng cào bù cuisineType")
    parser.add_argument("--workers", type=int, default=4, help="Số lượng tiến trình chạy song song (Mặc định: 4)")
    parser.add_argument("--show", action="store_true", help="Hiển thị trình duyệt Chrome khi cào (Mặc định là chạy ngầm headless)")

    args = parser.parse_args()

    if args.workers < 1:
        print("[!] Số lượng workers phải lớn hơn hoặc bằng 1. Đặt về mặc định: 4")
        args.workers = 4

    run_parallel_backfill(args.workers, args.show)

if __name__ == "__main__":
    main()
