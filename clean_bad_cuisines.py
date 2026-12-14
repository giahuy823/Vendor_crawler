import json
import os
import shutil

DATA_FILE = "data.json"
BACKUP_FILE = "data.json.cuisine_backup"

def clean_bad_cuisines():
    if not os.path.exists(DATA_FILE):
        print(f"[!] Không tìm thấy file {DATA_FILE}")
        return

    # Tạo bản backup dữ liệu
    shutil.copy2(DATA_FILE, BACKUP_FILE)
    print(f"[*] Đã tạo file backup tại: {BACKUP_FILE}")

    with open(DATA_FILE, "r", encoding="utf-8") as f:
        records = json.load(f)

    import re
    fixed_count = 0
    trash_patterns = re.compile(
        r'^(add\b|thêm\b|suggest\b|đề xuất\b|claim\b|chỉnh sửa\b|see photos|xem ảnh)',
        re.IGNORECASE
    )
    trash_keywords = {
        "add a photo", "thêm ảnh", "add photo", "see photos", "xem ảnh",
        "add hours", "thêm giờ mở cửa", "add opening hours", "thêm giờ",
        "add website", "thêm trang web", "add a website",
        "add phone number", "thêm số điện thoại", "add place's phone number",
        "suggest an edit", "đề xuất chỉnh sửa", "claim this business"
    }

    for r in records:
        ct = r.get("cuisineType", "")
        if ct:
            ct_lower = ct.lower().strip()
            if ct_lower in trash_keywords or trash_patterns.search(ct_lower):
                r["cuisineType"] = ""  # Đưa về rỗng để backfill đi cào lại chuẩn xác
                fixed_count += 1

    if fixed_count > 0:
        tmp_file = DATA_FILE + ".tmp"
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(records, f, ensure_ascii=False, indent=2)
        os.replace(tmp_file, DATA_FILE)
        print(f"[✓] Đã dọn dẹp xong! Reset thành công {fixed_count} bản ghi bị lỗi về rỗng.")
    else:
        print("[*] Không tìm thấy bản ghi nào bị lỗi cuisineType.")

if __name__ == "__main__":
    clean_bad_cuisines()
