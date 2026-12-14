import sys
import time
import json
import re
import os
import signal
import datetime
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
USER_PROFILE = os.environ.get('USERPROFILE', os.path.expanduser('~'))
CHROME_PROFILE_PATH = os.path.join(USER_PROFILE, r"AppData\Local\Google\Chrome\User Data")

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


def extract_title_from_url(url):
    """
    Trích xuất tên địa điểm trực tiếp từ đường dẫn Google Maps URL làm dự phòng khẩn cấp
    khi trang load chậm hoặc DOM bị lỗi/không lấy được h1.
    Ví dụ: /maps/place/Nha+Hang+Ngon/... -> Nha Hang Ngon
    """
    if not url:
        return ""
    match = re.search(r'/maps/place/([^/@?]+)', url)
    if match:
        raw_name = unquote(match.group(1)).replace('+', ' ')
        return clean_text(raw_name)
    return ""


# ==================== BỘ LỌC F&B TOÀN DIỆN & LOẠI TRỪ B2B ====================
# 1. Danh sách Category bị loại trừ triệt để (B2B, Wholesaler, Cung ứng, Phi F&B)
EXCLUDE_FNB_CATEGORIES = [
    # A. B2B, bán buôn, cung ứng, sản xuất
    "seafood wholesaler", "catering food and drink supplier", "dried seafood store",
    "food manufacturer", "food products supplier", "food manufacturing supply",
    "food processing company", "food producer", "wholesaler", "wholesale food store",
    "frozen food manufacturer", "seafood farm", "staple food package", "caterer",
    # B. Bán lẻ nguyên liệu thô / Chợ thực phẩm / Cửa hàng bán lẻ phi F&B
    "health food store", "organic food store", "frozen food store", "food store",
    "meat products store", "grocery store", "fresh food market", "convenience store",
    "general store", "department store", "clothing store", "hardware store", "market",
    # C. Phi F&B, thiết bị, dịch vụ, nội thất, viễn thông, mua sắm
    "restaurant supply store", "bar restaurant furniture store", "food processing equipment",
    "kitchen supply store", "kitchen remodeler", "grill store", "building materials supplier",
    "cell phone store", "cell phone accessory store", "phone repair", "electronics store",
    "telecommunications service provider", "luggage store", "shopping mall",
    "food and beverage consultant", "business development service", "recruiter",
    "taxi service", "transportation service", "transit station", "car rental agency", "car dealer",
    "train station", "train yard", "suburban train line", "subway station", "metro station", "railway station", "railroad station",
    "bus station", "bus stop", "bus company", "bus depot", "bus charter", "car inspection station",
    "electric vehicle charging station", "second hand store",
    "ga tàu", "ga tàu hỏa", "ga xe lửa", "nhà ga", "bến xe", "bến xe khách", "trạm xe buýt",
    # D. Cơ quan công quyền, công ty, tài chính, cộng đồng
    "village hall", "city hall", "police station", "police department", "government office",
    "public safety office", "courthouse", "city courthouse", "post office", "bank", "corporate office", "holding company",
    "software company", "construction company", "logistics service",
    "property management company", "community center", "cultural house",
    # E. Y tế, giáo dục & Thú cưng (Bổ sung từ bộ lọc khách sạn)
    "hospital", "clinic", "medical clinic", "pharmacy", "drugstore", "veterinarian", "animal hospital",
    "community health center", "community health centre", "health center", "health centre",
    "educational institution", "education center", "kindergarten", "preschool", "nursery school",
    "day care", "child care", "school", "primary school", "high school", "university", "college",
    "vocational school", "public school", "public library",
    "pet groomer", "pet sitter", "pet store", "pet supply store",
    # F. Làm đẹp, Cắt tóc, Tiệm tóc, Giặt ủi & Xe cộ (Khắc phục lỗi Barber shop & Car wash)
    "barber shop", "barber", "hair salon", "hairdresser", "beauty salon",
    "car wash", "auto repair shop", "car repair", "gas station", "garage",
    # G. Địa điểm sự kiện, lưu trú, giải trí, tôn giáo, cư trú phi F&B (ĐÃ CHO PHÉP WEDDING VENUE / TIỆC CƯỚI)
    "wedding planner", "wedding service", "wedding store", "wedding photographer", "bridal shop",
    "event planner", "training center", "bus stop", "tourist attraction",
    "rv park", "farm", "fishing pond", "barbecue area", "religious institution", "catholic church", "church",
    "buddhist temple", "temple", "pagoda", "place of worship",
    "housing complex", "condominium complex", "apartment building",
    "internet cafe", "video game store", "video game rental store", "gaming center", "electrical supply store",
    "video karaoke", "cabaret club", "night club", "badminton complex", "internet shop",
    "fishing camp", "fishing lake", "fishing area", "fishing store",
    "campground", "camping", "glamping", "corporate campus",
    "children's camp", "children’s camp", "children camp",
    "children's amusement center", "children’s amusement center", "children amusement center",
    "children's club", "children’s club", "children's party service", "children’s party service",
    "indoor playground", "playground", "trại trẻ em", "trại hè thiếu nhi",
    # H. Rác giao diện Google Maps
    "add hours", "add a photo"
]

# 2. Danh sách từ khóa cấm trong Tên và Category (B2B, thiết bị, vật tư, lưu trú, công quyền, y tế, giáo dục)
EXCLUDED_FNB_KEYWORDS = [
    # B2B & Chuỗi cung ứng
    "wholesaler", "supplier", "manufacturer", "processing company",
    "bán buôn", "ban buon", "đại lý sỉ", "dai ly si", "kho sỉ", "kho si",
    "tổng kho", "tong kho", "phân phối", "phan phoi",
    "công ty", "cong ty", "cty", "tnhh", "cổ phần", "co phan", "jsc",
    "xí nghiệp", "xi nghiep", "tổng công ty", "tong cong ty", "tập đoàn", "tap doan", "văn phòng đại diện",
    "nhà máy", "nha may",
    # Cơ quan công quyền, hành chính & Đoàn thể (Bổ sung từ bộ lọc khách sạn)
    "công an", "cong an", "cảnh sát", "canh sat",
    "ủy ban", "uy ban", "ubnd", "hội đồng nhân dân", "hdnd",
    "chi cục", "chi cuc", "tòa án", "toa an", "viện kiểm sát",
    "trụ sở", "tru so", "ban chỉ huy", "nhà văn hóa", "nha van hoa",
    "tổ dân phố", "to dan pho", "hợp tác xã", "hop tac xa", "htx",
    "trạm điện", "nghĩa trang", "nghia trang",
    # Y tế & Giáo dục (Bổ sung từ bộ lọc khách sạn)
    "bệnh viện", "benh vien", "phòng khám", "phong kham",
    "trạm y tế", "tram y te", "trung tâm y tế", "trung tam y te", "nhà thuốc", "nha thuoc", "hiệu thuốc", "hieu thuoc",
    "trường học", "truong hoc", "nhà trường", "nha truong", "mầm non", "mam non", "tiểu học", "tieu hoc",
    "thcs", "thpt", "đại học", "dai hoc", "cao đẳng", "cao dang", "học viện", "hoc vien",
    "giáo dục", "giao duc",
    # Tài chính, Bưu điện, Dịch vụ cá nhân, Xe cộ & Giặt là (Bổ sung từ bộ lọc khách sạn)
    "ngân hàng", "ngan hang", "bưu điện", "buu dien", "cầm đồ", "cam do",
    "garage", "sửa xe", "sua xe", "rửa xe", "rua xe",
    "cắt tóc", "cat toc", "barber", "hair salon", "tiệm tóc", "tiem toc",
    "tiệm may", "tiem may", "giặt là", "giat la", "giặt ủi", "giat ui",
    # Trại chăn nuôi (Bổ sung từ bộ lọc khách sạn)
    "trại gà", "trại heo", "trại lợn", "trại vịt", "trại bò", "trại giống",
    # Thiết bị, Vật tư & Xưởng phi F&B
    "vật tư", "vat tu", "thiết bị bếp", "thiet bi bep", "máy chế biến", "may che bien",
    "nội thất", "noi that", "vật liệu xây dựng", "vat lieu xay dung", "sửa chữa", "sua chua",
    "nhôm kính", "nhom kinh", "cơ khí", "co khi",
    "điện máy", "dien may", "điện lạnh", "dien lanh", "điện tử", "dien tu", "điện nước", "dien nuoc",
    "thiết bị điện", "thiet bi dien", "điện thoại", "dien thoai", "điện", "dien",
    # Bất động sản, du lịch, lưu trú
    "bất động sản", "bat dong san", "du lịch", "du lich", "tourist", "tour operator",
    "khách sạn", "khach san", "hotel", "homestay", "resort", "motel", "nhà nghỉ", "nha nghi",
    # Dịch vụ khác, Game & Dịch vụ cưới hỏi phi ẩm thực (Studio, váy cưới, chụp ảnh)
    "game", "quán game", "quan game", "tiệm game", "tiem game", "phòng game", "phong game", "cầu lông", "cau long",
    "cyber game", "gaming", "game center", "quán net", "quan net", "phòng net", "phong net",
    "tiệm net", "tiem net", "quán nét", "quan nét", "quán internet",
    "karaoke", "massage", "thú cưng", "thu cung", "pet shop", "thú y", "thu y",
    "chụp ảnh", "chup anh", "studio", "áo cưới", "ao cuoi", "váy cưới", "vay cuoi", "nhiếp ảnh", "make up",
    "bia mộ", "bia mo", "khắc bia", "khac bia", "bia đá", "bia da", "bắn bia", "ban bia", "bida", "bi-a", "billiards",
    # Hồ câu cá & Dã ngoại
    "hồ câu cá", "ho cau ca", "câu cá", "cau ca",
    # Bến bãi, Nhà ga, Trạm tàu xe
    "ga tàu", "ga tau", "ga xe lửa", "ga xe lua", "bến xe", "ben xe", "trạm xe buýt", "tram xe buyt"
]

# 3. Danh mục nhạy cảm & Từ khóa cứu dữ liệu (Context-aware Rescue Rules)
AMBIGUOUS_CATEGORIES = [
    "butcher shop", "seafood market", "hotel", "5-star hotel", "event venue", "convention center"
]

STRONG_DINING_KEYWORDS = [
    "buffet", "lẩu", "lau", "nướng", "nuong", "bbq", "grill",
    "nhà hàng", "nha hang", "quán", "quan", "bistro", "ẩm thực", "am thuc",
    "restaurant", "dining", "rooftop", "bar", "tiệc cưới", "tiec cuoi", "wedding venue", "sảnh tiệc",
    "cơm tấm", "com tam", "cơm niêu", "com nieu", "quán ốc", "quan oc",
    "quán nhậu", "quan nhau", "bún đậu", "bun dau", "bún chả", "bun cha",
    "bia hơi", "bia hoi", "trà sữa", "tra sua"
]

# 4. Danh mục Category F&B hợp lệ (Whitelist)
CATEGORY_FNB_KEYWORDS = [
    # Tiệc cưới & Sự kiện ẩm thực
    "wedding venue", "banquet hall", "trung tâm tiệc cưới", "nhà hàng tiệc cưới", "tiệc cưới",
    # Nhà hàng & Ẩm thực (Mọi quốc gia & phân khúc)
    "restaurant", "nhà hàng", "nha hang", "bistro", "diner", "eatery", "canteen", "cafeteria",
    "food court", "hawker stall", "deli", "snack bar", "fast food", "takeout", "delivery",
    "vietnamese", "asian", "korean", "japanese", "chinese", "thai", "indian", "italian",
    "french", "american", "mexican", "taiwanese", "spanish", "singaporean", "western", "european",
    # Món ăn & Chuyên đề
    "seafood", "hải sản", "hai san", "barbecue", "bbq", "grill", "lẩu", "lau", "hot pot",
    "nướng", "nuong", "pho", "phở", "bún", "bun", "noodle", "mì", "rice", "cơm", "com",
    "sushi", "ramen", "udon", "dim sum", "dumpling", "steak", "pizza", "burger", "hamburger",
    "taco", "tapas", "chicken", "gà", "ga", "duck", "vịt", "vit", "fish", "cá", "ca",
    "porridge", "cháo", "chao", "tofu", "đậu phụ", "yakiniku", "izakaya", "crab", "oyster",
    "vegetarian", "chay", "vegan",
    # Cafe, Trà sữa, Đồ uống, Bar, Bia
    "coffee", "cafe", "cà phê", "ca phe", "tea", "trà", "tra", "bubble tea", "milk tea",
    "juice", "sinh tố", "smoothie", "bar", "pub", "brewpub", "brewery", "brewing", "beer", "bia", "wine", "cocktail",
    "gastropub", "lounge", "beer garden", "beer hall", "tea house",
    # Bánh & Tráng miệng
    "bakery", "tiệm bánh", "tiem banh", "pastry", "cake", "dessert", "chè", "che",
    "ice cream", "kem", "gelato", "sweet", "waffle", "pancake", "donut", "ice cream shop", "dessert shop"
]

# 5. Từ khóa trong Tên địa điểm hợp lệ (Whitelist Title - Ưu tiên 2 khi Category chung chung/thiếu)
# Đã được làm giàu toàn diện từ tệp tham khảo 9000+ Nhà hàng Hà Nội
TITLE_FNB_KEYWORDS = [
    # 1. Cơm & Quán ăn bình dân, cơm văn phòng, xôi
    "cơm tấm", "com tam", "cơm niêu", "com nieu", "cơm bình dân", "com binh dan",
    "cơm gà", "com ga", "cơm rang", "com rang", "cơm thố", "com tho", "cơm văn phòng", "com van phong",
    "cơm sườn", "com suon", "cơm lam", "com lam", "bếp cơm", "bep com", "tiệm cơm", "tiem com",
    "quán cơm", "quan com", "cơm gia đình", "cơm xuất", "cơm đảo", "com dao", "cơm đĩa", "cơm hộp",
    "cơm trộn", "xôi", "xoi", "xôi xéo", "xôi gà", "xôi bắp", "xôi thịt", "xôi xíu", "quán xôi", "tiệm xôi",

    # 2. Quán Nhậu, Bia Hơi, Mồi Nhậu & Đặc sản
    "quán nhậu", "quan nhau", "nhậu", "nhau", "bia hơi", "bia hoi", "bia tươi", "bia tuoi",
    "bia cỏ", "bia co", "quán bia", "quan bia", "craft beer", "bia thủ công", "beer club", "beer",
    "bia ", " bia", "tiệm bia", "tiem bia", "vườn bia", "vuon bia", "trạm bia", "tram bia",
    "thế giới bia", "the gioi bia", "hội quán bia", "vị bia",
    "mồi nhậu", "moi nhau", "lòng lợn", "long lon", "tiết canh", "tiet canh", "lòng rán", "lòng nướng",
    "dồi sụn", "doi sun", "lòng se điếu", "nầm nướng", "nam nuong", "nầm bò", "lai rai",
    "thịt chó", "thit cho", "thịt cầy", "thit cay", "thịt trâu", "thit trau", "trâu giật", "trau giat",
    "trâu nhúng mẻ", "dê tươi", "de tuoi", "dê ré", "dê núi", "de nui", "dê chao", "lẩu dê", "nhậu đêm",

    # 3. Quán Ốc, Hải Sản & Đồ Biển
    "quán ốc", "quan oc", "ốc luộc", "oc luoc", "ốc xào", "oc xao", "ốc hương", "oc huong",
    "ốc móng tay", "ngao hấp", "ngao hap", "sò huyết", "so huyet", "hàu nướng", "hau nuong",
    "hàu phô mai", "hải sản", "hai san", "hải sản tươi sống", "vựa hải sản", "tôm nướng",
    "cua cà mau", "ghẹ hấp", "mực nướng", "bạch tuộc", "seafood", "càng ghẹ", "ốc nóng", "ốc cay", "cháo hải sản",

    # 4. Lẩu, Nướng & Hotpot, BBQ
    "lẩu nướng", "lau nuong", "lẩu", "lau", "nướng", "nuong", "bbq", "grill", "hotpot", "yakiniku",
    "lẩu ếch", "lau ech", "lẩu cua đồng", "lau cua dong", "lẩu riêu cua", "lau rieu cua",
    "lẩu bò", "lau bo", "lẩu thái", "lau thai", "lẩu gà lá é", "lẩu gà", "lẩu nấm", "lau nam",
    "lẩu dê", "lau de", "lẩu hơi", "lẩu cháo", "bò sốt hàu", "bò nhúng dấm", "nướng ngói",
    "nướng bơ", "nướng chảo", "nướng vỉa hè", "nướng than hoa", "buffet nướng", "buffet lẩu",
    "bò né", "bò tơ", "bo to", "bò tơ quán mộc", "bò tơ tây ninh", "bò tơ củ chi",

    # 5. Món Nước, Sợi Truyền Thống & Quốc Tế (Phở, Bún, Mì, Noodle, Bánh Canh, Hủ Tiếu, Cháo)
    "noodle", "noodles", "tiệm mì", "tiem mi", "quán mì", "quan mi", "mì cay", "my cay", "mì quảng",
    "mì vằn thắn", "mỳ vằn thắn", "mì trộn", "mi tron", "mì xào", "mi xao", "mì kéo", "mi keo",
    "mì gà tần", "mì vịt tiềm", "mì ramen", "ramen", "udon", "soba", "pasta", "spaghetti",
    "phở", "pho", "phở bò", "phở gà", "phở cuốn", "phở xào", "phở tái lăn", "phở sốt vang", "phở bát đá",
    "phở lý quốc sư", "phở thìn", "bún", "bun", "bún chả", "bun cha", "bún đậu", "bun dau", "mắm tôm", "mam tom",
    "bún cá", "bun ca", "bún riêu", "bun rieu", "bún bò huế", "bun bo hue", "bún bò", "bun bo",
    "bún hải sản", "bún ốc", "bun oc", "bún ngan", "bun ngan", "ngan cháy tỏi", "bún vịt", "bún thang", "bún mọc",
    "bún cá cay", "bún đậu mẹt", "bánh cuốn", "banh cuon", "bánh đa cua", "banh da cua", "bánh canh", "banh canh",
    "bánh canh ghẹ", "hủ tiếu", "hu tieu", "sủi cảo", "sui cao", "dimsum", "dim sum", "cháo lòng", "cháo sườn",
    "cháo ếch", "cháo trai", "cháo gà", "cháo vịt", "bánh mì chảo", "bánh mì cay", "bánh xèo", "banh xeo", "bánh tôm",

    # 6. Trà Sữa, Cafe, Trà Chanh, Tea & Đồ Uống
    "tea", "milk tea", "bubble tea", "boba", "matcha", "tiệm trà", "tiem tra", "quán trà", "quan tra",
    "trà sữa", "tra sua", "trà chanh", "tra chanh", "trà tắc", "tra tac", "trà đào", "tra dao",
    "trà mãng cầu", "trà hoa quả", "trà trái cây", "trà ô long", "nước mía", "dừa dầm", "nước dừa",
    "cà phê", "ca phe", "cafe", "coffee", "cà phê muối", "ca phe muoi", "cà phê trứng", "ca phe trung",
    "cà phê cốt dừa", "bạc xỉu", "bac xiu", "cafe cóc", "espresso", "latte", "cappuccino", "cold brew",
    "nước ép", "nuoc ep", "sinh tố", "sinh to", "juice", "smoothie",

    # 7. Bánh Ngọt, Kem, Chè & Tráng Miệng
    "tiệm bánh", "tiem banh", "bánh ngọt", "bakery", "pastry", "bánh sinh nhật", "bánh kem",
    "quán chè", "quan che", "tiệm chè", "chè ", "che ", "chè bưởi", "chè sầu", "chè thái", "chè khúc bạch", "tào phớ", "tao pho",
    "sữa chua trân châu", "sua chua tran chau", "sữa chua dẻo", "tiệm kem", "tiem kem", "kem bơ", "kem dừa",
    "kem xôi", "ice cream", "gelato", "bingsu",

    # 8. Đồ Ăn Vặt & Món Đường Phố
    "ăn vặt", "an vat", "nem nướng", "nem nuong", "nem chua rán", "nem chua ran", "nem lụi",
    "chân gà sả ớt", "chân gà nướng", "chân gà sốt thái", "nộm bò khô", "cút lộn xào me",
    "bánh tráng nướng", "bánh tráng trộn", "bánh tráng cuộn", "phô mai que", "xiên que", "xiên bẩn",
    "bánh mì", "banh mi", "bánh bao", "bánh gối", "bánh rán",

    # 9. Chuyên Đề Gà, Vịt, Thịt & Đặc Sản
    "gà tươi", "ga tuoi", "gà ta", "gà đồi", "gà nướng lu", "gà tần", "gà ủ muối", "gà rán", "gà mẹt",
    "chicken", "gà không lối thoát", "cơm gà xối mỡ", "vịt ", "vit ", "vịt cỏ", "vit co", "vịt quay", "vit quay",
    "vịt nướng", "vịt om sấu", "quán vịt", "tiệm vịt", "heo quay", "thịt nướng", "chả cá lã vọng",
    "chả cá", "cha ca", "chả mực", "lợn mán", "thắng cố", "cá tầm", "cá hồi", "cá chép giòn",

    # 10. Đồ Chay & Thực Dưỡng
    "chay", "quán chay", "quan chay", "cơm chay", "com chay", "lẩu chay", "lau chay", "buffet chay",
    "chay dưỡng sinh", "chay thực dưỡng", "tâm chay", "chay an lạc", "ẩm thực chay", "vegetarian", "vegan",

    # 11. Chuỗi & Thương hiệu F&B nổi tiếng từ file tham khảo
    "chang hi", "gogi", "kichi", "manwah", "haidilao", "dookki", "jollibee", "lotteria", "kfc", "texas chicken",
    "mcdonald", "sumo bbq", "king bbq", "hotpot story", "meat plus", "thai express", "pizza company",
    "pizza hut", "domino", "marukame", "daruma", "isushi", "yakimono", "kpub", "buk buk", "koi thé",
    "gong cha", "tocotoco", "ding tea", "phúc long", "highlands", "starbucks", "the coffee house",

    # 12. Ẩm thực Châu Á & Quốc tế
    "kimbap", "gimbap", "tokbokki", "tobokki", "tteokbokki", "samgyetang", "bibimbap", "bulgogi",
    "sushi", "sashimi", "dimsum", "dim sum", "há cảo", "sủi cảo", "taco", "tapas", "pizza",
    "burger", "hamburger", "steak", "bít tết",

    # 13. Tiệc Cưới & Sự Kiện Ẩm Thực
    "tiệc cưới", "tiec cuoi", "wedding venue", "wedding restaurant", "trung tâm tiệc cưới", "trung tam tiec cuoi",
    "nhà hàng tiệc cưới", "nha hang tiec cuoi", "trung tâm hội nghị tiệc cưới", "sảnh tiệc", "sanh tiec",

    # 14. Loại hình chung & Quốc tế
    "nhà hàng", "nha hang", "quán ăn", "quan an", "quán", "quan", "tiệm ăn", "tiem an",
    "ẩm thực", "am thuc", "bếp", "bep", "buffet", "búp phê", "bistro", "restaurant", "dining", "eatery"
]


def is_restaurant(title, category):
    """
    Bộ lọc F&B toàn diện (Nhà hàng, Quán ăn, Đồ uống, Cafe, Bánh, Mô hình ngách):
    1. Kiểm tra Category rác / Blacklist B2B / Phi F&B
    2. Kiểm tra Blacklist từ khóa cấm trong Tên và Category (loại trừ B2B, vật tư, máy móc...)
    3. Áp dụng quy tắc ngoại lệ: Cứu các quán có Category nghi vấn (như Butcher shop / Hotel)
       nếu Tên quán chứa từ khóa ăn uống rõ ràng (như Kong Buffet, Lẩu Nướng...)
    4. Mức ưu tiên 1: Chấp nhận nếu Category thuộc Whitelist F&B hợp lệ
    5. Mức ưu tiên 2: Chấp nhận nếu Tên quán (Title) chứa từ khóa F&B hợp lệ
    """
    if not title:
        return False

    title_clean = title.strip()

    # Chuẩn hóa nháy đơn (curly quotes / typographic apostrophes) về dấu nháy đơn ASCII chuẩn '
    title_lower = re.sub(r"[\u2018\u2019\u201a\u201b\u00b4\`]", "'", title_clean.lower())
    title_lower = re.sub(r'[\u201c\u201d\u201e\u201f]', '"', title_lower)

    cat_raw = (category or "").strip()
    cat_lower = re.sub(r"[\u2018\u2019\u201a\u201b\u00b4\`]", "'", cat_raw.lower())
    cat_lower = re.sub(r'[\u201c\u201d\u201e\u201f]', '"', cat_lower)


    # 1. Loại bỏ các tiêu đề rác hoặc quá ngắn
    if len(title_clean) <= 2 or title_lower in ["n/a", "add website", "google maps", "xem thêm"]:
        return False

    # 2. Xử lý ngoại lệ cho các Category nhạy cảm (Butcher shop, Hotel, Seafood market...)
    is_ambiguous = any(ac in cat_lower for ac in AMBIGUOUS_CATEGORIES)
    has_strong_dining = any(sk in title_lower for sk in STRONG_DINING_KEYWORDS)

    if is_ambiguous:
        if has_strong_dining:
            return True
        else:
            return False

    # 3. Kiểm tra danh mục bị cấm (B2B, Wholesaler, Nhà sản xuất, Phi F&B)
    if cat_lower == "store":
        return False

    for ex_cat in EXCLUDE_FNB_CATEGORIES:
        if ex_cat in cat_lower:
            return False

    # 4. Kiểm tra từ khóa cấm trong Title hoặc Category
    for ex_kw in EXCLUDED_FNB_KEYWORDS:
        if ex_kw in title_lower or ex_kw in cat_lower:
            # Ngoại lệ an toàn: không loại trừ chuỗi Marugame Udon nổi tiếng nếu dính từ cấm "game"
            if ex_kw == "game" and "marugame" in title_lower:
                continue
            # Ngoại lệ an toàn: không loại trừ phố Điện Biên Phủ, Cột Điện Quán, Bốt Điện Quán, Cầu Diễn nếu dính từ cấm "điện"
            if ex_kw in ["điện", "dien"] and any(safe in title_lower for safe in ["điện biên phủ", "dien bien phu", "cột điện", "cot dien", "bốt điện", "bot dien", "cầu diễn", "cau dien"]):
                continue
            return False

    # 5. Mức ưu tiên 1: Kiểm tra categoryName
    if cat_lower and any(kw in cat_lower for kw in CATEGORY_FNB_KEYWORDS):
        return True

    # 6. Mức ưu tiên 2: Kiểm tra Title (Tên quán)
    if title_lower and any(kw in title_lower for kw in TITLE_FNB_KEYWORDS):
        return True

    return False


def extract_category(page):
    """
    Lấy category/loại hình hiển thị ngay dưới tên địa điểm trên Google Maps.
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
        'div.LBgpqf .mgr77e',
        'div.skqShb .mgr77e',
        'div.TIHn2 .mgr77e',
        'div.LBgpqf button[jsaction*="category"]',
        'div.skqShb button[jsaction*="category"]',
        'div.TIHn2 button[jsaction*="category"]',
        'button[jsaction*="category"]',
        'button[jsaction*="pane.rating.category"]',
        '.mgr77e',
        'div.LBgpqf button',
    ]
    for sel in selectors:
        try:
            elements = page.locator(sel).all()
            for el in elements:
                text = clean_text(el.inner_text())
                # Loại bỏ ký tự phân cách như dấu chấm tròn ở đầu (ví dụ: "· Nhà hàng" -> "Nhà hàng")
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
    return os.path.join(LINKS_FOLDER, f"links_restaurant_worker{worker_id}.json")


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
    """Lấy đường dẫn file cờ dựa trên tên file output (ví dụ: Flag_Worker/flag_restaurant_worker1.json)."""
    os.makedirs(FLAGS_FOLDER, exist_ok=True)
    match = re.search(r'(\d+)', os.path.basename(output_file))
    worker_id = match.group(1) if match else "1"
    return os.path.join(FLAGS_FOLDER, f"flag_restaurant_worker{worker_id}.json")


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
    os.makedirs(os.path.dirname(flag_file), exist_ok=True)
    flag_data["updated_at"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    tmp = flag_file + ".tmp"
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(flag_data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, flag_file)


def scrape_google_maps_multi(queries, max_results=5000, output_file="data_restaurants.json", extra_dedupe_files=None):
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
    print(f"  Tổng links hiện có: {len(place_urls)} | Đã lưu: {len(existing_records)} nhà hàng")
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
                            # Lọc sớm nếu tên trên URL đã chứa từ khóa bị cấm (B2B, cung ứng, vật tư, máy móc, lưu trú...)
                            url_title = extract_title_from_url(href).lower()
                            if url_title and any(ex in url_title for ex in EXCLUDED_FNB_KEYWORDS):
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
        print(f"  Đã ghi nhận: {len(processed_keys_set)} keys đã xử lý | Đã lưu: {len(existing_records)} nhà hàng")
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

                # Lọc: chỉ lấy các địa điểm nhà hàng hợp lệ
                if not is_restaurant(title, category):
                    print(f"  [{i+1}/{len(place_urls)}] Bỏ qua (không phải nhà hàng hợp lệ): {title} ({category})")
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
                    "cuisineType": category,   # loại hình, lấy trực tiếp từ Google Maps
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
        print(f"  ➜ Chạy lại để tiếp tục từ vị trí cờ đã lưu!")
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


# ==================== KHU VỰC KHỞI CHẠY SCRIPT ====================
def build_full_query_list(exclude_areas=None):
    """
    Xây dựng đầy đủ danh sách query tìm nhà hàng/quán ăn cho toàn bộ 2 tỉnh: Bắc Giang, Bắc Ninh.
    Bao gồm toàn bộ các thành phố, thị xã, huyện cùng tất cả phường, xã, thị trấn và địa danh nổi tiếng.
    Tất cả các query đều được neo (anchor) địa lý bằng hậu tố "Bắc Giang", "Bắc Ninh" để chống nhảy map.
    exclude_areas: tập hợp tên khu vực muốn BỎ QUA.
    """
    exclude_areas = set(exclude_areas or [])

    # 1. Các khu vực thuộc tỉnh Bắc Giang -> Neo bằng "Bắc Giang"
    bacgiang_areas = [
        # --- Thành phố Bắc Giang (21 phường, 10 xã) ---
        "Thành phố Bắc Giang Bắc Giang", "Bắc Giang Bắc Giang", "Chùa Vĩnh Nghiêm Bắc Giang Bắc Giang",
        "Thành cổ Xương Giang Bắc Giang", "phường Dĩnh Kế Bắc Giang Bắc Giang", "phường Đa Mai Bắc Giang Bắc Giang",
        "phường Hoàng Văn Thụ Bắc Giang Bắc Giang", "phường Lê Lợi Bắc Giang Bắc Giang", "phường Mỹ Độ Bắc Giang Bắc Giang",
        "phường Ngô Quyền Bắc Giang Bắc Giang", "phường Thọ Xương Bắc Giang Bắc Giang", "phường Trần Nguyên Hãn Bắc Giang Bắc Giang",
        "phường Trần Phú Bắc Giang Bắc Giang", "phường Xương Giang Bắc Giang Bắc Giang", "phường Nham Biền Bắc Giang Bắc Giang",
        "phường Tân An Bắc Giang Bắc Giang", "phường Cảnh Thụy Bắc Giang Bắc Giang", "phường Đồng Sơn Bắc Giang Bắc Giang",
        "phường Dĩnh Trì Bắc Giang Bắc Giang", "phường Hương Gián Bắc Giang Bắc Giang", "phường Nội Hoàng Bắc Giang Bắc Giang",
        "phường Song Khê Bắc Giang Bắc Giang", "phường Song Mai Bắc Giang Bắc Giang", "phường Tân Mỹ Bắc Giang Bắc Giang",
        "phường Tân Tiến Bắc Giang Bắc Giang", "xã Đồng Phúc Bắc Giang Bắc Giang", "xã Đồng Việt Bắc Giang Bắc Giang",
        "xã Đức Giang Bắc Giang Bắc Giang", "xã Lãng Sơn Bắc Giang Bắc Giang", "xã Quỳnh Sơn Bắc Giang Bắc Giang",
        "xã Tân Liễu Bắc Giang Bắc Giang", "xã Tiến Dũng Bắc Giang Bắc Giang", "xã Trí Yên Bắc Giang Bắc Giang",
        "xã Tư Mại Bắc Giang Bắc Giang", "xã Xuân Phú Bắc Giang Bắc Giang",

        # --- Thị xã Chũ (5 phường, 5 xã) ---
        "Thị xã Chũ Bắc Giang", "Chũ Bắc Giang", "phường Chũ Chũ Bắc Giang",
        "phường Hồng Giang Chũ Bắc Giang", "phường Phượng Sơn Chũ Bắc Giang", "phường Thanh Hải Chũ Bắc Giang",
        "phường Trù Hựu Chũ Bắc Giang", "xã Kiên Lao Chũ Bắc Giang", "xã Kiên Thành Chũ Bắc Giang",
        "xã Mỹ An Chũ Bắc Giang", "xã Nam Dương Chũ Bắc Giang", "xã Quý Sơn Chũ Bắc Giang",

        # --- Thị xã Việt Yên (9 phường, 8 xã) ---
        "Thị xã Việt Yên Bắc Giang", "Việt Yên Bắc Giang", "Chùa Bổ Đà Bắc Giang",
        "Khu công nghiệp Vân Trung Bắc Giang", "Khu công nghiệp Quang Châu Bắc Giang", "phường Bích Động Việt Yên Bắc Giang",
        "phường Hồng Thái Việt Yên Bắc Giang", "phường Nếnh Việt Yên Bắc Giang", "phường Ninh Sơn Việt Yên Bắc Giang",
        "phường Quang Châu Việt Yên Bắc Giang", "phường Quảng Minh Việt Yên Bắc Giang", "phường Tăng Tiến Việt Yên Bắc Giang",
        "phường Tự Lạn Việt Yên Bắc Giang", "phường Vân Trung Việt Yên Bắc Giang", "xã Hương Mai Việt Yên Bắc Giang",
        "xã Minh Đức Việt Yên Bắc Giang", "xã Nghĩa Trung Việt Yên Bắc Giang", "xã Thượng Lan Việt Yên Bắc Giang",
        "xã Tiên Sơn Việt Yên Bắc Giang", "xã Trung Sơn Việt Yên Bắc Giang", "xã Vân Hà Việt Yên Bắc Giang",
        "xã Việt Tiến Việt Yên Bắc Giang",

        # --- Huyện Hiệp Hòa (2 thị trấn, 17 xã) ---
        "Huyện Hiệp Hòa Bắc Giang", "Hiệp Hòa Bắc Giang", "thị trấn Thắng Hiệp Hòa Bắc Giang",
        "thị trấn Bắc Lý Hiệp Hòa Bắc Giang", "xã Châu Minh Hiệp Hòa Bắc Giang", "xã Đại Thành Hiệp Hòa Bắc Giang",
        "xã Đoan Bái Hiệp Hòa Bắc Giang", "xã Đông Lỗ Hiệp Hòa Bắc Giang", "xã Danh Thắng Hiệp Hòa Bắc Giang",
        "xã Hoàng An Hiệp Hòa Bắc Giang", "xã Hoàng Vân Hiệp Hòa Bắc Giang", "xã Hòa Sơn Hiệp Hòa Bắc Giang",
        "xã Hợp Thịnh Hiệp Hòa Bắc Giang", "xã Hùng Thái Hiệp Hòa Bắc Giang", "xã Lương Phong Hiệp Hòa Bắc Giang",
        "xã Mai Đình Hiệp Hòa Bắc Giang", "xã Mai Trung Hiệp Hòa Bắc Giang", "xã Ngọc Sơn Hiệp Hòa Bắc Giang",
        "xã Quang Minh Hiệp Hòa Bắc Giang", "xã Thái Sơn Hiệp Hòa Bắc Giang", "xã Thường Thắng Hiệp Hòa Bắc Giang",
        "xã Xuân Cẩm Hiệp Hòa Bắc Giang",

        # --- Huyện Lạng Giang (2 thị trấn, 17 xã) ---
        "Huyện Lạng Giang Bắc Giang", "Lạng Giang Bắc Giang", "thị trấn Vôi Lạng Giang Bắc Giang",
        "thị trấn Kép Lạng Giang Bắc Giang", "xã An Hà Lạng Giang Bắc Giang", "xã Đại Lâm Lạng Giang Bắc Giang",
        "xã Đào Mỹ Lạng Giang Bắc Giang", "xã Dương Đức Lạng Giang Bắc Giang", "xã Hương Lạc Lạng Giang Bắc Giang",
        "xã Hương Sơn Lạng Giang Bắc Giang", "xã Mỹ Hà Lạng Giang Bắc Giang", "xã Mỹ Thái Lạng Giang Bắc Giang",
        "xã Nghĩa Hòa Lạng Giang Bắc Giang", "xã Nghĩa Hưng Lạng Giang Bắc Giang", "xã Quang Thịnh Lạng Giang Bắc Giang",
        "xã Tân Dĩnh Lạng Giang Bắc Giang", "xã Tân Hưng Lạng Giang Bắc Giang", "xã Tân Thanh Lạng Giang Bắc Giang",
        "xã Thái Đào Lạng Giang Bắc Giang", "xã Tiên Lục Lạng Giang Bắc Giang", "xã Xuân Hương Lạng Giang Bắc Giang",
        "xã Xương Lâm Lạng Giang Bắc Giang", "xã Yên Mỹ Lạng Giang Bắc Giang",

        # --- Huyện Lục Nam (2 thị trấn, 22 xã) ---
        "Huyện Lục Nam Bắc Giang", "Lục Nam Bắc Giang", "Suối Mỡ Lục Nam Bắc Giang",
        "thị trấn Đồi Ngô Lục Nam Bắc Giang", "thị trấn Phương Sơn Lục Nam Bắc Giang", "xã Bắc Lũng Lục Nam Bắc Giang",
        "xã Bảo Đài Lục Nam Bắc Giang", "xã Bảo Sơn Lục Nam Bắc Giang", "xã Bình Sơn Lục Nam Bắc Giang",
        "xã Cẩm Lý Lục Nam Bắc Giang", "xã Chu Điện Lục Nam Bắc Giang", "xã Cương Sơn Lục Nam Bắc Giang",
        "xã Đan Hội Lục Nam Bắc Giang", "xã Đông Hưng Lục Nam Bắc Giang", "xã Đông Phú Lục Nam Bắc Giang",
        "xã Huyền Sơn Lục Nam Bắc Giang", "xã Khám Lạng Lục Nam Bắc Giang", "xã Lan Mẫu Lục Nam Bắc Giang",
        "xã Lục Sơn Lục Nam Bắc Giang", "xã Nghĩa Phương Lục Nam Bắc Giang", "xã Tam Dị Lục Nam Bắc Giang",
        "xã Thanh Lâm Lục Nam Bắc Giang", "xã Tiên Nha Lục Nam Bắc Giang", "xã Trường Giang Lục Nam Bắc Giang",
        "xã Trường Sơn Lục Nam Bắc Giang", "xã Vô Tranh Lục Nam Bắc Giang", "xã Vũ Xá Lục Nam Bắc Giang",
        "xã Yên Sơn Lục Nam Bắc Giang",

        # --- Huyện Lục Ngạn (2 thị trấn, 17 xã) ---
        "Huyện Lục Ngạn Bắc Giang", "Lục Ngạn Bắc Giang", "Hồ Cấm Sơn Bắc Giang",
        "Hồ Khuôn Thần Bắc Giang", "thị trấn Phì Điền Lục Ngạn Bắc Giang", "thị trấn Biển Động Lục Ngạn Bắc Giang",
        "xã Biên Sơn Lục Ngạn Bắc Giang", "xã Cấm Sơn Lục Ngạn Bắc Giang", "xã Đèo Gia Lục Ngạn Bắc Giang",
        "xã Đồng Cốc Lục Ngạn Bắc Giang", "xã Giáp Sơn Lục Ngạn Bắc Giang", "xã Hộ Đáp Lục Ngạn Bắc Giang",
        "xã Kim Sơn Lục Ngạn Bắc Giang", "xã Phong Minh Lục Ngạn Bắc Giang", "xã Phong Vân Lục Ngạn Bắc Giang",
        "xã Phú Nhuận Lục Ngạn Bắc Giang", "xã Sa Lý Lục Ngạn Bắc Giang", "xã Sơn Hải Lục Ngạn Bắc Giang",
        "xã Tân Hoa Lục Ngạn Bắc Giang", "xã Tân Lập Lục Ngạn Bắc Giang", "xã Tân Mộc Lục Ngạn Bắc Giang",
        "xã Tân Quang Lục Ngạn Bắc Giang", "xã Tân Sơn Lục Ngạn Bắc Giang",

        # --- Huyện Sơn Động (2 thị trấn, 15 xã) ---
        "Huyện Sơn Động Bắc Giang", "Sơn Động Bắc Giang", "Khu du lịch Tây Yên Tử Bắc Giang",
        "thị trấn An Châu Sơn Động Bắc Giang", "thị trấn Tây Yên Tử Sơn Động Bắc Giang", "xã An Bá Sơn Động Bắc Giang",
        "xã An Lạc Sơn Động Bắc Giang", "xã Cẩm Đàn Sơn Động Bắc Giang", "xã Dương Hưu Sơn Động Bắc Giang",
        "xã Đại Sơn Sơn Động Bắc Giang", "xã Giáo Liêm Sơn Động Bắc Giang", "xã Hữu Sản Sơn Động Bắc Giang",
        "xã Lệ Viễn Sơn Động Bắc Giang", "xã Long Sơn Sơn Động Bắc Giang", "xã Phúc Sơn Sơn Động Bắc Giang",
        "xã Thanh Luận Sơn Động Bắc Giang", "xã Tuấn Đạo Sơn Động Bắc Giang", "xã Vân Sơn Sơn Động Bắc Giang",
        "xã Vĩnh An Sơn Động Bắc Giang", "xã Yên Định Sơn Động Bắc Giang",

        # --- Huyện Tân Yên (2 thị trấn, 17 xã) ---
        "Huyện Tân Yên Bắc Giang", "Tân Yên Bắc Giang", "thị trấn Cao Thượng Tân Yên Bắc Giang",
        "thị trấn Nhã Nam Tân Yên Bắc Giang", "xã An Dương Tân Yên Bắc Giang", "xã Cao Xá Tân Yên Bắc Giang",
        "xã Đại Hóa Tân Yên Bắc Giang", "xã Hợp Đức Tân Yên Bắc Giang", "xã Lam Sơn Tân Yên Bắc Giang",
        "xã Lan Giới Tân Yên Bắc Giang", "xã Liên Chung Tân Yên Bắc Giang", "xã Liên Sơn Tân Yên Bắc Giang",
        "xã Ngọc Châu Tân Yên Bắc Giang", "xã Ngọc Lý Tân Yên Bắc Giang", "xã Ngọc Thiện Tân Yên Bắc Giang",
        "xã Ngọc Vân Tân Yên Bắc Giang", "xã Phúc Hòa Tân Yên Bắc Giang", "xã Phúc Sơn Tân Yên Bắc Giang",
        "xã Quang Tiến Tân Yên Bắc Giang", "xã Quế Nham Tân Yên Bắc Giang", "xã Song Vân Tân Yên Bắc Giang",
        "xã Tân Trung Tân Yên Bắc Giang", "xã Việt Lập Tân Yên Bắc Giang", "xã Việt Ngọc Tân Yên Bắc Giang",

        # --- Huyện Yên Thế (2 thị trấn, 15 xã) ---
        "Huyện Yên Thế Bắc Giang", "Yên Thế Bắc Giang", "Khu di tích Hoàng Hoa Thám Bắc Giang",
        "thị trấn Phồn Xương Yên Thế Bắc Giang", "thị trấn Bố Hạ Yên Thế Bắc Giang", "xã An Thượng Yên Thế Bắc Giang",
        "xã Canh Nậu Yên Thế Bắc Giang", "xã Đông Sơn Yên Thế Bắc Giang", "xã Đồng Hưu Yên Thế Bắc Giang",
        "xã Đồng Kỳ Yên Thế Bắc Giang", "xã Đồng Lạc Yên Thế Bắc Giang", "xã Đồng Tâm Yên Thế Bắc Giang",
        "xã Đồng Tiến Yên Thế Bắc Giang", "xã Đồng Vương Yên Thế Bắc Giang", "xã Hương Vĩ Yên Thế Bắc Giang",
        "xã Tam Hiệp Yên Thế Bắc Giang", "xã Tam Tiến Yên Thế Bắc Giang", "xã Tân Hiệp Yên Thế Bắc Giang",
        "xã Tân Sỏi Yên Thế Bắc Giang", "xã Tiến Thắng Yên Thế Bắc Giang", "xã Xuân Lương Yên Thế Bắc Giang",

    ]

    # 2. Các khu vực thuộc tỉnh Bắc Ninh -> Neo bằng "Bắc Ninh"
    bacninh_areas = [
        # --- Thành phố Bắc Ninh (17 phường) ---
        "Thành phố Bắc Ninh Bắc Ninh", "Bắc Ninh Bắc Ninh", "Đền Bà Chúa Kho Bắc Ninh",
        "Chùa Dâu Bắc Ninh Bắc Ninh", "Trung tâm Văn hóa Kinh Bắc Bắc Ninh", "phường Đáp Cầu Bắc Ninh Bắc Ninh",
        "phường Đại Phúc Bắc Ninh Bắc Ninh", "phường Hạp Lĩnh Bắc Ninh Bắc Ninh", "phường Hòa Long Bắc Ninh Bắc Ninh",
        "phường Khắc Niệm Bắc Ninh Bắc Ninh", "phường Khúc Xuyên Bắc Ninh Bắc Ninh", "phường Kinh Bắc Bắc Ninh Bắc Ninh",
        "phường Nam Sơn Bắc Ninh Bắc Ninh", "phường Ninh Xá Bắc Ninh Bắc Ninh", "phường Phong Khê Bắc Ninh Bắc Ninh",
        "phường Suối Hoa Bắc Ninh Bắc Ninh", "phường Thị Cầu Bắc Ninh Bắc Ninh", "phường Tiền Ninh Vệ Bắc Ninh Bắc Ninh",
        "phường Vân Dương Bắc Ninh Bắc Ninh", "phường Vạn An Bắc Ninh Bắc Ninh", "phường Võ Cường Bắc Ninh Bắc Ninh",
        "phường Vũ Ninh Bắc Ninh Bắc Ninh",

        # --- Thành phố Từ Sơn (12 phường) ---
        "Thành phố Từ Sơn Bắc Ninh", "Từ Sơn Bắc Ninh", "Đền Đô Từ Sơn Bắc Ninh",
        "Làng gỗ Đồng Kỵ Bắc Ninh", "phường Châu Khê Từ Sơn Bắc Ninh", "phường Đình Bảng Từ Sơn Bắc Ninh",
        "phường Đồng Kỵ Từ Sơn Bắc Ninh", "phường Đồng Nguyên Từ Sơn Bắc Ninh", "phường Đông Ngàn Từ Sơn Bắc Ninh",
        "phường Hương Mạc Từ Sơn Bắc Ninh", "phường Phù Chẩn Từ Sơn Bắc Ninh", "phường Phù Khê Từ Sơn Bắc Ninh",
        "phường Tam Sơn Từ Sơn Bắc Ninh", "phường Tân Hồng Từ Sơn Bắc Ninh", "phường Trang Hạ Từ Sơn Bắc Ninh",
        "phường Tương Giang Từ Sơn Bắc Ninh",

        # --- Thị xã Quế Võ (11 phường, 9 xã) ---
        "Thị xã Quế Võ Bắc Ninh", "Quế Võ Bắc Ninh", "Khu công nghiệp Quế Võ Bắc Ninh",
        "phường Bằng An Quế Võ Bắc Ninh", "phường Bồng Lai Quế Võ Bắc Ninh", "phường Cách Bi Quế Võ Bắc Ninh",
        "phường Đại Xuân Quế Võ Bắc Ninh", "phường Nhân Hòa Quế Võ Bắc Ninh", "phường Phố Mới Quế Võ Bắc Ninh",
        "phường Phù Lương Quế Võ Bắc Ninh", "phường Phương Liễu Quế Võ Bắc Ninh", "phường Phượng Mao Quế Võ Bắc Ninh",
        "phường Quế Tân Quế Võ Bắc Ninh", "phường Việt Hùng Quế Võ Bắc Ninh", "xã Châu Phong Quế Võ Bắc Ninh",
        "xã Chi Lăng Quế Võ Bắc Ninh", "xã Đào Viên Quế Võ Bắc Ninh", "xã Đức Long Quế Võ Bắc Ninh",
        "xã Hán Quảng Quế Võ Bắc Ninh", "xã Mộ Đạo Quế Võ Bắc Ninh", "xã Ngọc Xá Quế Võ Bắc Ninh",
        "xã Phù Lãng Quế Võ Bắc Ninh", "xã Yên Giả Quế Võ Bắc Ninh",

        # --- Thị xã Thuận Thành (10 phường, 8 xã) ---
        "Thị xã Thuận Thành Bắc Ninh", "Thuận Thành Bắc Ninh", "Chùa Bút Tháp Bắc Ninh",
        "Làng tranh Đông Hồ Bắc Ninh", "phường An Bình Thuận Thành Bắc Ninh", "phường Gia Đông Thuận Thành Bắc Ninh",
        "phường Hà Mãn Thuận Thành Bắc Ninh", "phường Hồ Thuận Thành Bắc Ninh", "phường Ninh Xá Thuận Thành Bắc Ninh",
        "phường Song Hồ Thuận Thành Bắc Ninh", "phường Thanh Khương Thuận Thành Bắc Ninh", "phường Trạm Lộ Thuận Thành Bắc Ninh",
        "phường Trí Quả Thuận Thành Bắc Ninh", "phường Xuân Lâm Thuận Thành Bắc Ninh", "xã Đại Đồng Thành Thuận Thành Bắc Ninh",
        "xã Đình Tổ Thuận Thành Bắc Ninh", "xã Hoài Thượng Thuận Thành Bắc Ninh", "xã Mão Điền Thuận Thành Bắc Ninh",
        "xã Nghĩa Đạo Thuận Thành Bắc Ninh", "xã Ngũ Thái Thuận Thành Bắc Ninh", "xã Nguyệt Đức Thuận Thành Bắc Ninh",
        "xã Song Liễu Thuận Thành Bắc Ninh",

        # --- Huyện Yên Phong (1 thị trấn, 13 xã) ---
        "Huyện Yên Phong Bắc Ninh", "Yên Phong Bắc Ninh", "Khu công nghiệp Yên Phong Bắc Ninh",
        "Samsung Bắc Ninh Bắc Ninh", "thị trấn Chờ Yên Phong Bắc Ninh", "xã Đông Phong Yên Phong Bắc Ninh",
        "xã Đông Thọ Yên Phong Bắc Ninh", "xã Đông Tiến Yên Phong Bắc Ninh", "xã Dũng Liệt Yên Phong Bắc Ninh",
        "xã Hòa Tiến Yên Phong Bắc Ninh", "xã Long Châu Yên Phong Bắc Ninh", "xã Tam Đa Yên Phong Bắc Ninh",
        "xã Tam Giang Yên Phong Bắc Ninh", "xã Thụy Hòa Yên Phong Bắc Ninh", "xã Trung Nghĩa Yên Phong Bắc Ninh",
        "xã Văn Môn Yên Phong Bắc Ninh", "xã Yên Phụ Yên Phong Bắc Ninh", "xã Yên Trung Yên Phong Bắc Ninh",

        # --- Huyện Tiên Du (1 thị trấn, 13 xã) ---
        "Huyện Tiên Du Bắc Ninh", "Tiên Du Bắc Ninh", "Chùa Phật Tích Bắc Ninh",
        "Đồi Lim Bắc Ninh", "thị trấn Lim Tiên Du Bắc Ninh", "xã Cảnh Hưng Tiên Du Bắc Ninh",
        "xã Đại Đồng Tiên Du Bắc Ninh", "xã Hiên Vân Tiên Du Bắc Ninh", "xã Hoàn Sơn Tiên Du Bắc Ninh",
        "xã Lạc Vệ Tiên Du Bắc Ninh", "xã Liên Bão Tiên Du Bắc Ninh", "xã Minh Đạo Tiên Du Bắc Ninh",
        "xã Nội Duệ Tiên Du Bắc Ninh", "xã Phật Tích Tiên Du Bắc Ninh", "xã Phú Lâm Tiên Du Bắc Ninh",
        "xã Tân Chi Tiên Du Bắc Ninh", "xã Tri Phương Tiên Du Bắc Ninh", "xã Việt Đoàn Tiên Du Bắc Ninh",

        # --- Huyện Gia Bình (2 thị trấn, 12 xã) ---
        "Huyện Gia Bình Bắc Ninh", "Gia Bình Bắc Ninh", "thị trấn Gia Bình Gia Bình Bắc Ninh",
        "thị trấn Nhân Thắng Gia Bình Bắc Ninh", "xã Bình Dương Gia Bình Bắc Ninh", "xã Cao Đức Gia Bình Bắc Ninh",
        "xã Đại Bái Gia Bình Bắc Ninh", "xã Đại Lai Gia Bình Bắc Ninh", "xã Đông Cứu Gia Bình Bắc Ninh",
        "xã Giang Sơn Gia Bình Bắc Ninh", "xã Lãng Ngâm Gia Bình Bắc Ninh", "xã Quỳnh Phú Gia Bình Bắc Ninh",
        "xã Song Giang Gia Bình Bắc Ninh", "xã Thái Bảo Gia Bình Bắc Ninh", "xã Vạn Ninh Gia Bình Bắc Ninh",
        "xã Xuân Lai Gia Bình Bắc Ninh",

        # --- Huyện Lương Tài (1 thị trấn, 11 xã) ---
        "Huyện Lương Tài Bắc Ninh", "Lương Tài Bắc Ninh", "thị trấn Thứa Lương Tài Bắc Ninh",
        "xã An Tập Lương Tài Bắc Ninh", "xã An Thịnh Lương Tài Bắc Ninh", "xã Bình Định Lương Tài Bắc Ninh",
        "xã Lâm Thao Lương Tài Bắc Ninh", "xã Minh Tân Lương Tài Bắc Ninh", "xã Mỹ Hương Lương Tài Bắc Ninh",
        "xã Phú Hòa Lương Tài Bắc Ninh", "xã Phú Lương Lương Tài Bắc Ninh", "xã Quảng Phú Lương Tài Bắc Ninh",
        "xã Tân Lãng Lương Tài Bắc Ninh", "xã Trung Chính Lương Tài Bắc Ninh", "xã Trung Kênh Lương Tài Bắc Ninh",

    ]

    queries = []

    # Mở rộng các từ khóa quét F&B chuẩn hóa bao phủ toàn diện theo từng khu vực:
    fnb_target_areas = bacgiang_areas + bacninh_areas

    for area in fnb_target_areas:
        if area not in exclude_areas:
            queries.extend([
                # 1. Ẩm thực truyền thống, quán nhậu & gia đình
                f"nhà hàng {area}",
                f"quán ăn {area}",
                f"quán cơm {area}",
                f"quán nhậu {area}",
                f"quán bia {area}",
                f"quán bia hơi {area}",
                f"quán ốc {area}",
                f"quán lẩu nướng {area}",
                f"quán bún phở {area}",
                f"quán bún chả cá {area}",
                f"quán nem nướng {area}",
                f"quán bánh xèo {area}",
                f"quán bánh căn {area}",
                # 2. Đặc sản biển & Ăn uống giải trí
                f"nhà hàng hải sản {area}",
                f"quán hải sản {area}",
                f"hải sản bờ kè {area}",
                f"quán trà sữa {area}",
                f"quán cafe {area}",
                f"quán ăn vặt {area}",
                f"nhà hàng chay {area}",
                f"trung tâm tiệc cưới {area}",
                f"nhà hàng tiệc cưới {area}",
                f"restaurant {area}",
                f"buffet {area}",
                # 3. Thức ăn nhanh (Fast Food & QSR)
                f"pizza {area}",
                f"burger {area}",
                f"gà rán {area}",
                f"fast food {area}",
                f"tiệm bánh mì {area}",
                # 4. Món Âu (Western Cuisine & Bistro cho khách du lịch quốc tế)
                f"steak {area}",
                f"bít tết {area}",
                f"nhà hàng ý {area}",
                f"món âu {area}",
                f"western restaurant {area}",
                f"bistro {area}",
            ])

    return queries


if __name__ == "__main__":
    # Cho phép chạy theo 2 cách:
    #   1) Không tham số (mặc định, giữ nguyên hành vi cũ):
    #        python map_scraper_restaurant.py
    #      -> chạy đủ các query, lưu vào data_restaurants.json
    #
    #   2) Có tham số (dùng cho chế độ chạy song song worker qua split_map_queries.py hoặc command line):
    #        python map_scraper_restaurant.py <output_file.json> <queries_file.json> [file_chong_trung1,file_chong_trung2,...]
    #      ví dụ:
    #        python map_scraper_restaurant.py crawl_data1.json queries_worker1.json data_restaurants.json
    if len(sys.argv) > 1:
        output_filename = sys.argv[1]
        queries_file = sys.argv[2] if len(sys.argv) > 2 else None
        extra_dedupe_files = sys.argv[3].split(",") if len(sys.argv) > 3 else []
        max_results_arg = int(sys.argv[4]) if len(sys.argv) > 4 and sys.argv[4].isdigit() else 5000
        if len(sys.argv) > 5:
            CHROME_PROFILE_PATH = sys.argv[5]

        if queries_file and os.path.exists(queries_file):
            with open(queries_file, "r", encoding="utf-8") as f:
                search_queries = json.load(f)
            print(f"[*] Đã nạp {len(search_queries)} query từ '{queries_file}'.")
        else:
            print(f"[!] Không tìm thấy file query '{queries_file}', dùng toàn bộ query mặc định.")
            search_queries = build_full_query_list()
    else:
        output_filename = "data_restaurants.json"
        extra_dedupe_files = []
        max_results_arg = 5000
        search_queries = build_full_query_list()

    scrape_google_maps_multi(
        search_queries,
        max_results=max_results_arg,
        output_file=output_filename,
        extra_dedupe_files=extra_dedupe_files
    )
