import json
import os
import sys
import signal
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

# Cấu hình mặc định cho từng loại hình
DEFAULT_HOTEL_FILE = "data.json"
DEFAULT_HOTEL_SCRIPT = "map_scraper_hanoi_spa.py"

DEFAULT_RESTAURANT_FILE = "data_restaurants.json"
DEFAULT_RESTAURANT_SCRIPT = "map_scraper_restaurant.py"

EMAIL_HARVESTER_SCRIPT = "email_harvester_v3.py"
LOCK_WAIT_TIMEOUT = 300      # tối đa 5 phút chờ lock được nhả trước khi bỏ cuộc
LOCK_POLL_INTERVAL = 5


# ==================== KHÓA GHI DỮ LIỆU AN TOÀN ====================
def acquire_file_lock(filepath, wait=True):
    """Cố gắng tạo file .lock tương ứng với filepath. Trả về True nếu giữ được khóa."""
    lock_file = filepath + ".lock"
    waited = 0
    while os.path.exists(lock_file):
        if not wait:
            return False
        if waited == 0:
            print(f"[!] '{filepath}' đang bị khóa bởi tiến trình khác (vd clean_data.py đang chạy). "
                  f"Đợi tối đa {LOCK_WAIT_TIMEOUT}s để merge an toàn...")
        if waited >= LOCK_WAIT_TIMEOUT:
            print(f"[!] Hết thời gian chờ khóa '{lock_file}'. BỎ merge lần này để tránh ghi đè dữ liệu.")
            print("    Dữ liệu worker vẫn còn nguyên trên đĩa, chạy lại lệnh này sau khi tiến trình kia xong.")
            return False
        time.sleep(LOCK_POLL_INTERVAL)
        waited += LOCK_POLL_INTERVAL
    try:
        with open(lock_file, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
        return True
    except Exception as e:
        print(f"[!] Không tạo được file khóa '{lock_file}': {e}")
        return False


def release_file_lock(filepath):
    """Xóa file .lock sau khi hoàn thành thao tác ghi."""
    lock_file = filepath + ".lock"
    try:
        if os.path.exists(lock_file):
            os.remove(lock_file)
    except Exception:
        pass


# ==================== NẠP MODULE SCRAPER ĐỘNG ====================
def load_maps_scraper_module(script_name):
    script_path = os.path.join(os.getcwd(), script_name)
    if os.path.exists(script_path):
        spec = importlib.util.spec_from_file_location("mapscraper_mod", script_path)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m
    return None


def get_extract_key_func(scraper_mod=None):
    if scraper_mod and hasattr(scraper_mod, "extract_unique_key"):
        return scraper_mod.extract_unique_key
    # Fallback dự phòng
    def extract_unique_key(url):
        if not url:
            return ""
        match = re.search(r'place_id=([^&]+)', url)
        return match.group(1) if match else url
    return extract_unique_key


def split_list(lst, n):
    """Chia danh sách thành n phần bằng nhau"""
    k, m = divmod(len(lst), n)
    return [lst[i*k+min(i, m):(i+1)*k+min(i+1, m)] for i in range(n)]


def prompt_target_type(action_name="cào Maps"):
    """Hiển thị menu tương tác để người dùng chọn loại hình nếu chưa truyền qua cờ lệnh."""
    print("\n" + "=" * 60)
    print(f"  BẠN MUỐN CHỌN LOẠI ĐỊA ĐIỂM NÀO ĐỂ {action_name.upper()}?")
    print(f"  [1] Khách sạn / Lưu trú (Dùng '{DEFAULT_HOTEL_SCRIPT}' -> '{DEFAULT_HOTEL_FILE}')")
    print(f"  [2] Nhà hàng / Ẩm thực  (Dùng '{DEFAULT_RESTAURANT_SCRIPT}' -> '{DEFAULT_RESTAURANT_FILE}')")
    print("=" * 60)
    try:
        choice = input("Nhập lựa chọn [1 hoặc 2] (mặc định 1): ").strip()
        if choice == "2":
            return "restaurant"
        return "hotel"
    except (KeyboardInterrupt, EOFError):
        print("\n[!] Mặc định chọn Khách sạn.")
        return "hotel"


# ==================== PHẦN 1: QUẢN LÝ CÀO MAPS (SCRAPE) ====================
def run_scrape(target_type, num_workers, show_browser, max_results=10000, custom_output=None):
    if target_type == "restaurant":
        script_name = DEFAULT_RESTAURANT_SCRIPT
        main_file = custom_output or DEFAULT_RESTAURANT_FILE
        label = "NHÀ HÀNG"
    else:
        script_name = DEFAULT_HOTEL_SCRIPT
        main_file = custom_output or DEFAULT_HOTEL_FILE
        label = "KHÁCH SẠN"

    print("=" * 60)
    print(f"  BẮT ĐẦU QUÉT {label} TỪ GOOGLE MAPS")
    print(f"  Script sử dụng: '{script_name}'")
    print(f"  Tệp dữ liệu đích: '{main_file}'")
    print("=" * 60)

    scraper_mod = load_maps_scraper_module(script_name)
    if not scraper_mod:
        print(f"[!] Không tìm thấy script '{script_name}' để quét Maps.")
        return

    extract_key = get_extract_key_func(scraper_mod)

    # Lấy toàn bộ danh sách query
    all_queries = scraper_mod.build_full_query_list()
    print(f"[*] Tổng số search queries {label.lower()}: {len(all_queries)}")

    # Chia query cho các worker
    query_parts = split_list(all_queries, num_workers)
    processes = []
    worker_files = []

    # Tạo thư mục output cho worker data
    crawl_data_folder = "crawl_data"
    links_workers_folder = "links_workers"
    flags_workers_folder = "Flag_Worker"
    os.makedirs(crawl_data_folder, exist_ok=True)
    os.makedirs(links_workers_folder, exist_ok=True)
    os.makedirs(flags_workers_folder, exist_ok=True)
    print(f"[*] Đã xác nhận các thư mục: '{crawl_data_folder}/', '{links_workers_folder}/', '{flags_workers_folder}/'")

    print(f"[*] Đang khởi chạy {num_workers} tiến trình cào {label.lower()} song song...")
    launch_options = {}
    if target_type == "restaurant":
        pending = []
        for idx, part in enumerate(query_parts, 1):
            output = os.path.join(crawl_data_folder, f"data-scraper-restaurant-{idx}.json")
            links = scraper_mod.pending_links_file(output, len(part))
            if links:
                pending.append(links)
        if pending:
            choice = scraper_mod.ask_resume_links(pending)
            launch_options["env"] = dict(os.environ, RESTAURANT_RESUME_LINKS=choice)
        if sys.platform == "win32":
            launch_options["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            launch_options["start_new_session"] = True
    elif sys.platform == "win32":
        launch_options["creationflags"] = subprocess.CREATE_NEW_CONSOLE

    try:
        for idx, queries in enumerate(query_parts):
            # Đảo ngược thứ tự cho các worker lẻ để quét xen kẽ ngược-xuôi
            if idx % 2 == 1:
                queries = queries[::-1]

            queries_file = f"map_queries_{target_type}_{idx + 1}.json"
            output_file = os.path.join(crawl_data_folder, f"data-scraper-{target_type}-{idx + 1}.json")

            with open(queries_file, "w", encoding="utf-8") as f:
                json.dump(queries, f, ensure_ascii=False, indent=2)

            # Xóa file .done cũ của worker này nếu có
            done_marker = output_file + ".done"
            if os.path.exists(done_marker):
                try:
                    os.remove(done_marker)
                except Exception:
                    pass

            worker_files.append((output_file, queries_file))

            # Command khởi chạy worker
            cmd = [sys.executable, script_name, output_file, queries_file, main_file, str(max_results)]
            if show_browser:
                cmd.append("--show-browser")

            p = subprocess.Popen(cmd, **launch_options)
            processes.append(p)
            print(f"    - Worker {idx + 1} chạy với query: {queries_file} -> {output_file}")
            time.sleep(2)

        print(f"\n[*] Đang giám sát các worker cào {label.lower()}... (Nhấn Ctrl+C để dừng và gộp ngay)")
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
            time.sleep(15)
    except KeyboardInterrupt:
        print("\n[!] Dừng cào sớm theo yêu cầu. Đang tắt các tiến trình...")
        if target_type == "restaurant":
            for p in processes:
                if p.poll() is None:
                    p.send_signal(signal.CTRL_BREAK_EVENT if sys.platform == "win32" else signal.SIGINT)
            for p in processes:
                p.wait()
            merge_scraper_results(worker_files, main_file, extract_key, label, keep_checkpoints=True)
            return
        for p in processes:
            try:
                p.terminate()
            except Exception:
                pass

    # Gộp kết quả cào Maps
    merge_scraper_results(worker_files, main_file, extract_key, label)


def merge_scraper_results(worker_files, main_file, extract_key, label="ĐỊA ĐIỂM", keep_checkpoints=False):
    if not acquire_file_lock(main_file):
        return
    try:
        _do_merge_scraper_results(worker_files, main_file, extract_key, label, keep_checkpoints)
    finally:
        release_file_lock(main_file)


def _do_merge_scraper_results(worker_files, main_file, extract_key, label, keep_checkpoints=False):
    main_records = []
    if os.path.exists(main_file):
        try:
            with open(main_file, "r", encoding="utf-8") as f:
                main_records = json.load(f)
        except Exception as e:
            print(f"[!] Lỗi đọc tệp '{main_file}': {e}. Sẽ ghi mới hoàn toàn.")

    existing_keys = set()
    for r in main_records:
        k = extract_key(r.get("url", ""))
        if k:
            existing_keys.add(k)

    added_total = 0
    skipped_duplicates = 0
    per_worker_added = {}

    for output_file, queries_file in worker_files:
        if not os.path.exists(output_file):
            continue
        try:
            with open(output_file, "r", encoding="utf-8") as f:
                worker_data = json.load(f)
        except Exception:
            continue

        added_here = 0
        for item in worker_data:
            k = extract_key(item.get("url", ""))
            if k and k in existing_keys:
                skipped_duplicates += 1
                continue

            # Đồng bộ schema
            for field in ("cuisineType", "email", "facebook", "instagram", "source"):
                item.setdefault(field, "")

            main_records.append(item)
            if k:
                existing_keys.add(k)
            added_here += 1
            added_total += 1

        per_worker_added[output_file] = added_here

    # Đánh lại số STT liên tục
    for idx, item in enumerate(main_records):
        item["stt"] = idx + 1

    # Lưu file chính (atomic write)
    tmp = main_file + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(main_records, f, ensure_ascii=False, indent=2)
    os.replace(tmp, main_file)

    print("\n" + "=" * 60)
    print(f"✅ GỘP DỮ LIỆU {label} THÀNH CÔNG VÀO '{main_file}'!")
    for wf, cnt in per_worker_added.items():
        print(f"   - {wf}: thêm {cnt} địa điểm mới")
    print(f"   - Bỏ qua trùng lặp (chống trùng chéo): {skipped_duplicates}")
    print(f"   - Tổng số địa điểm hiện tại trong {main_file}: {len(main_records)}")
    print("=" * 60)

    if keep_checkpoints:
        return

    # Dọn dẹp tệp tạm
    for output_file, queries_file in worker_files:
        try:
            if os.path.exists(output_file):
                shutil.move(output_file, output_file + ".merged")
            if os.path.exists(queries_file):
                os.remove(queries_file)
            done_file = output_file + ".done"
            if os.path.exists(done_file):
                os.remove(done_file)
        except Exception:
            pass


# ==================== PHẦN 2: QUẢN LÝ CÀO EMAIL (HARVEST) ====================
def run_harvest(target_type, num_workers, show_browser, custom_output=None):
    if target_type == "restaurant":
        main_file = custom_output or DEFAULT_RESTAURANT_FILE
        script_name = DEFAULT_RESTAURANT_SCRIPT
        label = "NHÀ HÀNG"
    else:
        main_file = custom_output or DEFAULT_HOTEL_FILE
        script_name = DEFAULT_HOTEL_SCRIPT
        label = "KHÁCH SẠN"

    print("=" * 60)
    print(f"  BẮT ĐẦU QUY TRÌNH CÀO EMAIL CHO {label}")
    print(f"  Tệp dữ liệu nguồn: '{main_file}'")
    print("=" * 60)

    scraper_mod = load_maps_scraper_module(script_name)
    extract_key = get_extract_key_func(scraper_mod)

    if not os.path.exists(main_file):
        print(f"[!] Không tìm thấy tệp {main_file}. Cần quét địa điểm trước.")
        return

    with open(main_file, "r", encoding="utf-8") as f:
        records = json.load(f)

    # Lọc ra các dòng thiếu email
    missing = [r for r in records if not r.get("email") or r["email"].strip() == ""]
    print(f"[*] Tổng số địa điểm: {len(records)}")
    print(f"[*] Số địa điểm thiếu email cần quét: {len(missing)}")

    if not missing:
        print("[*] Tất cả các địa điểm đã có email. Kết thúc!")
        return

    # Chia dữ liệu cho các worker
    partitions = split_list(missing, num_workers)
    processes = []
    worker_files = []

    print(f"[*] Đang khởi chạy {num_workers} luồng trình duyệt song song cào email...")
    for idx, part in enumerate(partitions):
        # Đảo ngược thứ tự quét cho các worker lẻ
        if idx % 2 == 1:
            part = part[::-1]

        filename = f"data_worker_{target_type}_{idx + 1}.json"
        log_name = f"harvester_worker_{target_type}_{idx + 1}.log"

        with open(filename, "w", encoding="utf-8") as f:
            json.dump(part, f, ensure_ascii=False, indent=2)

        # Xóa file .done cũ của worker này nếu có
        done_marker = filename + ".done"
        if os.path.exists(done_marker):
            try:
                os.remove(done_marker)
            except Exception:
                pass

        worker_files.append(filename)

        # Command chạy harvester
        cmd = [sys.executable, EMAIL_HARVESTER_SCRIPT, filename, log_name]
        if show_browser:
            cmd.append("--show-browser")

        p = subprocess.Popen(cmd, creationflags=subprocess.CREATE_NEW_CONSOLE if sys.platform == 'win32' else 0)
        processes.append(p)
        print(f"    - Worker {idx + 1} chạy với tệp: {filename} -> log: {log_name}")
        time.sleep(2)

    print("\n[*] Đang giám sát các worker cào email... (Nhấn Ctrl+C để dừng và gộp kết quả hiện tại)")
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
            try:
                p.terminate()
            except Exception:
                pass

    # Gộp kết quả cào email
    merge_harvest_results(worker_files, main_file, extract_key, label)


def merge_harvest_results(worker_files, main_file, extract_key, label="ĐỊA ĐIỂM"):
    if not acquire_file_lock(main_file):
        return
    try:
        _do_merge_harvest_results(worker_files, main_file, extract_key, label)
    finally:
        release_file_lock(main_file)


def _do_merge_harvest_results(worker_files, main_file, extract_key, label):
    if not os.path.exists(main_file):
        return

    with open(main_file, "r", encoding="utf-8") as f:
        source_records = json.load(f)

    # Lập chỉ mục theo URL
    by_key = {}
    for r in source_records:
        k = extract_key(r.get("url", ""))
        if k:
            by_key[k] = r

    new_emails_count = 0
    skipped_no_key = 0
    fields_to_merge = ("email", "phone", "website", "address", "facebook", "instagram", "cuisineType", "source")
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

            for field in fields_to_merge:
                w_val = (item.get(field) or "").strip()
                o_val = (target.get(field) or "").strip()
                if w_val and not o_val:
                    target[field] = w_val
                    if field == "email":
                        new_emails_count += 1
                        added_here += 1

        per_worker_added[wf] = added_here

    # Đánh lại STT liên tục
    for idx, item in enumerate(source_records):
        item["stt"] = idx + 1

    # Lưu atomic
    tmp = main_file + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(source_records, f, ensure_ascii=False, indent=2)
    os.replace(tmp, main_file)

    print("\n" + "=" * 60)
    print(f"✅ GỘP EMAIL MỚI CHO {label} THÀNH CÔNG VÀO '{main_file}'!")
    for wf, cnt in per_worker_added.items():
        print(f"   - {wf}: bổ sung {cnt} email mới")
    print(f"   - Tổng cộng thêm mới vào tệp chính {main_file}: {new_emails_count}")
    if skipped_no_key:
        print(f"   - ⚠️  Bỏ qua {skipped_no_key} bản ghi không khớp được khóa URL ổn định.")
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


# ==================== MAIN ORCHESTRATOR ====================
def main():
    parser = argparse.ArgumentParser(description="Bộ điều phối đa luồng Google Maps Scraper & Email Harvester (Hỗ trợ Khách sạn & Nhà hàng)")
    parser.add_argument("--scrape", action="store_true", help="Chạy quét địa điểm mới từ Google Maps")
    parser.add_argument("--harvest", action="store_true", help="Chạy cào bổ sung email")
    parser.add_argument("--type", choices=["hotel", "restaurant"], default=None, help="Chọn loại: 'hotel' (Khách sạn) hoặc 'restaurant' (Nhà hàng)")
    parser.add_argument("--hotel", action="store_true", help="Chỉ định cào Khách sạn")
    parser.add_argument("--restaurant", action="store_true", help="Chỉ định cào Nhà hàng")
    parser.add_argument("--workers", type=int, default=2, help="Số lượng tiến trình chạy song song (Mặc định: 2)")
    parser.add_argument("--show", action="store_true", help="Hiển thị trình duyệt Chrome khi cào (Mặc định: chạy ngầm headless)")
    parser.add_argument("--max-results", type=int, default=100000, help="Số lượng địa điểm tối đa mỗi worker cần thu thập (Mặc định: 10000)")
    parser.add_argument("--output", type=str, default=None, help="Tùy chỉnh file dữ liệu chính (mặc định: data.json cho hotel, data_restaurants.json cho restaurant)")

    args = parser.parse_args()

    # Xác định loại địa điểm (hotel hoặc restaurant)
    target_type = None
    if args.restaurant:
        target_type = "restaurant"
    elif args.hotel:
        target_type = "hotel"
    elif args.type:
        target_type = args.type

    # Kiểm tra số lượng worker
    if args.workers < 1:
        print("[!] Số lượng workers phải lớn hơn hoặc bằng 1. Đặt về mặc định: 2")
        args.workers = 2

    is_scrape = args.scrape
    is_harvest = args.harvest

    # Nếu người dùng không chỉ định --scrape hay --harvest, hỏi tương tác
    if not is_scrape and not is_harvest:
        print("\n" + "=" * 60)
        print("  BỘ ĐIỀU PHỐI SCRAPER & HARVESTER")
        print("  [1] Quét địa điểm mới từ Google Maps (--scrape)")
        print("  [2] Cào bổ sung Email cho dữ liệu đã có (--harvest)")
        print("=" * 60)
        try:
            act_choice = input("Nhập hành động [1 hoặc 2] (mặc định 1): ").strip()
            if act_choice == "2":
                is_harvest = True
            else:
                is_scrape = True
        except (KeyboardInterrupt, EOFError):
            is_scrape = True

    action_label = "cào Maps" if is_scrape else "cào Email"

    # Nếu chưa truyền loại hình qua cờ lệnh, hỏi tương tác
    if not target_type:
        target_type = prompt_target_type(action_label)

    # Thực thi hành động
    if is_scrape:
        run_scrape(target_type, args.workers, args.show, args.max_results, args.output)
    else:
        run_harvest(target_type, args.workers, args.show, args.output)


if __name__ == "__main__":
    main()
