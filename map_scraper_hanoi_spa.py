import sys
import time
import json
import re
import os
import signal
from urllib.parse import unquote

# Cấu hình hiển thị đúng tiếng Việt UTF-8 trên Terminal Windows
if sys.platform.startswith('win'):
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except AttributeError:
        pass

from playwright.sync_api import sync_playwright

# ==================== CẤU HÌNH TRÌNH DUYỆT ĐĂNG NHẬP ====================
USE_MY_CHROME_PROFILE = False  # Đổi thành True để dùng Chrome thật đã đăng nhập của bạn (Lưu ý: Phải đóng Chrome trước khi chạy)
# NHỚ ĐỔI đường dẫn này thành profile Chrome thật của MÁY ANH (thay "TENUSER" bằng tên user Windows của anh)
CHROME_PROFILE_PATH = r"C:\Users\TENUSER\AppData\Local\Google\Chrome\User Data"

CHECKPOINT_EVERY = 10  # Lưu checkpoint sau mỗi N địa điểm đã quét chi tiết, tránh mất dữ liệu nếu crash giữa chừng

LINKS_FOLDER = "links_workers"
CRAWL_FOLDER = "crawl_data"
LINKS_SAVE_EVERY = 10  # Lưu links ra file mỗi N links mới tìm được, phòng crash mất dữ liệu
FLAGS_FOLDER = "Flag_Worker"
FLAG_SAVE_EVERY_LINKS = 10  # Lưu cờ và checkpoint mỗi N links đã xử lý ở Bước 2

# ==================== XỬ LÝ CTRL+C AN TOÀN ====================
_interrupted = False
_interrupt_count = 0

def _ctrl_c_handler(signum, frame):
    global _interrupted, _interrupt_count
    _interrupt_count += 1
    _interrupted = True
    if _interrupt_count >= 2:
        print(f"\n[!] Ctrl+C lần 2 - Thoát ngay!")
        sys.exit(1)
    print(f"\n[!] Ctrl+C! Đang hoàn thành thao tác hiện tại và lưu dữ liệu... (nhấn lần nữa để thoát ngay)")


def extract_place_id(url):
    """Trích xuất place_id từ URL"""
    match = re.search(r'place_id=([^&]+)', url)
    return match.group(1) if match else None


def extract_unique_key(url):
    """
    Trích xuất khóa định danh duy nhất của địa điểm từ Google Maps URL để so sánh trùng lặp.
    Hỗ trợ cả Link chia sẻ (query_place_id=ChIJ...) và Link trực tiếp chứa mã FID/CID (!1s0x...:0x...).
    """
    if not url:
        return ""
    match_place_id = re.search(r'query_place_id=([^&]+)', url)
    if match_place_id:
        return match_place_id.group(1)
    match_place_id_2 = re.search(r'place_id=([^&]+)', url)
    if match_place_id_2:
        return match_place_id_2.group(1)
    match_fid = re.search(r'!1s(0x[0-9a-fA-F]+:0x[0-9a-fA-F]+)', url)
    if match_fid:
        return match_fid.group(1)
    match_cid = re.search(r'!1s([0x0-9a-fA-F]+)', url)
    if match_cid:
        return match_cid.group(1)
    normalized = url.split('?')[0].split('&')[0]
    normalized = re.sub(r'/@[0-9.-]+,[0-9.-]+,[0-9a-zA-Z.]+', '', normalized)
    return normalized


def clean_text(text):
    """Loại bỏ các ký tự xuống dòng, khoảng trắng thừa, ký tự ẩn và các icon đặc biệt (\ue000-\uf8ff)"""
    if not text:
        return ""
    cleaned = re.sub(r'[\u200e\u200f\u200b\ufeff\n\r\t\ue000-\uf8ff]', '', text)
    return cleaned.strip()


# ==================== TỪ KHÓA LỌC LOẠI HÌNH LƯU TRÚ ====================
# Chỉ lấy những địa điểm có tên/loại hình chứa các chữ được cho phép:
INCLUDE_KEYWORDS = [
    "hotel",
    "khách sạn", "khach san",
    "bungalow",
    "boutique hotel",
    "boutique",
    "homestay", "home stay", "home-stay",
    "resort",
    "novotel",
    "retreat",
    "villa", "villas",
    # Mở rộng cho căn hộ dịch vụ cao cấp, condotel, residence, lodge:
    "serviced apartment", "căn hộ dịch vụ", "căn hộ khách sạn", "căn hộ du lịch",
    "apartment hotel", "aparthotel",
    "residence", "residences", "condotel", "suites",
    "ecolodge", "lodge", "onsen",
    "lodging", "nơi lưu trú", "cơ sở lưu trú",
    "motel", "hostel", "inn"
]

EXCLUDE_CATEGORIES = [
    "village hall",
    # 1. Cơ quan, Công ty & Dịch vụ thương mại không lưu trú
    "corporate office",
    "company",
    "business center",
    "holding company",
    "real estate agency",
    "real estate agents",
    "travel agency",
    "tour agency",
    "logistics service",
    "construction company",
    "software company",
    "manufacturer",
    "warehouse",

    # 2. Thú cưng & Chăm sóc động vật
    "pet groomer",
    "pet sitter",
    "pet store",
    "pet supply store",
    "veterinarian",
    "veterinary care",
    "animal hospital",
    "pet boarding service",
    "dog trainer",
    "pet trainer",
    "aquarium shop",

    # 3. Điểm tham quan, Giải trí & Giáo dục
    "tourist attraction",
    "theme park",
    "ecological park",
    "hotel management school",

    # 4. Spa, Làm đẹp & Ăn uống không lưu trú
    "massage spa",
    "restaurant",
    "vietnamese restaurant"
]

# Loại bỏ triệt để những địa điểm rác (Nhà trọ / Nhà khách / Dịch vụ thú cưng / Massage / Nông trại / Cơ quan / ...):
EXCLUDE_KEYWORDS = [
    # 1. Loại hình lưu trú bị loại trừ (nhà trọ, nhà khách, nhà nghỉ, ...)
    "nhà trọ", "nha tro",
    "phòng trọ", "phong tro",
    "dãy trọ", "day tro",
    "khu trọ", "khu tro",
    "nhà trọ sinh viên", "nha tro sinh vien",
    "phòng trọ sinh viên", "phong tro sinh vien",
    "nhà trọ bình dân", "nha tro binh dan",
    "cho thuê phòng trọ", "cho thue phong tro",
    "cho thuê phòng", "cho thue phong",
    "boarding house", "room for rent",
    "ký túc xá", "ky tuc xa", "kí túc xá", "ki tuc xa", "ktx",
    "dorm", "dormitory",

    "nhà nghỉ", "nha nghi",
    "farmstay", "farm stay", "farm-stay",
    "campground", "camping", "glamping", "cắm trại", "cam trai",
    "bed & breakfast", "bed and breakfast", "b&b",
    "capsule hotel", "capsule",

    # 2. Chăm sóc thú cưng / Chó mèo / Thú y
    "chó mèo", "cho meo",
    "thú cưng", "thu cung",
    "thú y", "thu y", "bác sĩ thú y", "bac si thu y",
    "phòng khám thú y", "phong kham thu y", "bệnh viện thú y", "benh vien thu y",
    "khách sạn thú cưng", "khach san thu cung",
    "khách sạn chó mèo", "khach san cho meo",
    "pet hotel", "pet grooming", "pet groomer", "pet sitter",
    "cat grooming", "dog grooming", "cat hotel", "dog hotel",
    "pet shop", "pet store", "pet care", "pet clinic",
    "cat cafe", "cafe mèo", "cafe cho", "cà phê thú cưng",
    "cắt tỉa lông", "cat tia long", "spa thú cưng", "spa thu cung",
    "tắm chó", "tam cho", "tắm mèo", "tam meo",
    "phụ kiện thú cưng", "thức ăn thú cưng",
    "trại chó", "trai cho", "trại mèo", "trai meo", "bán chó", "ban cho", "bán mèo", "ban meo",

    # 3. Dịch vụ làm đẹp / Massage / Karaoke / Giải trí
    "massage", "mát xa", "mat xa",
    "xông hơi", "xong hoi",
    "dưỡng sinh", "duong sinh",
    "ráy tai", "ray tai",
    "gội đầu", "goi dau",
    "thẩm mỹ viện", "tham my vien",
    "karaoke", "hát cho nhau nghe",
    "vũ trường", "bida", "billiards",

    # 4. Nông trại / Chăn nuôi / Trại giống
    "trại gà", "trai ga",
    "trại heo", "trai heo",
    "trại bò", "trai bo",
    "trại vịt", "trai vit",
    "trại nấm", "trai nam",
    "trại cá", "trai ca",
    "trại giống", "trai ong",
    "cơ sở sản xuất", "xưởng", "nhà máy", "kho hàng",

    # 5. Địa danh hành chính / Tổ dân phố / Cơ quan công quyền rác
    "tổ 1", "tổ 2", "tổ 3", "tổ 4", "tổ 5", "tổ 6", "tổ 7", "tổ 8", "tổ 9", "tổ 10",
    "tổ 11", "tổ 12", "tổ 13", "tổ 14", "tổ 15", "tổ 16", "tổ 17", "tổ 18", "tổ 19", "tổ 20",
    "tổ dân phố", "to dan pho", "khu phố", "khu dân cư",
    "nhà văn hóa", "nha van hoa",
    "hợp tác xã", "hop tac xa", "htx",
    "trạm y tế", "tram y te", "bệnh viện", "phòng khám", "nhà thuốc", "hiệu thuốc",
    "ủy ban", "uy ban", "ubnd", "hội đồng nhân dân",
    "công an", "chi cục", "bưu điện", "ngân hàng", "trạm điện", "nghĩa trang",
    "trường học", "truong hoc", "trường mầm non", "trường tiểu học", "trường thcs", "trường thpt", "trường đại học", "cao đẳng", "học viện", "hotel management school",

    # 6. Công ty / Doanh nghiệp / Cửa hàng / Bất động sản
    "corporate office", "văn phòng", "trụ sở",
    "công ty", "cong ty", "cty", "tnhh", "cổ phần", "co phan", "jsc", "xí nghiệp", "xi nghiep",
    "doanh nghiệp", "doanh nghiep", "tổng công ty", "tong cong ty", "văn phòng đại diện", "van phong dai dien",
    "chi nhánh công ty", "chi nhanh cong ty", "tập đoàn", "tap doan",
    "bất động sản", "bat dong san", "môi giới", "moi gioi", "địa ốc", "dia oc",
    "đại lý du lịch", "dai ly du lich", "tour operator", "bán vé tour",
    "thiết kế thi công", "xây dựng", "xay dung", "nội thất", "noi that",
    "tạp hóa", "siêu thị", "chợ ", "tiệm bách hóa", "showroom", "tiệm may", "giặt là", "giặt ủi", "cầm đồ",
    "garage", "sửa xe", "rửa xe", "vật liệu xây dựng",
    "quán ăn", "quán nhậu", "quán bún", "quán phở", "quán cơm", "trà sữa", "cà phê", "cafe"
]

def extract_title_from_url(url):
    """
    Trích xuất tên địa điểm trực tiếp từ đường dẫn Google Maps URL làm dự phòng khẩn cấp
    khi trang load chậm hoặc DOM bị lỗi/không lấy được h1.
    Ví dụ: /maps/place/Le+Journey+Elegance+Cruise/... -> Le Journey Elegance Cruise
    """
    if not url:
        return ""
    match = re.search(r'/maps/place/([^/@?]+)', url)
    if match:
        raw_name = unquote(match.group(1)).replace('+', ' ')
        return clean_text(raw_name)
    return ""


def is_accommodation(title, category):
    """
    Bộ lọc loại hình lưu trú nghiêm ngặt:
    1. BƯỚC 1: Loại bỏ nếu category là loại hình bị cấm (Guest house, Campground, Pet groomer, Massage spa, Restaurant...)
    2. BƯỚC 2: Loại bỏ nếu chứa từ khóa cấm/rác trong title hoặc category (nhà trọ, nhà khách, nhà nghỉ, massage, chó mèo...)
    3. BƯỚC 3: Loại bỏ tiêu đề quá ngắn (<= 2 ký tự) hoặc tiêu đề rác (N/A, Add website...)
    4. BƯỚC 4: Kiểm tra từ khóa hợp lệ (hotel, khách sạn, resort, villa, retreat, bungalow...) -> GIỮ LẠI
    """
    if not title:
        return False
    
    title_clean = title.strip()
    title_lower = title_clean.lower()
    cat_lower = (category or "").lower().strip()
    full_text = f"{title_lower} {cat_lower}"

    # 1. BƯỚC 1: LOẠI BỎ nếu Category thuộc loại hình bị cấm
    for ex_cat in EXCLUDE_CATEGORIES:
        if ex_cat in cat_lower:
            return False

    # 2. BƯỚC 2: LOẠI BỎ nếu chứa từ khóa cấm/rác trong tiêu đề hoặc loại hình
    for ex_kw in EXCLUDE_KEYWORDS:
        if ex_kw in title_lower or ex_kw in cat_lower:
            return False

    # 3. BƯỚC 3: LOẠI BỎ tiêu đề không hợp lệ / quá ngắn
    if len(title_clean) <= 2 or title_lower in ["n/a", "add website", "google maps", "xem thêm"]:
        return False

    # 4. BƯỚC 4: Kiểm tra từ khóa hợp lệ (Khách sạn, Resort, Villa, Bungalow, ...)
    for inc_kw in INCLUDE_KEYWORDS:
        if inc_kw in full_text:
            return True

    return False


def extract_category(page):
    """
    Lấy category/loại hình tiệm/khách sạn hiển thị ngay dưới tên tiệm trên Google Maps.
    Ưu tiên tìm trong container header (ngay dưới H1) để tránh nhặt nhầm nút Add hours / Add a photo ở chân trang.
    """
    try:
        page.wait_for_selector('div.LBgpqf, div.skqShb, div.TIHn2, button[jsaction*="category"]', timeout=3000)
    except Exception:
        pass

    # Bộ lọc rác giao diện (cả tiếng Anh lẫn tiếng Việt): nút đóng góp, nút thêm thông tin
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

    # Ưu tiên các selector nằm TRONG khối Header (dưới H1)
    selectors = [
        'div.LBgpqf .mgr77e',                            # Category khách sạn (5-star hotel, Resort hotel, Serviced apartment...)
        'div.skqShb .mgr77e',
        'div.TIHn2 .mgr77e',
        'div.LBgpqf button[jsaction*="category"]',       # Standard place category button trong header
        'div.skqShb button[jsaction*="category"]',
        'div.TIHn2 button[jsaction*="category"]',
        'button[jsaction*="category"]',                  # Fallback nếu container đổi class
        'button[jsaction*="pane.rating.category"]',
        '.mgr77e',                                       # Fallback .mgr77e nếu không nằm trong header chuẩn
        'div.LBgpqf button',
    ]
    for sel in selectors:
        try:
            elements = page.locator(sel).all()
            for el in elements:
                text = clean_text(el.inner_text())
                # Loại bỏ ký tự phân cách như dấu chấm tròn ở đầu (ví dụ: "· 5-star hotel" -> "5-star hotel")
                text = re.sub(r'^[·\s•.-]+', '', text).strip()
                if not text:
                    continue
                # Bỏ qua nếu chỉ là số hoặc sao rating (vd "4.4", "★★★★")
                if re.match(r'^[\d.,\s★]+$', text):
                    continue
                text_lower = text.lower().strip()
                if text_lower in trash_keywords or trash_patterns.search(text_lower):
                    continue
                if len(text) > 50:
                    continue
                return text
        except Exception:
            continue
    return ""


def atomic_save(all_results, output_file):
    """Ghi file dạng atomic (ghi tạm rồi rename) để tránh hỏng file nếu bị ngắt giữa chừng."""
    tmp_file = output_file + ".tmp"
    with open(tmp_file, 'w', encoding='utf-8') as f:
        json.dump(all_results, f, ensure_ascii=False, indent=2)
    os.replace(tmp_file, output_file)


def setup_maps_resource_blocking(context):
    """Chặn tải hình ảnh, font, media và tracking scripts để tăng tốc tải trang Google Maps."""
    def block_resources(route):
        try:
            resource_type = route.request.resource_type
            url = route.request.url.lower()
            if resource_type in ["image", "font", "media"]:
                route.abort()
            elif any(track in url for track in ["google-analytics", "doubleclick", "googleadservices", "facebook.net"]):
                route.abort()
            else:
                route.continue_()
        except Exception:
            pass
    context.route("**/*", block_resources)


def get_links_file_path(output_file):
    """Lấy đường dẫn file lưu links dựa trên tên file output."""
    os.makedirs(LINKS_FOLDER, exist_ok=True)
    match = re.search(r'(\d+)', os.path.basename(output_file))
    worker_id = match.group(1) if match else "1"
    return os.path.join(LINKS_FOLDER, f"links_worker{worker_id}.json")


def save_links_atomic(place_urls, links_file):
    """Lưu danh sách links đã thu thập vào file (atomic write)."""
    tmp = links_file + ".tmp"
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(place_urls, f, ensure_ascii=False, indent=2)
    os.replace(tmp, links_file)




def load_saved_links(links_file, session_keys):
    """Tải toàn bộ links đã lưu trước đó để tiếp tục. Nạp session_keys để chống trùng lặp."""
    if not os.path.exists(links_file):
        return []
    try:
        with open(links_file, 'r', encoding='utf-8') as f:
            saved_urls = json.load(f)
        for url in saved_urls:
            key = extract_unique_key(url)
            if key:
                session_keys.add(key)
        print(f"[*] 🔄 Tải lại {len(saved_urls)} links từ phiên trước trong '{links_file}'.")
        return saved_urls
    except Exception as e:
        print(f"[!] Lỗi đọc file links cũ '{links_file}': {e}")
        return []


def get_flag_file_path(output_file):
    """Lấy đường dẫn file cờ dựa trên tên file output (ví dụ: Flag_Worker/flag_worker1.json)."""
    os.makedirs(FLAGS_FOLDER, exist_ok=True)
    match = re.search(r'(\d+)', os.path.basename(output_file))
    worker_id = match.group(1) if match else "1"
    return os.path.join(FLAGS_FOLDER, f"flag_worker{worker_id}.json")


def load_worker_flag(flag_file, default_worker_id="1"):
    """Đọc cờ của worker nếu tồn tại, nếu không khởi tạo cấu trúc mặc định."""
    if os.path.exists(flag_file):
        try:
            with open(flag_file, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            print(f"[!] Lỗi đọc file cờ '{flag_file}': {e}. Sẽ dùng cấu trúc cờ mặc định.")
    return {
        "worker_id": default_worker_id,
        "current_step": "step_1_collect_links",
        "step_1": {
            "last_query_index": -1,
            "last_query_text": "",
            "total_queries": 0,
            "total_links_collected": 0,
            "completed": False
        },
        "step_2": {
            "last_link_index": -1,
            "last_link_url": "",
            "total_links": 0,
            "total_saved_records": 0,
            "completed": False
        },
        "processed_keys": [],
        "updated_at": ""
    }


def save_worker_flag(flag_data, flag_file):
    """Lưu cờ an toàn (atomic write: ghi tạm rồi rename) để tránh hỏng file nếu ngắt đột ngột."""
    import datetime
    os.makedirs(os.path.dirname(flag_file), exist_ok=True)
    flag_data["updated_at"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    tmp = flag_file + ".tmp"
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(flag_data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, flag_file)


def scrape_google_maps_multi(queries, max_results=10000, output_file="hotels.json", extra_dedupe_files=None):
    results = []
    place_urls = []
    session_keys = set()  # khóa định danh của các link đã thu thập TRONG LẦN CHẠY NÀY, chống trùng giữa các khu vực khác nhau

    # QUAN TRỌNG: xóa cờ .done CŨ (nếu còn sót từ lần chạy trước) ngay khi bắt đầu
    stale_marker = output_file + ".done"
    if os.path.exists(stale_marker):
        try:
            os.remove(stale_marker)
            print(f"[*] Đã xóa cờ hoàn thành CŨ '{stale_marker}' từ lần chạy trước.")
        except Exception as e:
            print(f"[!] Không xóa được cờ .done cũ: {e}")

    # 1. Đọc danh sách cũ từ CHÍNH file output này (nếu đã từng chạy trước đó)
    existing_records = []
    existing_keys = set()
    if os.path.exists(output_file):
        try:
            with open(output_file, 'r', encoding='utf-8') as f:
                existing_records = json.load(f)
                for r in existing_records:
                    if "url" in r:
                        key = extract_unique_key(r["url"])
                        if key:
                            existing_keys.add(key)
            print(f"[*] Tìm thấy file dữ liệu cũ '{output_file}' với {len(existing_records)} kết quả.")
            print("[*] Sẽ tự động loại trừ trùng lặp dựa trên GOOGLE MAPS URL (O(1) Check).")
        except Exception as e:
            print(f"[!] Lỗi khi đọc file cũ: {e}. Sẽ tiến hành tạo mới.")

    # 1b. Đọc THÊM các file khác để lấy khóa định danh chống trùng lặp
    for extra_file in (extra_dedupe_files or []):
        if extra_file == output_file:
            continue
        if os.path.exists(extra_file):
            try:
                with open(extra_file, 'r', encoding='utf-8') as f:
                    extra_data = json.load(f)
                added_keys = 0
                for r in extra_data:
                    if "url" in r:
                        key = extract_unique_key(r["url"])
                        if key and key not in existing_keys:
                            existing_keys.add(key)
                            added_keys += 1
                print(f"[*] Đã đọc thêm '{extra_file}' ({len(extra_data)} bản ghi, +{added_keys} khóa mới) để chống trùng lặp.")
            except Exception as e:
                print(f"[!] Lỗi khi đọc file chống trùng phụ '{extra_file}': {e}")

    # ==================== THIẾT LẬP THƯ MỤC, KHÔI PHỤC LINKS & CỜ ====================
    output_dir = os.path.dirname(output_file)
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)
        print(f"[*] Đã tạo/xác nhận thư mục output: {output_dir}/")

    # Xác định worker_id và file cờ Flag_Worker
    match = re.search(r'(\d+)', os.path.basename(output_file))
    worker_id = match.group(1) if match else "1"
    flag_file = get_flag_file_path(output_file)
    flag_data = load_worker_flag(flag_file, default_worker_id=worker_id)
    step_1_info = flag_data.setdefault("step_1", {})
    step_2_info = flag_data.setdefault("step_2", {})
    processed_keys_set = set(flag_data.get("processed_keys", []))

    # Nạp các key đã có từ file kết quả vào processed_keys_set
    for r in existing_records:
        if "url" in r:
            k = extract_unique_key(r["url"])
            if k:
                processed_keys_set.add(k)

    links_file = get_links_file_path(output_file)
    saved_links = load_saved_links(links_file, session_keys)
    if saved_links:
        place_urls.extend(saved_links)
        print(f"[*] Đã khôi phục {len(saved_links)} links từ phiên trước trong '{links_file}'.")

    last_links_saved_count = len(place_urls)

    # Kiểm tra trạng thái Bước 1 từ cờ
    step_1_completed = step_1_info.get("completed", False)
    start_q_index = step_1_info.get("last_query_index", -1) + 1
    if start_q_index < 0:
        start_q_index = 0

    if start_q_index >= len(queries):
        step_1_completed = True
        step_1_info["completed"] = True
        flag_data["current_step"] = "step_2_crawl_details"
        flag_data["processed_keys"] = list(processed_keys_set)
        save_worker_flag(flag_data, flag_file)

    print(f"\n{'='*60}")
    print(f"  BẮT ĐẦU QUY TRÌNH SCRAPER (Worker {worker_id})")
    print(f"  Tổng số queries Bước 1: {len(queries)}")
    print(f"  Tổng links hiện có: {len(place_urls)} | Đã lưu: {len(existing_records)} địa điểm")
    print(f"  Tự động lưu cờ và checkpoint mỗi {FLAG_SAVE_EVERY_LINKS} links ở Bước 2")
    print(f"  Chế độ tối ưu: chặn tải ảnh/font/media")
    print(f"{'='*60}")

    if step_1_completed:
        print(f"  [Flag_Worker] Cờ Worker {worker_id}: Bước 1 đã hoàn tất ({len(place_urls)} links) → Bỏ qua thu thập, crawl chi tiết ngay!")
    else:
        if start_q_index > 0:
            last_q_name = step_1_info.get('last_query_text', '')
            print(f"  [Flag_Worker] Cờ Worker {worker_id}: Phục hồi Bước 1 từ query #{start_q_index + 1}/{len(queries)}: '{queries[start_q_index]}'")
            print(f"  (Đã hoàn thành {start_q_index} query trước đó, query gần nhất: '{last_q_name}')")

    # Đăng ký handler Ctrl+C để lưu dữ liệu an toàn trước khi thoát
    global _interrupted, _interrupt_count
    _interrupted = False
    _interrupt_count = 0
    old_signal_handler = signal.signal(signal.SIGINT, _ctrl_c_handler)

    show_browser = "--show-browser" in sys.argv
    headless_mode = not show_browser

    with sync_playwright() as p:
        if USE_MY_CHROME_PROFILE:
            print(f"Đang mở Google Chrome tại đường dẫn: {CHROME_PROFILE_PATH} (Headless={headless_mode})...")
            context = p.chromium.launch_persistent_context(
                CHROME_PROFILE_PATH,
                channel="chrome",
                headless=headless_mode
            )
            page = context.pages[0] if context.pages else context.new_page()
        else:
            print(f"[*] Đang sử dụng trình duyệt chạy ngầm (Headless={headless_mode})...")
            browser = p.chromium.launch(headless=headless_mode)
            context = browser.new_context()
            page = context.new_page()

        # Tối ưu: chặn tải hình ảnh, font, media không cần thiết để tăng tốc
        setup_maps_resource_blocking(context)
        print(f"[*] Đã bật chế độ tối ưu tốc độ (chặn ảnh/font/media)")

        # ==================== BƯỚC 1: THU THẬP LINKS THEO QUERY ====================
        if not step_1_completed:
            for q_index in range(start_q_index, len(queries)):
                if _interrupted:
                    break
                query = queries[q_index]

                target_new_results_count = max_results - len(results)
                if target_new_results_count <= 0 or len(place_urls) >= target_new_results_count:
                    step_1_info["completed"] = True
                    flag_data["current_step"] = "step_2_crawl_details"
                    flag_data["processed_keys"] = list(processed_keys_set)
                    save_worker_flag(flag_data, flag_file)
                    break

                print(f"\n  [{q_index + 1}/{len(queries)}] Đang quét: {query}")
                search_url = f"https://www.google.com/maps/search/{query.replace(' ', '+')}"
                goto_success = False
                for retry in range(3):
                    if _interrupted:
                        break
                    try:
                        page.goto(search_url, wait_until="domcontentloaded", timeout=20000)
                        goto_success = True
                        break
                    except Exception as goto_q_err:
                        if retry < 2:
                            print(f"  [!] ⚠️ Timeout/lỗi tải query '{query}' (20s), đang thử lại ({retry + 2}/3)...")
                            time.sleep(2)
                        else:
                            print(f"  [!] ⚠️ Timeout tải trang tìm kiếm query '{query}' sau 3 lần thử (20s): {goto_q_err}")
                if not goto_success:
                    step_1_info["last_query_index"] = q_index
                    step_1_info["last_query_text"] = query
                    step_1_info["total_queries"] = len(queries)
                    step_1_info["total_links_collected"] = len(place_urls)
                    save_worker_flag(flag_data, flag_file)
                    continue
                time.sleep(2)

                try:
                    page.wait_for_selector('div[role="feed"]', timeout=8000)
                except Exception:
                    pass

                no_change_count = 0
                last_count = len(place_urls)

                while len(place_urls) < target_new_results_count:
                    if _interrupted:
                        break
                    links = page.locator('a[href*="/maps/place/"]').all()
                    for link in links:
                        try:
                            href = link.get_attribute('href')
                            if not href:
                                continue
                            key = extract_unique_key(href)
                            if key and (key in existing_keys or key in session_keys or key in processed_keys_set):
                                continue
                            # Lọc sớm nếu tên trên URL đã chứa từ khóa bị cấm (nhà trọ, nhà khách, nhà nghỉ...)
                            url_title = extract_title_from_url(href).lower()
                            if url_title and any(ex in url_title for ex in EXCLUDE_KEYWORDS):
                                continue
                            if href not in place_urls:
                                place_urls.append(href)
                                if key:
                                    session_keys.add(key)
                        except Exception:
                            continue

                    current_count = len(place_urls)
                    print(f"  Số liên kết mới: {current_count}/{target_new_results_count}")

                    # Lưu links định kỳ mỗi LINKS_SAVE_EVERY links mới để phòng crash
                    if current_count - last_links_saved_count >= LINKS_SAVE_EVERY:
                        save_links_atomic(place_urls, links_file)
                        last_links_saved_count = current_count
                        print(f"  [Lưu] Đã lưu {current_count} links vào '{links_file}'")

                    if current_count >= target_new_results_count:
                        place_urls = place_urls[:target_new_results_count]
                        break

                    if current_count == last_count:
                        no_change_count += 1
                        if no_change_count >= 4:
                            print("Khu vực này có vẻ đã hết kết quả.")
                            break
                    else:
                        no_change_count = 0
                        last_count = current_count

                    feed_locator = page.locator('div[role="feed"]').first
                    if feed_locator.count() > 0:
                        try:
                            page.evaluate('(el) => el.scrollTop = el.scrollHeight', feed_locator.element_handle())
                        except Exception:
                            page.keyboard.press('End')
                    else:
                        page.keyboard.press('End')

                    page.evaluate("window.scrollBy(0, 3000)")
                    time.sleep(1.2)

                # Cập nhật cờ sau khi hoàn thành query này
                step_1_info["last_query_index"] = q_index
                step_1_info["last_query_text"] = query
                step_1_info["total_queries"] = len(queries)
                step_1_info["total_links_collected"] = len(place_urls)
                save_worker_flag(flag_data, flag_file)

            # Lưu links lần cuối trước khi crawl chi tiết
            if place_urls:
                save_links_atomic(place_urls, links_file)
                print(f"  [Lưu] Đã lưu toàn bộ {len(place_urls)} links vào '{links_file}'")

            if not _interrupted and (start_q_index >= len(queries) - 1 or len(place_urls) >= target_new_results_count or q_index >= len(queries) - 1):
                step_1_info["completed"] = True
                flag_data["current_step"] = "step_2_crawl_details"
                flag_data["processed_keys"] = list(processed_keys_set)
                save_worker_flag(flag_data, flag_file)
                print(f"\n  [Flag_Worker] ✅ Worker {worker_id}: Đã hoàn tất Bước 1 ({len(place_urls)} links). Chuyển sang Bước 2!")

        # ==================== BƯỚC 2: CRAWL CHI TIẾT TỪNG ĐỊA ĐIỂM ====================
        flag_data["current_step"] = "step_2_crawl_details"
        flag_data["processed_keys"] = list(processed_keys_set)
        save_worker_flag(flag_data, flag_file)

        start_link_index = max(0, step_2_info.get("last_link_index", -1) + 1)

        print(f"\n{'='*60}")
        print(f"  BƯỚC 2 - CRAWL CHI TIẾT TỪNG ĐỊA ĐIỂM (Worker {worker_id})")
        print(f"  Tổng links: {len(place_urls)} | Bắt đầu từ link: #{start_link_index + 1}")
        print(f"  Đã ghi nhận: {len(processed_keys_set)} keys đã xử lý | Đã lưu: {len(existing_records)} địa điểm")
        print(f"  Tự động lưu cờ và checkpoint mỗi {FLAG_SAVE_EVERY_LINKS} links")
        print(f"  Chế độ tối ưu: chỉ tải DOM, bỏ qua ảnh/font/media")
        print(f"{'='*60}")

        if start_link_index > 0:
            print(f"  [Flag_Worker] 🚩 Cờ Worker {worker_id}: Phục hồi Bước 2 từ link #{start_link_index + 1}/{len(place_urls)} (Bỏ qua {start_link_index} links trước đó)")

        links_processed_since_flag = 0

        for i in range(start_link_index, len(place_urls)):
            if _interrupted:
                print(f"\n  [!] Dừng crawl do Ctrl+C. Đã thu thập {len(results)} kết quả.")
                break

            url = place_urls[i]
            key = extract_unique_key(url)
            if key and (key in existing_keys or key in processed_keys_set):
                step_2_info["last_link_index"] = i
                step_2_info["last_link_url"] = url
                continue

            try:
                print(f"  [{i+1}/{len(place_urls)}] Đang crawl: {url[:80]}...")
                goto_success = False
                for retry in range(3):
                    if _interrupted:
                        break
                    try:
                        page.goto(url, wait_until="domcontentloaded", timeout=20000)
                        goto_success = True
                        break
                    except Exception as goto_err:
                        if retry < 2:
                            print(f"  [{i+1}/{len(place_urls)}] ⚠️ Timeout tải trang (20s), đang thử lại ({retry + 2}/3)...")
                            time.sleep(1.5)
                        else:
                            print(f"  [{i+1}/{len(place_urls)}] ⚠️ Lỗi/Timeout tải trang sau 3 lần thử (20s), bỏ qua...")
                
                if not goto_success:
                    if key:
                        processed_keys_set.add(key)
                    links_processed_since_flag += 1
                    step_2_info["last_link_index"] = i
                    step_2_info["last_link_url"] = url
                    if links_processed_since_flag >= FLAG_SAVE_EVERY_LINKS:
                        flag_data["processed_keys"] = list(processed_keys_set)
                        step_2_info["total_links"] = len(place_urls)
                        step_2_info["total_saved_records"] = len(existing_records) + len(results)
                        save_worker_flag(flag_data, flag_file)
                        atomic_save(existing_records + results, output_file)
                        links_processed_since_flag = 0
                        print(f"\n  [Flag_Worker] 🚩 Đã lưu cờ Worker {worker_id}: Vị trí link {i+1}/{len(place_urls)} | Đã lưu {len(existing_records) + len(results)} địa điểm hợp lệ\n")
                    continue

                try:
                    page.wait_for_selector('h1, .DUwDvf', timeout=4000)
                except Exception:
                    pass
                time.sleep(0.3)

                # Lấy tên địa điểm với 4 lớp dự phòng (Multi-layer Fallback để không bị N/A do nghẽn mạng)
                title = ""
                for sel in ['h1.DUwDvf', 'h1', 'div.DUwDvf', '.DUwDvf']:
                    try:
                        if page.locator(sel).count() > 0:
                            t = clean_text(page.locator(sel).first.inner_text())
                            if t and t.upper() != "N/A":
                                title = t
                                break
                    except Exception:
                        pass

                # Dự phòng 1: Lấy từ tiêu đề trang trình duyệt (page.title)
                if not title or title.upper() == "N/A":
                    try:
                        p_title = clean_text(page.title())
                        if p_title:
                            p_title = re.sub(r'\s*-\s*Google Maps.*$', '', p_title, flags=re.IGNORECASE).strip()
                            if p_title and p_title.upper() != "N/A":
                                title = p_title
                    except Exception:
                        pass

                # Dự phòng 2: Giải mã trực tiếp từ đường dẫn Google Maps URL
                if not title or title.upper() == "N/A":
                    title = extract_title_from_url(url)

                address_elements = page.locator('button[data-item-id^="address"]').all()
                address_raw = address_elements[0].inner_text() if address_elements else "N/A"
                address = clean_text(address_raw)

                # Lấy SĐT: hỗ trợ nhiều số điện thoại và tách bằng ' - '
                phone_elements = page.locator('button[data-item-id^="phone"]').all()
                phone = ""
                if phone_elements:
                    phone_raw = phone_elements[0].inner_text()
                    phone_parts = re.split(r'[\n,;/|]', phone_raw)
                    cleaned_phones = []
                    for part in phone_parts:
                        p = re.sub(r'[^0-9+]', '', part.strip())
                        if p and 9 <= len(p) <= 15:
                            if p not in cleaned_phones:
                                cleaned_phones.append(p)
                    phone = " - ".join(cleaned_phones)

                website_elements = page.locator(
                    'a[data-item-id="authority"], a[aria-label*="Website"], a[aria-label*="Trang web"], '
                    'a[aria-label*="website"], a[aria-label*="trang web"]'
                ).all()
                website = website_elements[0].get_attribute('href') if website_elements else ""

                # Category/loại hình
                category = extract_category(page)

                # Lọc: chỉ lấy các địa điểm lưu trú hợp lệ
                if not is_accommodation(title, category):
                    print(f"  [{i+1}/{len(place_urls)}] Bỏ qua (không phải lưu trú): {title} ({category})")
                    if key:
                        processed_keys_set.add(key)
                    links_processed_since_flag += 1
                    step_2_info["last_link_index"] = i
                    step_2_info["last_link_url"] = url
                    if links_processed_since_flag >= FLAG_SAVE_EVERY_LINKS:
                        flag_data["processed_keys"] = list(processed_keys_set)
                        step_2_info["total_links"] = len(place_urls)
                        step_2_info["total_saved_records"] = len(existing_records) + len(results)
                        save_worker_flag(flag_data, flag_file)
                        atomic_save(existing_records + results, output_file)
                        links_processed_since_flag = 0
                        print(f"\n  [Flag_Worker] 🚩 Đã lưu cờ Worker {worker_id}: Vị trí link {i+1}/{len(place_urls)} | Đã lưu {len(existing_records) + len(results)} địa điểm hợp lệ\n")
                    continue

                rating_text = (
                    page.locator('div[role="img"][aria-label*="stars"], div[role="img"][aria-label*="sao"]')
                    .first.get_attribute('aria-label')
                    if page.locator('div[role="img"][aria-label*="stars"], div[role="img"][aria-label*="sao"]').count() > 0
                    else ""
                )
                rating_match = re.search(r'(\d+[\.,]\d+|\d+)', rating_text)
                if rating_match:
                    rating_val = rating_match.group(1).replace(',', '.')
                    rating = f"{float(rating_val):.1f}"
                else:
                    rating = ""

                place_id = extract_place_id(url)
                item_url = f"https://www.google.com/maps/search/?api=1&query={title.replace(' ', '%20')}&query_place_id={place_id}" if place_id else url

                final_key = extract_unique_key(item_url)
                if final_key and (final_key in existing_keys or final_key in processed_keys_set):
                    print(f"  [{i+1}/{len(place_urls)}] Bỏ qua (trùng URL): {item_url[:80]}...")
                    if key:
                        processed_keys_set.add(key)
                    if final_key:
                        processed_keys_set.add(final_key)
                    links_processed_since_flag += 1
                    step_2_info["last_link_index"] = i
                    step_2_info["last_link_url"] = url
                    if links_processed_since_flag >= FLAG_SAVE_EVERY_LINKS:
                        flag_data["processed_keys"] = list(processed_keys_set)
                        step_2_info["total_links"] = len(place_urls)
                        step_2_info["total_saved_records"] = len(existing_records) + len(results)
                        save_worker_flag(flag_data, flag_file)
                        atomic_save(existing_records + results, output_file)
                        links_processed_since_flag = 0
                        print(f"\n  [Flag_Worker] 🚩 Đã lưu cờ Worker {worker_id}: Vị trí link {i+1}/{len(place_urls)} | Đã lưu {len(existing_records) + len(results)} địa điểm hợp lệ\n")
                    continue

                item = {
                    "stt": len(existing_records) + len(results) + 1,
                    "title": title,
                    "cuisineType": category,   # loại hình tiệm, lấy trực tiếp từ Google Maps
                    "email": "",
                    "phone": phone,
                    "address": address,
                    "url": item_url,
                    "totalScore": rating,
                    "website": website,
                    "facebook": "",
                    "instagram": "",
                    "source": "",
                }

                results.append(item)
                if key:
                    processed_keys_set.add(key)
                if final_key:
                    existing_keys.add(final_key)
                    processed_keys_set.add(final_key)

                cat_str = f" [{category}]" if category else " [N/A]"
                phone_str = f" - {phone}" if phone else ""
                print(f"  [{i+1}/{len(place_urls)}] #{len(results)}: {title}{cat_str}{phone_str}")

                links_processed_since_flag += 1
                step_2_info["last_link_index"] = i
                step_2_info["last_link_url"] = url

                # Lưu cờ và checkpoint mỗi FLAG_SAVE_EVERY_LINKS
                if links_processed_since_flag >= FLAG_SAVE_EVERY_LINKS:
                    try:
                        atomic_save(existing_records + results, output_file)
                        flag_data["processed_keys"] = list(processed_keys_set)
                        step_2_info["total_links"] = len(place_urls)
                        step_2_info["total_saved_records"] = len(existing_records) + len(results)
                        save_worker_flag(flag_data, flag_file)
                        links_processed_since_flag = 0
                        print(f"\n  [Flag_Worker] 🚩 Đã lưu cờ Worker {worker_id}: Vị trí link {i+1}/{len(place_urls)} | Đã lưu {len(existing_records) + len(results)} địa điểm hợp lệ\n")
                    except Exception as save_err:
                        print(f"[!] Lỗi khi lưu checkpoint/cờ: {save_err}")

            except Exception as e:
                print(f"Lỗi khi crawl #{i+1}: {e}")
                if key:
                    processed_keys_set.add(key)
                links_processed_since_flag += 1
                step_2_info["last_link_index"] = i
                step_2_info["last_link_url"] = url
                continue

        if USE_MY_CHROME_PROFILE:
            context.close()
        else:
            browser.close()

    all_results = existing_records + results

    for idx, item in enumerate(all_results):
        item["stt"] = idx + 1
        if "title" in item:
            item["title"] = clean_text(item["title"])
        if "address" in item:
            item["address"] = clean_text(item["address"])
        if "phone" in item and item["phone"]:
            if ' - ' in item["phone"]:
                parts = item["phone"].split(' - ')
                cleaned_parts = [re.sub(r'[^0-9+]', '', p) for p in parts if p.strip()]
                item["phone"] = ' - '.join(cleaned_parts)
            else:
                item["phone"] = re.sub(r'[^0-9+]', '', item["phone"])

    # Luôn lưu links nếu bị ngắt giữa chừng (Ctrl+C)
    if _interrupted and place_urls:
        save_links_atomic(place_urls, links_file)
        print(f"  [Lưu] Đã lưu {len(place_urls)} links vào '{links_file}'")

    atomic_save(all_results, output_file)

    # Lưu cờ trạng thái kết thúc phiên
    flag_data["processed_keys"] = list(processed_keys_set)
    step_2_info["total_links"] = len(place_urls)
    step_2_info["total_saved_records"] = len(all_results)
    if not _interrupted:
        step_2_info["completed"] = True
        flag_data["current_step"] = "completed"
    save_worker_flag(flag_data, flag_file)

    if _interrupted:
        print(f"\n{'='*60}")
        print(f"  [!] ĐÃ LƯU DỮ LIỆU & CỜ SAU KHI NGẮT (Ctrl+C)")
        print(f"  Cờ lưu tại: '{flag_file}'")
        print(f"  Kết quả đã crawl: {len(results)} địa điểm")
        print(f"  Tổng trong '{output_file}': {len(all_results)} địa điểm")
        print(f"  Links còn lại: {len(place_urls)} (lưu tại '{links_file}')")
        print(f"  → Chạy lại để tiếp tục từ vị trí cờ đã lưu!")
        print(f"{'='*60}")
    else:
        print(f"\n{'='*60}")
        print(f"  HOÀN THÀNH CRAWL!")
        print(f"  Kết quả mới: {len(results)} địa điểm")
        print(f"  Tổng trong '{output_file}': {len(all_results)} địa điểm")
        print(f"  [Flag_Worker] Cờ hoàn thành đã được ghi vào '{flag_file}'")
        print(f"  [Lưu ý] File links tạm ở {links_file} vẫn được giữ lại theo yêu cầu.")
        print(f"{'='*60}")

    # Đánh dấu hoàn thành (chỉ khi không bị ngắt)
    if not _interrupted:
        try:
            with open(output_file + ".done", "w", encoding="utf-8") as f:
                json.dump({"new_results": len(results), "total": len(all_results)}, f)
        except Exception as e:
            print(f"[!] Không ghi được file .done: {e}")

    # Khôi phục signal handler cũ
    signal.signal(signal.SIGINT, old_signal_handler)

    return all_results


def build_full_query_list(exclude_areas=None):
    """
    Xây dựng danh sách query tìm kiếm cơ sở lưu trú cho:
    1. Tỉnh Bắc Giang (Neo bằng 'Bắc Giang') - 10 đơn vị hành chính
    2. Tỉnh Bắc Ninh (Neo bằng 'Bắc Ninh') - 8 đơn vị hành chính
    exclude_areas: tập hợp tên khu vực muốn BỎ QUA.
    """
    exclude_areas = set(exclude_areas or [])

    # 1. Các khu vực thuộc tỉnh Bắc Giang -> Neo bằng "Bắc Giang"
    bacgiang_areas = [
# --- Tỉnh Bắc Giang (Tổng quan & Du lịch) ---
        "Bắc Giang", "Tỉnh Bắc Giang", "Thành phố Bắc Giang", "TP Bắc Giang",
        "Tây Yên Tử Bắc Giang", "Khu du lịch tâm linh Tây Yên Tử", "Chùa Vĩnh Nghiêm Bắc Giang",
        "Chùa Bổ Đà Bắc Giang", "Hồ Cấm Sơn Bắc Giang", "Hồ Khuôn Thần Bắc Giang",
        "Suối Mỡ Lục Nam Bắc Giang", "Đồng Cao Sơn Động Bắc Giang", "Rừng Khe Rỗ Bắc Giang",
        "Vườn vải Lục Ngạn Bắc Giang",

        # --- Thành phố Bắc Giang (21 phường, 10 xã) ---
        "Thành phố Bắc Giang Bắc Giang", "TP Bắc Giang Bắc Giang", "Huyện Yên Dũng Bắc Giang",
        # 21 phường:
        "Phường Cảnh Thụy TP Bắc Giang", "Phường Cảnh Thụy Bắc Giang",
        "Phường Đa Mai TP Bắc Giang", "Phường Đa Mai Bắc Giang",
        "Phường Dĩnh Kế TP Bắc Giang", "Phường Dĩnh Kế Bắc Giang",
        "Phường Dĩnh Trì TP Bắc Giang", "Phường Dĩnh Trì Bắc Giang",
        "Phường Đồng Sơn TP Bắc Giang", "Phường Đồng Sơn Bắc Giang",
        "Phường Hoàng Văn Thụ TP Bắc Giang", "Phường Hoàng Văn Thụ Bắc Giang",
        "Phường Hương Gián TP Bắc Giang", "Phường Hương Gián Bắc Giang",
        "Phường Lê Lợi TP Bắc Giang", "Phường Lê Lợi Bắc Giang",
        "Phường Mỹ Độ TP Bắc Giang", "Phường Mỹ Độ Bắc Giang",
        "Phường Ngô Quyền TP Bắc Giang", "Phường Ngô Quyền Bắc Giang",
        "Phường Nham Biền TP Bắc Giang", "Phường Nham Biền Bắc Giang", "Thị trấn Nham Biền Bắc Giang",
        "Phường Nội Hoàng TP Bắc Giang", "Phường Nội Hoàng Bắc Giang",
        "Phường Song Khê TP Bắc Giang", "Phường Song Khê Bắc Giang",
        "Phường Song Mai TP Bắc Giang", "Phường Song Mai Bắc Giang",
        "Phường Tân An TP Bắc Giang", "Phường Tân An Bắc Giang", "Thị trấn Tân An Bắc Giang",
        "Phường Tân Liễu TP Bắc Giang", "Phường Tân Liễu Bắc Giang",
        "Phường Tân Mỹ TP Bắc Giang", "Phường Tân Mỹ Bắc Giang",
        "Phường Tân Tiến TP Bắc Giang", "Phường Tân Tiến Bắc Giang",
        "Phường Thọ Xương TP Bắc Giang", "Phường Thọ Xương Bắc Giang",
        "Phường Tiền Phong TP Bắc Giang", "Phường Tiền Phong Bắc Giang",
        "Phường Xương Giang TP Bắc Giang", "Phường Xương Giang Bắc Giang", "Thành Xương Giang Bắc Giang",
        # 10 xã:
        "Xã Đồng Phúc TP Bắc Giang", "Xã Đồng Phúc Bắc Giang",
        "Xã Đồng Việt TP Bắc Giang", "Xã Đồng Việt Bắc Giang",
        "Xã Đức Giang TP Bắc Giang", "Xã Đức Giang Bắc Giang",
        "Xã Lãng Sơn TP Bắc Giang", "Xã Lãng Sơn Bắc Giang",
        "Xã Quỳnh Sơn TP Bắc Giang", "Xã Quỳnh Sơn Bắc Giang",
        "Xã Tiến Dũng TP Bắc Giang", "Xã Tiến Dũng Bắc Giang",
        "Xã Trí Yên TP Bắc Giang", "Xã Trí Yên Bắc Giang",
        "Xã Tư Mại TP Bắc Giang", "Xã Tư Mại Bắc Giang",
        "Xã Xuân Phú TP Bắc Giang", "Xã Xuân Phú Bắc Giang",
        "Xã Yên Lư TP Bắc Giang", "Xã Yên Lư Bắc Giang",

        # --- Thị xã Chũ (5 phường, 5 xã) ---
        "Thị xã Chũ", "TX Chũ", "Chũ Bắc Giang", "Thị xã Chũ Bắc Giang", "TX Chũ Bắc Giang",
        # 5 phường:
        "Phường Chũ TX Chũ Bắc Giang", "Phường Chũ Bắc Giang", "Thị trấn Chũ Bắc Giang",
        "Phường Hồng Giang TX Chũ Bắc Giang", "Phường Hồng Giang Bắc Giang",
        "Phường Phượng Sơn TX Chũ Bắc Giang", "Phường Phượng Sơn Bắc Giang",
        "Phường Thanh Hải TX Chũ Bắc Giang", "Phường Thanh Hải Bắc Giang",
        "Phường Trù Hựu TX Chũ Bắc Giang", "Phường Trù Hựu Bắc Giang",
        # 5 xã:
        "Xã Kiên Lao TX Chũ Bắc Giang", "Xã Kiên Lao Bắc Giang",
        "Xã Kiên Thành TX Chũ Bắc Giang", "Xã Kiên Thành Bắc Giang",
        "Xã Mỹ An TX Chũ Bắc Giang", "Xã Mỹ An Bắc Giang",
        "Xã Nam Dương TX Chũ Bắc Giang", "Xã Nam Dương Bắc Giang",
        "Xã Quý Sơn TX Chũ Bắc Giang", "Xã Quý Sơn Bắc Giang",

        # --- Thị xã Việt Yên (9 phường, 8 xã) ---
        "Thị xã Việt Yên", "TX Việt Yên", "Việt Yên Bắc Giang", "Thị xã Việt Yên Bắc Giang", "TX Việt Yên Bắc Giang", "Huyện Việt Yên Bắc Giang",
        # 9 phường:
        "Phường Bích Động TX Việt Yên Bắc Giang", "Phường Bích Động Bắc Giang", "Thị trấn Bích Động Bắc Giang",
        "Phường Hồng Thái TX Việt Yên Bắc Giang", "Phường Hồng Thái Bắc Giang",
        "Phường Nếnh TX Việt Yên Bắc Giang", "Phường Nếnh Bắc Giang", "Thị trấn Nếnh Bắc Giang",
        "Phường Ninh Sơn TX Việt Yên Bắc Giang", "Phường Ninh Sơn Bắc Giang",
        "Phường Quang Châu TX Việt Yên Bắc Giang", "Phường Quang Châu Bắc Giang",
        "Phường Quảng Minh TX Việt Yên Bắc Giang", "Phường Quảng Minh Bắc Giang",
        "Phường Tăng Tiến TX Việt Yên Bắc Giang", "Phường Tăng Tiến Bắc Giang",
        "Phường Tự Lạn TX Việt Yên Bắc Giang", "Phường Tự Lạn Bắc Giang",
        "Phường Vân Trung TX Việt Yên Bắc Giang", "Phường Vân Trung Bắc Giang",
        # 8 xã:
        "Xã Hương Mai TX Việt Yên Bắc Giang", "Xã Hương Mai Bắc Giang",
        "Xã Minh Đức TX Việt Yên Bắc Giang", "Xã Minh Đức Bắc Giang",
        "Xã Nghĩa Trung TX Việt Yên Bắc Giang", "Xã Nghĩa Trung Bắc Giang",
        "Xã Thượng Lan TX Việt Yên Bắc Giang", "Xã Thượng Lan Bắc Giang",
        "Xã Tiên Sơn TX Việt Yên Bắc Giang", "Xã Tiên Sơn Bắc Giang",
        "Xã Trung Sơn TX Việt Yên Bắc Giang", "Xã Trung Sơn TX Việt Yên",
        "Xã Vân Hà TX Việt Yên Bắc Giang", "Xã Vân Hà Bắc Giang", "Làng Thổ Hà Việt Yên Bắc Giang",
        "Xã Việt Tiến TX Việt Yên Bắc Giang", "Xã Việt Tiến Bắc Giang",

        # --- Huyện Hiệp Hòa (2 thị trấn, 17 xã) ---
        "Huyện Hiệp Hòa", "Hiệp Hòa Bắc Giang", "Huyện Hiệp Hòa Bắc Giang",
        # 2 thị trấn:
        "Thị trấn Thắng Hiệp Hòa Bắc Giang", "Thị trấn Thắng Bắc Giang",
        "Thị trấn Bắc Lý Hiệp Hòa Bắc Giang", "Thị trấn Bắc Lý Bắc Giang",
        # 17 xã:
        "Xã Châu Minh Hiệp Hòa Bắc Giang", "Xã Châu Minh Bắc Giang",
        "Xã Danh Thắng Hiệp Hòa Bắc Giang", "Xã Danh Thắng Bắc Giang",
        "Xã Đoan Bái Hiệp Hòa Bắc Giang", "Xã Đoan Bái Bắc Giang",
        "Xã Đông Lỗ Hiệp Hòa Bắc Giang", "Xã Đông Lỗ Bắc Giang",
        "Xã Đồng Tiến Hiệp Hòa Bắc Giang", "Xã Đồng Tiến Hiệp Hòa",
        "Xã Hoàng Vân Hiệp Hòa Bắc Giang", "Xã Hoàng Vân Bắc Giang",
        "Xã Hợp Thịnh Hiệp Hòa Bắc Giang", "Xã Hợp Thịnh Bắc Giang",
        "Xã Hùng Thái Hiệp Hòa Bắc Giang", "Xã Hùng Thái Bắc Giang",
        "Xã Hương Lâm Hiệp Hòa Bắc Giang", "Xã Hương Lâm Bắc Giang",
        "Xã Lương Phong Hiệp Hòa Bắc Giang", "Xã Lương Phong Bắc Giang",
        "Xã Mai Đình Hiệp Hòa Bắc Giang", "Xã Mai Đình Bắc Giang",
        "Xã Mai Trung Hiệp Hòa Bắc Giang", "Xã Mai Trung Bắc Giang",
        "Xã Ngọc Sơn Hiệp Hòa Bắc Giang", "Xã Ngọc Sơn Hiệp Hòa",
        "Xã Sơn Thịnh Hiệp Hòa Bắc Giang", "Xã Sơn Thịnh Bắc Giang",
        "Xã Thường Thắng Hiệp Hòa Bắc Giang", "Xã Thường Thắng Bắc Giang",
        "Xã Toàn Thắng Hiệp Hòa Bắc Giang", "Xã Toàn Thắng Bắc Giang",
        "Xã Xuân Cẩm Hiệp Hòa Bắc Giang", "Xã Xuân Cẩm Bắc Giang",

        # --- Huyện Lạng Giang (2 thị trấn, 17 xã) ---
        "Huyện Lạng Giang", "Lạng Giang Bắc Giang", "Huyện Lạng Giang Bắc Giang",
        # 2 thị trấn:
        "Thị trấn Vôi Lạng Giang Bắc Giang", "Thị trấn Vôi Bắc Giang",
        "Thị trấn Kép Lạng Giang Bắc Giang", "Thị trấn Kép Bắc Giang",
        # 17 xã:
        "Xã An Hà Lạng Giang Bắc Giang", "Xã An Hà Bắc Giang",
        "Xã Dương Đức Lạng Giang Bắc Giang", "Xã Dương Đức Bắc Giang",
        "Xã Đại Lâm Lạng Giang Bắc Giang", "Xã Đại Lâm Bắc Giang",
        "Xã Đào Mỹ Lạng Giang Bắc Giang", "Xã Đào Mỹ Bắc Giang",
        "Xã Hương Sơn Lạng Giang Bắc Giang", "Xã Hương Sơn Lạng Giang",
        "Xã Hương Lạc Lạng Giang Bắc Giang", "Xã Hương Lạc Bắc Giang",
        "Xã Mỹ Thái Lạng Giang Bắc Giang", "Xã Mỹ Thái Bắc Giang",
        "Xã Nghĩa Hòa Lạng Giang Bắc Giang", "Xã Nghĩa Hòa Bắc Giang",
        "Xã Nghĩa Hưng Lạng Giang Bắc Giang", "Xã Nghĩa Hưng Bắc Giang",
        "Xã Quang Thịnh Lạng Giang Bắc Giang", "Xã Quang Thịnh Bắc Giang",
        "Xã Tân Dĩnh Lạng Giang Bắc Giang", "Xã Tân Dĩnh Bắc Giang",
        "Xã Tân Hưng Lạng Giang Bắc Giang", "Xã Tân Hưng Bắc Giang",
        "Xã Tân Thanh Lạng Giang Bắc Giang", "Xã Tân Thanh Bắc Giang",
        "Xã Thái Đào Lạng Giang Bắc Giang", "Xã Thái Đào Bắc Giang",
        "Xã Tiên Lục Lạng Giang Bắc Giang", "Xã Tiên Lục Bắc Giang", "Cây dã hương Tiên Lục Bắc Giang",
        "Xã Xuân Hương Lạng Giang Bắc Giang", "Xã Xuân Hương Bắc Giang",
        "Xã Xương Lâm Lạng Giang Bắc Giang", "Xã Xương Lâm Bắc Giang",

        # --- Huyện Lục Nam (2 thị trấn, 22 xã) ---
        "Huyện Lục Nam", "Lục Nam Bắc Giang", "Huyện Lục Nam Bắc Giang", "Khu du lịch Suối Mỡ Lục Nam",
        # 2 thị trấn:
        "Thị trấn Đồi Ngô Lục Nam Bắc Giang", "Thị trấn Đồi Ngô Bắc Giang",
        "Thị trấn Phương Sơn Lục Nam Bắc Giang", "Thị trấn Phương Sơn Bắc Giang",
        # 22 xã:
        "Xã Bắc Lũng Lục Nam Bắc Giang", "Xã Bắc Lũng Bắc Giang",
        "Xã Bảo Đài Lục Nam Bắc Giang", "Xã Bảo Đài Bắc Giang",
        "Xã Bảo Sơn Lục Nam Bắc Giang", "Xã Bảo Sơn Bắc Giang",
        "Xã Bình Sơn Lục Nam Bắc Giang", "Xã Bình Sơn Bắc Giang",
        "Xã Cẩm Lý Lục Nam Bắc Giang", "Xã Cẩm Lý Bắc Giang",
        "Xã Chu Điện Lục Nam Bắc Giang", "Xã Chu Điện Bắc Giang",
        "Xã Cương Sơn Lục Nam Bắc Giang", "Xã Cương Sơn Bắc Giang",
        "Xã Đan Hội Lục Nam Bắc Giang", "Xã Đan Hội Bắc Giang",
        "Xã Đông Hưng Lục Nam Bắc Giang", "Xã Đông Hưng Bắc Giang",
        "Xã Đông Phú Lục Nam Bắc Giang", "Xã Đông Phú Bắc Giang",
        "Xã Huyền Sơn Lục Nam Bắc Giang", "Xã Huyền Sơn Bắc Giang",
        "Xã Khám Lạng Lục Nam Bắc Giang", "Xã Khám Lạng Bắc Giang",
        "Xã Lan Mẫu Lục Nam Bắc Giang", "Xã Lan Mẫu Bắc Giang",
        "Xã Lục Sơn Lục Nam Bắc Giang", "Xã Lục Sơn Bắc Giang",
        "Xã Nghĩa Phương Lục Nam Bắc Giang", "Xã Nghĩa Phương Bắc Giang",
        "Xã Tam Dị Lục Nam Bắc Giang", "Xã Tam Dị Bắc Giang",
        "Xã Thanh Lâm Lục Nam Bắc Giang", "Xã Thanh Lâm Bắc Giang",
        "Xã Tiên Nha Lục Nam Bắc Giang", "Xã Tiên Nha Bắc Giang",
        "Xã Trường Giang Lục Nam Bắc Giang", "Xã Trường Giang Bắc Giang",
        "Xã Trường Sơn Lục Nam Bắc Giang", "Xã Trường Sơn Lục Nam",
        "Xã Vô Tranh Lục Nam Bắc Giang", "Xã Vô Tranh Bắc Giang",
        "Xã Yên Sơn Lục Nam Bắc Giang", "Xã Yên Sơn Lục Nam",

        # --- Huyện Lục Ngạn (2 thị trấn, 17 xã) ---
        "Huyện Lục Ngạn", "Lục Ngạn Bắc Giang", "Huyện Lục Ngạn Bắc Giang",
        # 2 thị trấn:
        "Thị trấn Phì Điền Lục Ngạn Bắc Giang", "Thị trấn Phì Điền Bắc Giang",
        "Thị trấn Biển Động Lục Ngạn Bắc Giang", "Thị trấn Biển Động Bắc Giang",
        # 17 xã:
        "Xã Biên Sơn Lục Ngạn Bắc Giang", "Xã Biên Sơn Bắc Giang",
        "Xã Cấm Sơn Lục Ngạn Bắc Giang", "Xã Cấm Sơn Bắc Giang",
        "Xã Đèo Gia Lục Ngạn Bắc Giang", "Xã Đèo Gia Bắc Giang",
        "Xã Đồng Cốc Lục Ngạn Bắc Giang", "Xã Đồng Cốc Bắc Giang",
        "Xã Giáp Sơn Lục Ngạn Bắc Giang", "Xã Giáp Sơn Bắc Giang",
        "Xã Hộ Đáp Lục Ngạn Bắc Giang", "Xã Hộ Đáp Bắc Giang",
        "Xã Kim Sơn Lục Ngạn Bắc Giang", "Xã Kim Sơn Bắc Giang",
        "Xã Phong Minh Lục Ngạn Bắc Giang", "Xã Phong Minh Bắc Giang",
        "Xã Phong Vân Lục Ngạn Bắc Giang", "Xã Phong Vân Bắc Giang",
        "Xã Phú Nhuận Lục Ngạn Bắc Giang", "Xã Phú Nhuận Bắc Giang",
        "Xã Sa Lý Lục Ngạn Bắc Giang", "Xã Sa Lý Bắc Giang",
        "Xã Sơn Hải Lục Ngạn Bắc Giang", "Xã Sơn Hải Bắc Giang",
        "Xã Tân Hoa Lục Ngạn Bắc Giang", "Xã Tân Hoa Bắc Giang",
        "Xã Tân Lập Lục Ngạn Bắc Giang", "Xã Tân Lập Bắc Giang",
        "Xã Tân Mộc Lục Ngạn Bắc Giang", "Xã Tân Mộc Bắc Giang",
        "Xã Tân Quang Lục Ngạn Bắc Giang", "Xã Tân Quang Bắc Giang",
        "Xã Tân Sơn Lục Ngạn Bắc Giang", "Xã Tân Sơn Lục Ngạn",

        # --- Huyện Sơn Động (2 thị trấn, 15 xã) ---
        "Huyện Sơn Động", "Sơn Động Bắc Giang", "Huyện Sơn Động Bắc Giang",
        # 2 thị trấn:
        "Thị trấn An Châu Sơn Động Bắc Giang", "Thị trấn An Châu Bắc Giang",
        "Thị trấn Tây Yên Tử Sơn Động Bắc Giang", "Thị trấn Tây Yên Tử Bắc Giang",
        # 15 xã:
        "Xã An Bá Sơn Động Bắc Giang", "Xã An Bá Bắc Giang",
        "Xã An Lạc Sơn Động Bắc Giang", "Xã An Lạc Bắc Giang",
        "Xã Cẩm Đàn Sơn Động Bắc Giang", "Xã Cẩm Đàn Bắc Giang",
        "Xã Đại Sơn Sơn Động Bắc Giang", "Xã Đại Sơn Bắc Giang",
        "Xã Dương Hưu Sơn Động Bắc Giang", "Xã Dương Hưu Bắc Giang",
        "Xã Giáo Liêm Sơn Động Bắc Giang", "Xã Giáo Liêm Bắc Giang",
        "Xã Hữu Sản Sơn Động Bắc Giang", "Xã Hữu Sản Bắc Giang",
        "Xã Lệ Viễn Sơn Động Bắc Giang", "Xã Lệ Viễn Bắc Giang",
        "Xã Long Sơn Sơn Động Bắc Giang", "Xã Long Sơn Bắc Giang",
        "Xã Phúc Sơn Sơn Động Bắc Giang", "Xã Phúc Sơn Bắc Giang",
        "Xã Thanh Luận Sơn Động Bắc Giang", "Xã Thanh Luận Bắc Giang",
        "Xã Tuấn Đạo Sơn Động Bắc Giang", "Xã Tuấn Đạo Bắc Giang",
        "Xã Vân Sơn Sơn Động Bắc Giang", "Xã Vân Sơn Sơn Động",
        "Xã Vĩnh An Sơn Động Bắc Giang", "Xã Vĩnh An Bắc Giang",
        "Xã Yên Định Sơn Động Bắc Giang", "Xã Yên Định Bắc Giang",

        # --- Huyện Tân Yên (2 thị trấn, 17 xã) ---
        "Huyện Tân Yên", "Tân Yên Bắc Giang", "Huyện Tân Yên Bắc Giang",
        # 2 thị trấn:
        "Thị trấn Cao Thượng Tân Yên Bắc Giang", "Thị trấn Cao Thượng Bắc Giang",
        "Thị trấn Nhã Nam Tân Yên Bắc Giang", "Thị trấn Nhã Nam Bắc Giang",
        # 17 xã:
        "Xã An Dương Tân Yên Bắc Giang", "Xã An Dương Bắc Giang",
        "Xã Cao Xá Tân Yên Bắc Giang", "Xã Cao Xá Bắc Giang",
        "Xã Hợp Đức Tân Yên Bắc Giang", "Xã Hợp Đức Bắc Giang",
        "Xã Lam Sơn Tân Yên Bắc Giang", "Xã Lam Sơn Bắc Giang",
        "Xã Liên Chung Tân Yên Bắc Giang", "Xã Liên Chung Bắc Giang",
        "Xã Liên Sơn Tân Yên Bắc Giang", "Xã Liên Sơn Bắc Giang",
        "Xã Ngọc Châu Tân Yên Bắc Giang", "Xã Ngọc Châu Bắc Giang",
        "Xã Ngọc Lý Tân Yên Bắc Giang", "Xã Ngọc Lý Bắc Giang",
        "Xã Ngọc Thiện Tân Yên Bắc Giang", "Xã Ngọc Thiện Bắc Giang",
        "Xã Ngọc Vân Tân Yên Bắc Giang", "Xã Ngọc Vân Bắc Giang",
        "Xã Phúc Hòa Tân Yên Bắc Giang", "Xã Phúc Hòa Bắc Giang",
        "Xã Quang Trung Tân Yên Bắc Giang", "Xã Quang Trung Tân Yên",
        "Xã Quế Nham Tân Yên Bắc Giang", "Xã Quế Nham Bắc Giang",
        "Xã Song Vân Tân Yên Bắc Giang", "Xã Song Vân Bắc Giang",
        "Xã Tân Trung Tân Yên Bắc Giang", "Xã Tân Trung Bắc Giang",
        "Xã Việt Lập Tân Yên Bắc Giang", "Xã Việt Lập Bắc Giang",
        "Xã Việt Ngọc Tân Yên Bắc Giang", "Xã Việt Ngọc Bắc Giang",

        # --- Huyện Yên Thế (2 thị trấn, 15 xã) ---
        "Huyện Yên Thế", "Yên Thế Bắc Giang", "Huyện Yên Thế Bắc Giang",
        # 2 thị trấn:
        "Thị trấn Phồn Xương Yên Thế Bắc Giang", "Thị trấn Phồn Xương Bắc Giang",
        "Thị trấn Bố Hạ Yên Thế Bắc Giang", "Thị trấn Bố Hạ Bắc Giang",
        # 15 xã:
        "Xã An Thượng Yên Thế Bắc Giang", "Xã An Thượng Bắc Giang",
        "Xã Canh Nậu Yên Thế Bắc Giang", "Xã Canh Nậu Bắc Giang",
        "Xã Đông Sơn Yên Thế Bắc Giang", "Xã Đông Sơn Yên Thế",
        "Xã Đồng Hưu Yên Thế Bắc Giang", "Xã Đồng Hưu Bắc Giang",
        "Xã Đồng Kỳ Yên Thế Bắc Giang", "Xã Đồng Kỳ Bắc Giang",
        "Xã Đồng Lạc Yên Thế Bắc Giang", "Xã Đồng Lạc Bắc Giang",
        "Xã Đồng Tâm Yên Thế Bắc Giang", "Xã Đồng Tâm Bắc Giang",
        "Xã Đồng Tiến Yên Thế Bắc Giang", "Xã Đồng Tiến Yên Thế",
        "Xã Đồng Vương Yên Thế Bắc Giang", "Xã Đồng Vương Bắc Giang",
        "Xã Hương Vĩ Yên Thế Bắc Giang", "Xã Hương Vĩ Bắc Giang",
        "Xã Tam Tiến Yên Thế Bắc Giang", "Xã Tam Tiến Bắc Giang",
        "Xã Tân Hiệp Yên Thế Bắc Giang", "Xã Tân Hiệp Bắc Giang",
        "Xã Tân Sỏi Yên Thế Bắc Giang", "Xã Tân Sỏi Bắc Giang",
        "Xã Tiến Thắng Yên Thế Bắc Giang", "Xã Tiến Thắng Bắc Giang",
        "Xã Xuân Lương Yên Thế Bắc Giang", "Xã Xuân Lương Bắc Giang",
    ]

    # 2. Các khu vực thuộc tỉnh Bắc Ninh -> Neo bằng "Bắc Ninh"
    bacninh_areas = [
# --- Tỉnh Bắc Ninh (Tổng quan & Du lịch) ---
        "Bắc Ninh", "Tỉnh Bắc Ninh", "Thành phố Bắc Ninh", "TP Bắc Ninh",
        "Đền Bà Chúa Kho Bắc Ninh", "Chùa Dâu Bắc Ninh", "Chùa Bút Tháp Bắc Ninh",
        "Chùa Phật Tích Bắc Ninh", "Đền Đô Bắc Ninh", "Làng quan họ Viêm Xá Bắc Ninh",

        # --- Thành phố Bắc Ninh (17 phường) ---
        "Thành phố Bắc Ninh Bắc Ninh", "TP Bắc Ninh Bắc Ninh",
        # 17 phường:
        "Phường Đại Phúc TP Bắc Ninh", "Phường Đại Phúc Bắc Ninh",
        "Phường Đáp Cầu TP Bắc Ninh", "Phường Đáp Cầu Bắc Ninh",
        "Phường Hạp Lĩnh TP Bắc Ninh", "Phường Hạp Lĩnh Bắc Ninh",
        "Phường Hòa Long TP Bắc Ninh", "Phường Hòa Long Bắc Ninh",
        "Phường Khắc Niệm TP Bắc Ninh", "Phường Khắc Niệm Bắc Ninh",
        "Phường Khúc Xuyên TP Bắc Ninh", "Phường Khúc Xuyên Bắc Ninh",
        "Phường Kim Chân TP Bắc Ninh", "Phường Kim Chân Bắc Ninh",
        "Phường Kinh Bắc TP Bắc Ninh", "Phường Kinh Bắc Bắc Ninh",
        "Phường Nam Sơn TP Bắc Ninh", "Phường Nam Sơn Bắc Ninh",
        "Phường Phong Khê TP Bắc Ninh", "Phường Phong Khê Bắc Ninh",
        "Phường Suối Hoa TP Bắc Ninh", "Phường Suối Hoa Bắc Ninh",
        "Phường Thị Cầu TP Bắc Ninh", "Phường Thị Cầu Bắc Ninh",
        "Phường Tiền Ninh Vệ TP Bắc Ninh", "Phường Tiền Ninh Vệ Bắc Ninh",
        "Phường Tiền An Bắc Ninh", "Phường Vệ An Bắc Ninh", "Phường Ninh Xá Bắc Ninh", # 3 phường cũ hợp nhất
        "Phường Vạn An TP Bắc Ninh", "Phường Vạn An Bắc Ninh",
        "Phường Vân Dương TP Bắc Ninh", "Phường Vân Dương Bắc Ninh",
        "Phường Võ Cường TP Bắc Ninh", "Phường Võ Cường Bắc Ninh",
        "Phường Vũ Ninh TP Bắc Ninh", "Phường Vũ Ninh Bắc Ninh",

        # --- Thành phố Từ Sơn (12 phường) ---
        "Thành phố Từ Sơn", "TP Từ Sơn", "Từ Sơn Bắc Ninh", "Thành phố Từ Sơn Bắc Ninh", "TP Từ Sơn Bắc Ninh", "Đền Đô Từ Sơn Bắc Ninh",
        # 12 phường:
        "Phường Châu Khê TP Từ Sơn", "Phường Châu Khê Bắc Ninh",
        "Phường Đình Bảng TP Từ Sơn", "Phường Đình Bảng Bắc Ninh",
        "Phường Đồng Kỵ TP Từ Sơn", "Phường Đồng Kỵ Bắc Ninh", "Làng gỗ Đồng Kỵ Bắc Ninh",
        "Phường Đông Ngàn TP Từ Sơn", "Phường Đông Ngàn Bắc Ninh",
        "Phường Đồng Nguyên TP Từ Sơn", "Phường Đồng Nguyên Bắc Ninh",
        "Phường Hương Mạc TP Từ Sơn", "Phường Hương Mạc Bắc Ninh",
        "Phường Phù Chẩn TP Từ Sơn", "Phường Phù Chẩn Bắc Ninh",
        "Phường Phù Khê TP Từ Sơn", "Phường Phù Khê Bắc Ninh",
        "Phường Tam Sơn TP Từ Sơn", "Phường Tam Sơn Bắc Ninh",
        "Phường Tân Hồng TP Từ Sơn", "Phường Tân Hồng Bắc Ninh",
        "Phường Trang Hạ TP Từ Sơn", "Phường Trang Hạ Bắc Ninh",
        "Phường Tương Giang TP Từ Sơn", "Phường Tương Giang Bắc Ninh",

        # --- Thị xã Quế Võ (11 phường, 9 xã) ---
        "Thị xã Quế Võ", "TX Quế Võ", "Quế Võ Bắc Ninh", "Thị xã Quế Võ Bắc Ninh", "TX Quế Võ Bắc Ninh", "Huyện Quế Võ Bắc Ninh",
        # 11 phường:
        "Phường Bằng An TX Quế Võ", "Phường Bằng An Bắc Ninh",
        "Phường Bồng Lai TX Quế Võ", "Phường Bồng Lai Bắc Ninh",
        "Phường Cách Bi TX Quế Võ", "Phường Cách Bi Bắc Ninh",
        "Phường Đại Xuân TX Quế Võ", "Phường Đại Xuân Bắc Ninh",
        "Phường Nhân Hòa TX Quế Võ", "Phường Nhân Hòa Bắc Ninh",
        "Phường Phố Mới TX Quế Võ", "Phường Phố Mới Bắc Ninh", "Thị trấn Phố Mới Bắc Ninh",
        "Phường Phù Lương TX Quế Võ", "Phường Phù Lương Bắc Ninh",
        "Phường Phương Liễu TX Quế Võ", "Phường Phương Liễu Bắc Ninh",
        "Phường Phượng Mao TX Quế Võ", "Phường Phượng Mao Bắc Ninh",
        "Phường Quế Tân TX Quế Võ", "Phường Quế Tân Bắc Ninh",
        "Phường Việt Hùng TX Quế Võ", "Phường Việt Hùng Bắc Ninh",
        # 9 xã:
        "Xã Châu Phong TX Quế Võ", "Xã Châu Phong Bắc Ninh",
        "Xã Chi Lăng TX Quế Võ", "Xã Chi Lăng Bắc Ninh", "Xã Hán Quảng Quế Võ",
        "Xã Đào Viên TX Quế Võ", "Xã Đào Viên Bắc Ninh",
        "Xã Đức Long TX Quế Võ", "Xã Đức Long Bắc Ninh",
        "Xã Mộ Đạo TX Quế Võ", "Xã Mộ Đạo Bắc Ninh",
        "Xã Ngọc Xá TX Quế Võ", "Xã Ngọc Xá Bắc Ninh",
        "Xã Phù Lãng TX Quế Võ", "Xã Phù Lãng Bắc Ninh", "Làng gốm Phù Lãng Bắc Ninh",
        "Xã Việt Thống TX Quế Võ", "Xã Việt Thống Bắc Ninh",
        "Xã Yên Giả TX Quế Võ", "Xã Yên Giả Bắc Ninh",

        # --- Thị xã Thuận Thành (10 phường, 8 xã) ---
        "Thị xã Thuận Thành", "TX Thuận Thành", "Thuận Thành Bắc Ninh", "Thị xã Thuận Thành Bắc Ninh", "TX Thuận Thành Bắc Ninh", "Huyện Thuận Thành Bắc Ninh",
        # 10 phường:
        "Phường An Bình TX Thuận Thành", "Phường An Bình Bắc Ninh",
        "Phường Gia Đông TX Thuận Thành", "Phường Gia Đông Bắc Ninh",
        "Phường Hà Mãn TX Thuận Thành", "Phường Hà Mãn Bắc Ninh",
        "Phường Hồ TX Thuận Thành", "Phường Hồ Bắc Ninh", "Thị trấn Hồ Bắc Ninh",
        "Phường Ninh Xá TX Thuận Thành", "Phường Ninh Xá Thuận Thành Bắc Ninh",
        "Phường Song Hồ TX Thuận Thành", "Phường Song Hồ Bắc Ninh", "Làng tranh Đông Hồ Bắc Ninh",
        "Phường Thanh Khương TX Thuận Thành", "Phường Thanh Khương Bắc Ninh",
        "Phường Trạm Lộ TX Thuận Thành", "Phường Trạm Lộ Bắc Ninh",
        "Phường Trí Quả TX Thuận Thành", "Phường Trí Quả Bắc Ninh",
        "Phường Xuân Lâm TX Thuận Thành", "Phường Xuân Lâm Bắc Ninh",
        # 8 xã:
        "Xã Đại Đồng Thành TX Thuận Thành", "Xã Đại Đồng Thành Bắc Ninh",
        "Xã Đình Tổ TX Thuận Thành", "Xã Đình Tổ Bắc Ninh",
        "Xã Hoài Thượng TX Thuận Thành", "Xã Hoài Thượng Bắc Ninh",
        "Xã Mão Điền TX Thuận Thành", "Xã Mão Điền Bắc Ninh",
        "Xã Nghĩa Đạo TX Thuận Thành", "Xã Nghĩa Đạo Bắc Ninh",
        "Xã Ngũ Thái TX Thuận Thành", "Xã Ngũ Thái Bắc Ninh",
        "Xã Nguyệt Đức TX Thuận Thành", "Xã Nguyệt Đức Bắc Ninh",
        "Xã Song Liễu TX Thuận Thành", "Xã Song Liễu Bắc Ninh",

        # --- Huyện Yên Phong (1 thị trấn, 13 xã) ---
        "Huyện Yên Phong", "Yên Phong Bắc Ninh", "Huyện Yên Phong Bắc Ninh",
        # 1 thị trấn:
        "Thị trấn Chờ Yên Phong Bắc Ninh", "Thị trấn Chờ Bắc Ninh",
        # 13 xã:
        "Xã Dũng Liệt Yên Phong Bắc Ninh", "Xã Dũng Liệt Bắc Ninh",
        "Xã Đông Phong Yên Phong Bắc Ninh", "Xã Đông Phong Bắc Ninh",
        "Xã Đông Thọ Yên Phong Bắc Ninh", "Xã Đông Thọ Bắc Ninh",
        "Xã Đông Tiến Yên Phong Bắc Ninh", "Xã Đông Tiến Bắc Ninh",
        "Xã Hòa Tiến Yên Phong Bắc Ninh", "Xã Hòa Tiến Bắc Ninh",
        "Xã Long Châu Yên Phong Bắc Ninh", "Xã Long Châu Bắc Ninh",
        "Xã Tam Đa Yên Phong Bắc Ninh", "Xã Tam Đa Bắc Ninh",
        "Xã Tam Giang Yên Phong Bắc Ninh", "Xã Tam Giang Bắc Ninh",
        "Xã Thụy Hòa Yên Phong Bắc Ninh", "Xã Thụy Hòa Bắc Ninh",
        "Xã Trung Nghĩa Yên Phong Bắc Ninh", "Xã Trung Nghĩa Bắc Ninh",
        "Xã Văn Môn Yên Phong Bắc Ninh", "Xã Văn Môn Bắc Ninh",
        "Xã Yên Phụ Yên Phong Bắc Ninh", "Xã Yên Phụ Bắc Ninh",
        "Xã Yên Trung Yên Phong Bắc Ninh", "Xã Yên Trung Bắc Ninh",

        # --- Huyện Tiên Du (1 thị trấn, 13 xã) ---
        "Huyện Tiên Du", "Tiên Du Bắc Ninh", "Huyện Tiên Du Bắc Ninh", "Chùa Phật Tích Tiên Du",
        # 1 thị trấn:
        "Thị trấn Lim Tiên Du Bắc Ninh", "Thị trấn Lim Bắc Ninh", "Hội Lim Bắc Ninh",
        # 13 xã:
        "Xã Cảnh Hưng Tiên Du Bắc Ninh", "Xã Cảnh Hưng Bắc Ninh",
        "Xã Đại Đồng Tiên Du Bắc Ninh", "Xã Đại Đồng Tiên Du",
        "Xã Hiên Vân Tiên Du Bắc Ninh", "Xã Hiên Vân Bắc Ninh",
        "Xã Hoàn Sơn Tiên Du Bắc Ninh", "Xã Hoàn Sơn Bắc Ninh",
        "Xã Lạc Vệ Tiên Du Bắc Ninh", "Xã Lạc Vệ Bắc Ninh",
        "Xã Liên Bão Tiên Du Bắc Ninh", "Xã Liên Bão Bắc Ninh",
        "Xã Minh Đạo Tiên Du Bắc Ninh", "Xã Minh Đạo Bắc Ninh",
        "Xã Nội Duệ Tiên Du Bắc Ninh", "Xã Nội Duệ Bắc Ninh",
        "Xã Phật Tích Tiên Du Bắc Ninh", "Xã Phật Tích Bắc Ninh",
        "Xã Phú Lâm Tiên Du Bắc Ninh", "Xã Phú Lâm Tiên Du",
        "Xã Tân Chi Tiên Du Bắc Ninh", "Xã Tân Chi Bắc Ninh",
        "Xã Tri Phương Tiên Du Bắc Ninh", "Xã Tri Phương Bắc Ninh",
        "Xã Việt Đoàn Tiên Du Bắc Ninh", "Xã Việt Đoàn Bắc Ninh",

        # --- Huyện Gia Bình (2 thị trấn, 12 xã) ---
        "Huyện Gia Bình", "Gia Bình Bắc Ninh", "Huyện Gia Bình Bắc Ninh",
        # 2 thị trấn:
        "Thị trấn Gia Bình Gia Bình Bắc Ninh", "Thị trấn Gia Bình Bắc Ninh",
        "Thị trấn Nhân Thắng Gia Bình Bắc Ninh", "Thị trấn Nhân Thắng Bắc Ninh",
        # 12 xã:
        "Xã Bình Dương Gia Bình Bắc Ninh", "Xã Bình Dương Gia Bình",
        "Xã Cao Đức Gia Bình Bắc Ninh", "Xã Cao Đức Bắc Ninh",
        "Xã Đại Bái Gia Bình Bắc Ninh", "Xã Đại Bái Bắc Ninh", "Làng đúc đồng Đại Bái Bắc Ninh",
        "Xã Đại Lai Gia Bình Bắc Ninh", "Xã Đại Lai Bắc Ninh",
        "Xã Đông Cứu Gia Bình Bắc Ninh", "Xã Đông Cứu Bắc Ninh",
        "Xã Giang Sơn Gia Bình Bắc Ninh", "Xã Giang Sơn Bắc Ninh",
        "Xã Lãng Ngâm Gia Bình Bắc Ninh", "Xã Lãng Ngâm Gia Bình",
        "Xã Quỳnh Phú Gia Bình Bắc Ninh", "Xã Quỳnh Phú Bắc Ninh",
        "Xã Song Giang Gia Bình Bắc Ninh", "Xã Song Giang Bắc Ninh",
        "Xã Thái Bảo Gia Bình Bắc Ninh", "Xã Thái Bảo Bắc Ninh",
        "Xã Vạn Ninh Gia Bình Bắc Ninh", "Xã Vạn Ninh Bắc Ninh",
        "Xã Xuân Lai Gia Bình Bắc Ninh", "Xã Xuân Lai Bắc Ninh",

        # --- Huyện Lương Tài (1 thị trấn, 11 xã) ---
        "Huyện Lương Tài", "Lương Tài Bắc Ninh", "Huyện Lương Tài Bắc Ninh",
        # 1 thị trấn:
        "Thị trấn Thứa Lương Tài Bắc Ninh", "Thị trấn Thứa Bắc Ninh",
        # 11 xã:
        "Xã An Tập Lương Tài Bắc Ninh", "Xã An Tập Bắc Ninh",
        "Xã An Thịnh Lương Tài Bắc Ninh", "Xã An Thịnh Bắc Ninh",
        "Xã Bình Định Lương Tài Bắc Ninh", "Xã Bình Định Lương Tài",
        "Xã Lâm Thao Lương Tài Bắc Ninh", "Xã Lâm Thao Lương Tài",
        "Xã Phú Hòa Lương Tài Bắc Ninh", "Xã Phú Hòa Bắc Ninh",
        "Xã Phú Lương Lương Tài Bắc Ninh", "Xã Phú Lương Lương Tài",
        "Xã Quảng Phú Lương Tài Bắc Ninh", "Xã Quảng Phú Lương Tài",
        "Xã Quang Minh Lương Tài Bắc Ninh", "Xã Quang Minh Lương Tài",
        "Xã Tân Lãng Lương Tài Bắc Ninh", "Xã Tân Lãng Bắc Ninh",
        "Xã Trung Chính Lương Tài Bắc Ninh", "Xã Trung Chính Lương Tài",
        "Xã Trung Kênh Lương Tài Bắc Ninh", "Xã Trung Kênh Bắc Ninh",
    ]

    queries = []

    # Mở rộng các từ khóa quét cơ sở lưu trú: "khách sạn", "hotel", "resort", "villa", "homestay", "boutique hotel"
    for area in bacgiang_areas + bacninh_areas:
        if area not in exclude_areas:
            queries.extend([
                f"khách sạn {area}",
                f"hotel {area}",
                f"resort {area}",
                f"villa {area}",
                f"homestay {area}",
                f"boutique hotel {area}",
            ])

    return queries


if __name__ == "__main__":
    # Cho phép chạy theo 2 cách:
    #   1) Khong tham so (mac dinh, giu nguyen hanh vi cu):
    #        python map_scraper_hanoi_spa.py
    #      -> chay du cac query, luu vao data-hanoi-hotels.json
    #
    #   2) Co tham so (dung cho che do chay song song 2 worker qua split_map_queries.py):
    #        python map_scraper_hanoi_spa.py <output_file.json> <queries_file.json> [file_chong_trung1,file_chong_trung2,...]
    #      vi du:
    #        python map_scraper_hanoi_spa.py data-scraper-top.json map_queries_top.json data.json
    if len(sys.argv) > 1:
        output_filename = sys.argv[1]
        queries_file = sys.argv[2] if len(sys.argv) > 2 else None
        extra_dedupe_files = sys.argv[3].split(",") if len(sys.argv) > 3 else []
        max_results_arg = int(sys.argv[4]) if len(sys.argv) > 4 and sys.argv[4].isdigit() else 10000
        if len(sys.argv) > 5:
            CHROME_PROFILE_PATH = sys.argv[5]

        if queries_file and os.path.exists(queries_file):
            with open(queries_file, "r", encoding="utf-8") as f:
                search_queries = json.load(f)
            print(f"[*] Da nap {len(search_queries)} query tu '{queries_file}'.")
        else:
            print(f"[!] Khong tim thay file query '{queries_file}', dung toan bo query mac dinh.")
            search_queries = build_full_query_list()
    else:
        output_filename = "data-hanoi-hotels.json"
        extra_dedupe_files = []
        max_results_arg = 10000
        search_queries = build_full_query_list()

    scrape_google_maps_multi(search_queries, max_results=max_results_arg, output_file=output_filename, extra_dedupe_files=extra_dedupe_files)
