# 🚀 Hệ Thống Cào & Xử Lý Dữ Liệu Địa Điểm Google Maps (Multi-Worker Scraper & Contact Harvester)

Hệ thống cào, làm sạch và thu hoạch dữ liệu địa điểm (Google Maps) và thông tin liên hệ (Email, Phone, Facebook, Instagram) tự động, đa tiến trình, tối ưu tốc độ với cơ chế chống trùng $O(1)$ và bộ lọc địa lý động tự động 100%.

---

## 📌 Tính Năng Nổi Bật

- ⚡ **Quét Song Song Đa Tiến Trình (Multi-Worker)**: Phân chia từ khóa và quét địa bàn ngược - xuôi xen kẽ, giúp phủ kín bản đồ nhanh gấp nhiều lần.
- 🎯 **Chống Trùng Siêu Tốc $O(1)$**: Mã hóa khóa địa điểm chuẩn (`place_id`, FID, CID), không tốn thời gian cào lại các địa điểm đã có.
- 🔮 **Bộ Lọc Địa Lý Động Tự Động 100% (Zero Maintenance)**:
  - **Tự động nhận diện Tỉnh Target**: Tự đọc dữ liệu cào về để suy đoán tỉnh bạn đang tìm (Hà Nội, TP.HCM, Đà Nẵng, Lâm Đồng...) mà không cần gõ lệnh phức tạp.
  - **Tích hợp sáp nhập trước & sau**: Nhóm Target tự động bảo toàn cả các tỉnh sáp nhập liên quan (ví dụ: nhóm Lâm Đồng tự động bảo vệ đầy đủ cả địa điểm ở **Lâm Đồng, Bình Thuận & Đắk Nông** như Đà Lạt, Phan Thiết, Mũi Né, Gia Nghĩa...).
  - **Lọc rác siêu cấp**: Tự biến 62 tỉnh thành còn lại + các nước lân cận (Lào, Campuchia, Thái Lan, Trung Quốc...) thành bộ lọc xóa rác.
  - **Chuẩn hóa 3 tầng**: Xử lý triệt để chữ hoa/thường, tiếng Việt có dấu, không dấu và viết dính liền (`ha noi` / `hanoi`, `campuchia`, `thailan`...).
- 🧹 **Tự Động Phân Loại Link MXH**: Tách riêng link Facebook, Instagram về đúng cột schema, xóa bỏ link tin nhắn (Zalo, WhatsApp) và link rút gọn.
- 🛡️ **An Toàn Dữ Liệu Tuyệt Đối**: Cơ chế **Lock File** chống ghi đè đa tiến trình và **Atomic File Write** giúp bảo vệ file dữ liệu không bao giờ bị hỏng.

---

## 🛠️ Yêu Cầu Hệ Thống & Cài Đặt

### 1. Yêu Cầu Phần Mềm
- **Python 3.9** trở lên.
- **Google Chrome** hoặc trình duyệt Chromium.

### 2. Cài Đặt Thư viện
Mở Terminal / Command Prompt tại thư mục dự án và chạy các lệnh sau:

```bash
# Cài đặt thư viện Playwright
pip install playwright

# Cài đặt trình duyệt tự động cho Playwright
playwright install chromium
```

---

## ⚙️ Hướng Dẫn Tùy Chỉnh Đơn Giản Cho Người Mới

### 1. Tùy Chỉnh Nơi Tìm Kiếm (Đổi Tỉnh Thành Cào)
Bạn **CHỈ CẦN ĐỔI QUERY TÌM KIẾM** trong file [`map_scraper_hanoi_spa.py`](file:///c:/Users/LENOVO/Downloads/python%20c%E1%BA%A3i%20ti%E1%BA%BFn/map_scraper_hanoi_spa.py) (tại hàm `build_full_query_list()`) theo các khu vực bạn muốn cào.

> 🌟 **Không cần cấu hình gì thêm**: Bộ lọc địa lý sẽ tự động phân tích query/dữ liệu cào về để tự biết bạn đang tìm ở đâu và tự điều chỉnh bộ lọc cho phù hợp!

---

### 2. Tùy Chỉnh Số Tiến Trình theo Cấu Hình Máy (`--workers`)
Tùy vào cấu hình máy tính của bạn, hãy chọn số lượng tiến trình song song phù hợp để tối ưu hiệu năng:

| Cấu Hình Máy Tính | RAM | CPU | Số Workers Đề Xuất (`--workers`) |
| :--- | :--- | :--- | :--- |
| **Máy yếu / Cơ bản** | 4GB - 8GB | 2 - 4 cores | `--workers 2` *(Khuyên dùng)* |
| **Máy trung bình** | 16GB | 6 - 8 cores | `--workers 4` |
| **Máy cấu hình cao** | 32GB+ | 8+ cores | `--workers 6` đến `--workers 8` |

> 💡 **Lưu ý**: Mỗi worker sẽ mở 1 trình duyệt ẩn. Nếu máy bị giật lag, hãy giảm số `--workers` xuống 2.

---

## 🚀 Hướng Dẫn Vận Hành Tự Động 1-Lệnh (`run.py`)

### Bước 1: Cào Địa Điểm Từ Google Maps (`--scrape`)
Chạy lệnh điều phối chính để khởi chạy các worker cào địa điểm:

```bash
python run.py --scrape --workers 4
```

> **Quy trình 100% tự động của hệ thống**:
> 1. Chạy 4 workers cào địa điểm song song từ Google Maps.
> 2. Tự động gộp dữ liệu mới vào `data.json` chính (chống trùng $O(1)$).
> 3. Tự động phân loại link Facebook/Instagram.
> 4. Tự động đoán tỉnh target ➡️ Lọc bỏ 100% rác nước ngoài (Lào, Campuchia, Thái Lan...) và các tỉnh thành ngoại phạm ➡️ Lưu thẳng vào `data.json`.

---

### Bước 2: Thu Hoạch Email & Mạng Xã Hội (`--harvest`)
Sau khi đã có danh sách địa điểm sạch trong `data.json`, chạy lệnh cào email:

```bash
python run.py --harvest --workers 4
```

---

## 🛠️ Các Lệnh Tiện Ích Độc Lập (Option)

### 1. Làm Sạch & Lọc Rác Địa Lý Độc Lập:
```bash
# Tự động đoán tỉnh target dựa trên dữ liệu data.json
python clean_data.py

# Chỉ định tỉnh target thủ công (tùy chọn)
python clean_data.py "Hà Nội"
python clean_data.py "Hồ Chí Minh"
```

### 2. Bổ Sung Loại Hình Dịch Vụ (`cuisineType`) Bị Thiếu:
```bash
python backfill_cuisine_type.py
```

### 3. Tạo File Query Loại Trừ Khu Vực Đã Cào:
```bash
python build_queries_excluding.py "Hoàn Kiếm,Cửa Nam,Ba Đình" queries_remaining.json
```

---

## 📂 Thư Mục Dự Án & File Đầu Ra (Outputs)

- **`data.json`**: File dữ liệu tổng chính (chứa đầy đủ STT, tên tiệm, địa chỉ, sđt, website, facebook, instagram, email, rating, category...).
- **`data_removed_locations.json`**: File sao lưu tự động các địa điểm rác (nước ngoài/tỉnh khác) bị bộ lọc loại ra.
- **`data.json.backup`**: File sao lưu dữ liệu tự động trước mỗi lần làm sạch.
- **`location_filter.py`**: Module CSDL từ điển địa lý Master 63 tỉnh thành Việt Nam + Nước ngoài.
- **`web_classify.py`**: Module quy chuẩn phân loại URL website/mạng xã hội.

---

## 🛡️ Cam Kết An Toàn Dữ Liệu
- Tất cả các thao tác ghi file `data.json` đều chạy qua cơ chế **Lock File (`data.json.lock`)** và **Ghi nguyên tử (`atomic_save`)**. Dù máy tính bị cúp điện đột ngột thì dữ liệu gốc của bạn cũng không bao giờ bị hỏng (corrupt).
