import re
import unicodedata
from typing import Set, Tuple, List, Dict

# ==================== CHUẨN HÓA CHUỖI ĐA TẦNG ====================

def remove_vietnamese_accents(text: str) -> str:
    """Xóa bỏ toàn bộ dấu tiếng Việt và đ/Đ -> d/D."""
    if not text:
        return ""
    text = re.sub(r'[đĐ]', 'd', text)
    nfkd_form = unicodedata.normalize('NFD', text)
    return "".join([c for c in nfkd_form if not unicodedata.combining(c)])

def normalize_text(text: str) -> Tuple[str, str]:
    """
    Trả về 2 dạng chuẩn hóa:
      1. unaccented: Tiếng Việt không dấu, chữ thường, giữ khoảng trắng (vd: "hà nội", "laos")
      2. stripped: Bỏ toàn bộ khoảng trắng & ký tự đặc biệt (vd: "hanoi", "campuchia")
    """
    if not text:
        return "", ""
    lowered = text.lower()
    unaccented = remove_vietnamese_accents(lowered)
    # Giữ chữ cái và chữ số cho unaccented_clean
    unaccented_clean = re.sub(r'\s+', ' ', re.sub(r'[^a-z0-9\s]', ' ', unaccented)).strip()
    stripped = re.sub(r'[^a-z0-9]', '', unaccented)
    return unaccented_clean, stripped


# ==================== TỪ ĐIỂN CƠ SỞ DỮ LIỆU ĐỊA LÝ MASTER ====================

FOREIGN_COUNTRIES_KEYWORDS = [
    # Lào
    "laos", "lao", "laopdr", "lao pdr", "vientiane", "viengchan", "viêng chăn", "luangprabang", "luong pha bang", 
    "luông pha băng", "pakse", "pac xe", "pắc xế", "savannakhet", "champasak", "champasack", "attapeu", "sekong", 
    "salavan", "khammouane", "bolikhamsai", "xaysomboun", "xiengkhouang", "luangnamtha", "bokeo", "oudomxay", "phongsaly",
    # Campuchia
    "cambodia", "campuchia", "cam pu chia", "kampuchea", "khmer", "phnompenh", "phnom penh", "phnôm phênh", 
    "siemreap", "siem reap", "xiêm riệp", "sihanoukville", "battambang", "kampot", "takeo", "kandal", "svayrieng", 
    "preyveng", "stungtreng", "ratanakiri", "mondulkiri", "kratie", "kohkong",
    # Thái Lan
    "thailand", "thailan", "thai land", "thái lan", "bangkok", "băng cốc", "chiangmai", "chiang mai", "phuket", 
    "pattaya", "krabi", "chonburi", "rayong", "trat", "chantaburi", "surat thani", "samui", "hatyai", "songkhla",
    # Trung Quốc & Khác
    "china", "trungquoc", "trung quoc", "trung quốc", "beijing", "shanghai", "guangzhou", "shenzhen", "yunnan", 
    "guangxi", "nanning", "kunming", "myanmar", "singapore", "malaysia", "indonesia", "philippines"
]


# Danh sách 63 tỉnh thành Việt Nam (gom nhóm kèm tên tỉnh cũ, tên sáp nhập, huyện/thành phố trực thuộc)
VIETNAM_PROVINCES_DATABASE: Dict[str, List[str]] = {
    "LAM_DONG": [
        "lâm đồng", "lam dong", "đà lạt", "da lat", "bảo lộc", "bao loc", "đức trọng", "duc trong", "di linh",
        "lạc dương", "đơn dương", "lâm hà", "đạ huoai", "đạ tẻh", "cát tiên",
        # Tỉnh sáp nhập / khu vực liên quan
        "đắk nông", "dak nong", "gia nghĩa", "đắk mil", "cư jút", "đắk song", "đắk glong", "krông nô", "tuy đức", "đắk r'lấp", "tà đùng",
        "bình thuận", "binh thuan", "phan thiết", "mũi né", "la gi", "tuy phong", "bắc bình", "hàm thuận bắc", "hàm thuận nam", "tánh linh", "đức linh", "hàm tân", "phú quý", "kê gà"
    ],
    "HA_NOI": [
        "hà nội", "ha noi", "hanoi", "hà tây", "ha tay", "sơn tây", "son tay", "ba đình", "hoàn kiếm", "cầu giấy",
        "đống đa", "hai bà trưng", "hoàng mai", "thanh xuân", "long biên", "nam từ liêm", "bắc từ liêm", "tây hồ",
        "hà đông", "thanh trì", "gia lâm", "đông anh", "sóc sơn", "thạch thất", "quốc oai", "chương mỹ", "đan phượng",
        "hoài đức", "mê linh", "mỹ đức", "phú xuyên", "phúc thọ", "thường tín", "ứng hòa"
    ],
    "HO_CHI_MINH": [
        "hồ chí minh", "ho chi minh", "tphcm", "tp.hcm", "tp hcm", "sài gòn", "sai gon", "saigon", "thủ đức", "thu duc",
        "quận 1", "quận 3", "quận 4", "quận 5", "quận 6", "quận 7", "quận 8", "quận 10", "quận 11", "quận 12",
        "bình thạnh", "gò vấp", "tân bình", "tân phú", "phú nhuận", "bình tân", "củ chi", "hóc môn", "bình chánh", "nhà bè", "cần giờ", "chợ lớn"
    ],
    "DA_NANG": [
        "đà nẵng", "da nang", "danang", "hải châu", "thanh khê", "sơn trà", "ngũ hành sơn", "liên chiểu", "cẩm lệ", "hòa vang", "hoàng sa"
    ],
    "HAI_PHONG": [
        "hải phòng", "hai phong", "hồng bàng", "ngô quyền", "lê chân", "hải an", "kiến an", "đồ sơn", "dương kinh", "thủy nguyên", "an dương", "an lão", "kiến thụy", "tiên lãng", "vĩnh bảo", "cát hải", "bạch long vĩ"
    ],
    "CAN_THO": [
        "cần thơ", "can tho", "ninh kiều", "bình thủy", "cái răng", "ô môn", "thốt nốt", "phong điền", "cờ đỏ", "vĩnh thạnh", "thới lai"
    ],
    "AN_GIANG": ["an giang", "long xuyên", "châu đốc", "tân châu", "an phú", "tịnh biên", "tri tôn", "châu phú", "châu thành", "thoại sơn", "chợ mới", "phú tân"],
    "BA_RIA_VUNG_TAU": ["bà rịa", "vũng tàu", "bà rịa vũng tàu", "phú mỹ", "côn đảo", "long điền", "đất đỏ", "xuyên mộc", "châu đức"],
    "BAC_GIANG": ["bắc giang", "việt yên", "lục nam", "lục ngạn", "hiệp hòa", "lạng giang", "yên dũng", "tân yên", "yên thế", "sơn động"],
    "BAC_KAN": ["bắc kạn", "bac kan", "chợ đồn", "chợ mới", "na rì", "ngân sơn", "pác nặm", "bạch thông"],
    "BAC_LIEU": ["bắc liêu", "bac lieu", "giá rai", "hồng dân", "phước long", "vĩnh lợi", "đông hải", "hòa bình"],
    "BAC_NINH": ["bắc ninh", "bac ninh", "từ sơn", "yên phong", "quế võ", "tiên du", "thuận thành", "gia bình", "lương tài"],
    "BEN_TRE": ["bến tre", "ben tre", "châu thành", "chợ lách", "mỏ cày bắc", "mỏ cày nam", "giồng trôm", "bình đại", "ba tri", "thạnh phú"],
    "BINH_DINH": ["bình định", "quy nhơn", "an nhơn", "hoài nhơn", "an lão", "hoài ân", "phù mỹ", "vĩnh thạnh", "tây sơn", "phù cát", "vân canh", "tuy phước"],
    "BINH_DUONG": ["bình dương", "thủ dầu một", "dĩ an", "thuận an", "bến cát", "tân uyên", "bàu bàng", "dầu tiếng", "phú giáo"],
    "BINH_PHUOC": ["bình phước", "đồng xoài", "phước long", "bình long", "chơn thành", "đồng phú", "bù đăng", "bù đốp", "bù gia mập", "lộc ninh", "hớn quản"],
    "CA_MAU": ["cà mau", "ca mau", "đầm dơi", "ngọc hiển", "cái nước", "trần văn thời", "thới bình", "nam căn", "phú tân", "u minh"],
    "CAO_BANG": ["cao bằng", "cao bang", "bảo lạc", "bảo lâm", "hạ lang", "hà quảng", "hòa an", "nguyên bình", "trùng khánh"],
    "DAK_LAK": ["đắk lắk", "dak lak", "buôn ma thuột", "buôn hồ", "ea h'leo", "ea kar", "krông năng", "krông pak", "krông bông", "krông ana", "lắk", "cư m'gar", "ea súp", "buôn đôn", "cư kwin"],
    "DIEN_BIEN": ["điện biên", "dien bien", "điện biên phủ", "mường lay", "mường nhé", "mường chà", "tủa chùa", "tuần giáo", "điện biên đông", "mường ảng", "nậm pồ"],
    "DONG_NAI": ["đồng nai", "dong nai", "biên hòa", "long khánh", "long thành", "nhơn trạch", "trảng bom", "thống nhất", "vĩnh cửu", "định quán", "tân phú", "xuân lộc", "cẩm mỹ"],
    "DONG_THAP": ["đồng tháp", "dong thap", "cao lãnh", "sa đéc", "hồng ngự", "tân hồng", "tam nông", "tháp mười", "thanh bình", "lấp vò", "lai vung"],
    "GIA_LAI": ["gia lai", "pleiku", "an khê", "ayun pa", "đăk đoa", "chư păh", "chư prông", "chư sê", "đức cơ", "mang yang", "kông chro", "kbang", "krông pa", "phú thiện", "ia grai", "chư pưh"],
    "HA_GIANG": ["hà giang", "ha giang", "đồng văn", "mèo vạc", "yên minh", "quản bạ", "vị xuyên", "bắc quang", "hoàng su phì", "xín mần", "bắc mê", "quang bình"],
    "HA_NAM": ["hà nam", "ha nam", "phủ lý", "duy tiên", "kim bảng", "thanh liêm", "bình lục", "lý nhân"],
    "HA_TINH": ["hà tĩnh", "ha tinh", "hồng lĩnh", "kỳ anh", "đức thọ", "nghi xuân", "can lộc", "hương sơn", "hương khê", "thạch hà", "cẩm xuyên", "vũ quang", "lộc hà"],
    "HAI_DUONG": ["hải dương", "hai duong", "chí linh", "kinh môn", "bình giang", "cẩm giàng", "gia lộc", "kim thành", "nam sách", "ninh giang", "thanh hà", "thanh miện", "tứ kỳ"],
    "HAU_GIANG": ["hậu giang", "hau giang", "vị thanh", "ngã bảy", "châu thành", "châu thành a", "phụng hiệp", "vị thủy", "long mỹ"],
    "HOA_BINH": ["hòa bình", "hoa binh", "lương sơn", "cao phong", "đà bắc", "kim bôi", "lạc sơn", "lạc thủy", "mai châu", "tân lạc", "yên thủy"],
    "HUNG_YEN": ["hưng yên", "hung yen", "mỹ hào", "văn lâm", "văn giang", "yên mỹ", "khoái châu", "kim động", "tiên lữ", "ân thi", "phù cừ"],
    "KHANH_HOA": ["khánh hòa", "khanh hoa", "nha trang", "cam ranh", "ninh hòa", "vạn ninh", "diên khánh", "cam lâm", "khánh sơn", "khánh vĩnh", "trường sa"],
    "KIEN_GIANG": ["kiên giang", "rạch giá", "hà tiên", "phú quốc", "kiên lương", "hòn đất", "tân hiệp", "châu thành", "giồng riềng", "gò quao", "an biên", "an minh", "vĩnh thuận", "u minh thượng", "kiên hải"],
    "KON_TUM": ["kon tum", "đăk hà", "đăk tô", "ngọc hồi", "đăk glei", "sa thầy", "kon plông", "kon rẫy", "tu mơ rông", "ia h'drai"],
    "LAI_CHAU": ["lai châu", "mường tèo", "nậm nhùn", "phong thổ", "sìn hồ", "tam đường", "tân uyên", "than uyên"],
    "LANG_SON": ["lạng sơn", "lang son", "tràng định", "bình gia", "văn lãng", "bắc sơn", "văn quan", "cao lộc", "lộc bình", "chi lăng", "đình lập", "hữu lũng"],
    "LAO_CAI": ["lào cai", "lao cai", "sa pa", "sapa", "bát xát", "bắc hà", "bảo thắng", "bảo yên", "mường khương", "si ma cai", "văn bàn"],
    "LONG_AN": ["long an", "tân an", "kiến tường", "tân hưng", "vĩnh hưng", "mộc hóa", "tân thạnh", "thạnh hóa", "đức huệ", "đức hòa", "bến lức", "thủ thừa", "tân trụ", "cần đước", "cần giuộc"],
    "NAM_DINH": ["nam định", "nam dinh", "giao thủy", "hải hậu", "mỹ lộc", "nam trực", "nghĩa hưng", "trực ninh", "vụ bản", "xuân trường", "ý yên"],
    "NGHE_AN": ["nghệ an", "nghe an", "vinh", "cửa lò", "thái hòa", "quỳnh lưu", "diễn châu", "nghĩa đàn", "yên thành", "đô lương", "thanh chương", "nghi lộc", "nam đán", "hưng nguyên", "quế phong", "quỳ châu", "quỳ hợp", "kỳ sơn", "tương dương", "con cuông", "tân kỳ"],
    "NINH_BINH": ["ninh bình", "ninh binh", "tam điệp", "gia viễn", "hoa lư", "kim sơn", "nho quan", "yên khánh", "yên mô"],
    "NINH_THUAN": ["ninh thuận", "phan rang", "tháp chàm", "bác ái", "ninh sơn", "ninh hải", "ninh phước", "thuận bắc", "thuận nam"],
    "PHU_THO": ["phú thọ", "phu tho", "việt trì", "cẩm khê", "đoan hùng", "hạ hòa", "lâm thao", "phù ninh", "tam nông", "tân sơn", "thanh ba", "thanh sơn", "thanh thủy", "yên lập"],
    "PHU_YEN": ["phú yên", "phu yen", "tuy hòa", "sông cầu", "đông hòa", "đồng xuân", "phú hòa", "sơn hòa", "sông hinh", "tây hòa", "tuy an"],
    "QUANG_BINH": ["quảng bình", "quang binh", "đồng hới", "ba đồn", "minh hóa", "tuyên hóa", "quảng trạch", "bố trạch", "quảng ninh", "lệ thủy"],
    "QUANG_NAM": ["quảng nam", "tam kỳ", "hội an", "điện bàn", "đại lộc", "duy xuyên", "quế sơn", "nam giang", "tây giang", "đông giang", "núi thành", "phú ninh", "nông sơn", "tiên phước", "hiệp đức", "bắc trà my", "nam trà my", "phước sơn"],
    "QUANG_NGAI": ["quảng ngãi", "quang ngai", "đức phổ", "ba tơ", "bình sơn", "minh long", "mộ đức", "nghĩa hành", "sơn hà", "sơn tây", "sơn tịnh", "trà bồng", "tư nghĩa", "lý sơn"],
    "QUANG_NINH": ["quảng ninh", "quang ninh", "hạ long", "móng cái", "cẩm phả", "uông bí", "đông triều", "quảng yên", "vân đồn", "tiên yên", "ba chẽ", "bình liêu", "đầm hà", "hải hà", "cô tô"],
    "QUANG_TRI": ["quảng trị", "quang tri", "đông hà", "cam lộ", "cồn cỏ", "đakrông", "gio linh", "hải lăng", "hướng hóa", "triệu phong", "vĩnh linh"],
    "SOC_TRANG": ["sóc trăng", "soc trang", "ngã năm", "vĩnh châu", "châu thành", "cù lao dung", "long phú", "kế sách", "mỹ tú", "mỹ xuyên", "thạnh trị", "trần đề"],
    "SON_LA": ["sơn la", "son la", "quỳnh nhai", "thuận châu", "mường la", "bắc yên", "phù yên", "mộc châu", "yên châu", "mai sơn", "sông mã", "sốp cộp", "vân hồ"],
    "TAY_NINH": ["tây ninh", "tay ninh", "trảng bàng", "hòa thành", "bến cầu", "châu thành", "dương minh châu", "gò dầu", "tân biên", "tân châu"],
    "THAI_BINH": ["thái bình", "thai binh", "đông hưng", "hưng hà", "kiến xương", "quỳnh phụ", "thái thụy", "tiền hải", "vũ thư"],
    "THAI_NGUYEN": ["thái nguyên", "thai nguyen", "sông công", "phổ yên", "đại từ", "định hóa", "đồng hỷ", "phú bình", "phú lương", "võ nhai"],
    "THANH_HOA": ["thanh hóa", "thanh hoa", "bỉm sơn", "sầm sơn", "nghi sơn", "đông sơn", "quảng xương", "hoằng hóa", "hậu lộc", "nông cống", "triệu sơn", "thọ xuân", "yên định", "vĩnh lộc", "thiệu hóa", "hà trung", "nga sơn", "thạch thành", "cẩm thủy", "ngọc lặc", "thường xuân", "như xuân", "như thanh", "lang chánh", "bá thước", "quan hóa", "quan sơn", "mường lát"],
    "THUA_THIEN_HUE": ["thừa thiên huế", "huế", "hue", "hương thủy", "hương trà", "a lưới", "nam đông", "phong điền", "phú lộc", "phú vang", "quảng điền"],
    "TIEN_GIANG": ["tiền giang", "tien giang", "mỹ tho", "gò công", "cai lậy", "cái bè", "châu thành", "chợ gạo", "gò công đông", "gò công tây", "tân phước", "tân phú đông"],
    "TRA_VINH": ["trà vinh", "tra vinh", "duyên hải", "càng long", "cầu kè", "cầu ngang", "châu thành", "tiểu cần", "trà cú"],
    "TUYEN_QUANG": ["tuyên quang", "tuyen quang", "chiêm hóa", "hàm yên", "lâm bình", "nà hang", "sơn dương", "yên sơn"],
    "VINH_LONG": ["vĩnh long", "vinh long", "bình minh", "bình tân", "long hồ", "mang thít", "tam bình", "trà ôn", "vũng liêm"],
    "VINH_PHUC": ["vĩnh phúc", "vinh phuc", "vĩnh yên", "phúc yên", "bình xuyên", "lập thạch", "sông lô", "tam đảo", "tam dương", "vĩnh tường", "yên lạc"],
    "YEN_BAI": ["yên bái", "yen bai", "nghĩa lộ", "lục yên", "mù cang chải", "trạm tấu", "trấn yên", "văn chấn", "văn yên", "yên bình"]
}


# ==================== BỘ LỌC ĐỊA LÝ ĐỘNG ====================

def get_target_group_key(target_province: str) -> str:
    """Xác định key nhóm tỉnh target dựa trên tên truyền vào."""
    target_unaccented, target_stripped = normalize_text(target_province)
    for group_key, keywords in VIETNAM_PROVINCES_DATABASE.items():
        for kw in keywords:
            kw_unaccented, kw_stripped = normalize_text(kw)
            if kw_unaccented in target_unaccented or kw_stripped in target_stripped or target_stripped in kw_stripped:
                return group_key
    # Mặc định fallback về LAM_DONG nếu không khớp
    return "LAM_DONG"


def auto_detect_target_province(queries: List[str] = None, records: List[dict] = None) -> str:
    """
    Tự động suy đoán Tỉnh Target từ danh sách queries hoặc dữ liệu cào về.
    """
    scores: Dict[str, int] = {group_key: 0 for group_key in VIETNAM_PROVINCES_DATABASE.keys()}

    texts_to_check = []
    if queries:
        texts_to_check.extend(queries)
    if records:
        for r in records[:200]:
            texts_to_check.append(r.get("address", "") + " " + r.get("title", ""))

    for text in texts_to_check:
        u, s = normalize_text(text)
        for group_key, keywords in VIETNAM_PROVINCES_DATABASE.items():
            for kw in keywords:
                kw_u, kw_s = normalize_text(kw)
                if len(kw_u) >= 4 and (kw_u in u or kw_s in s):
                    scores[group_key] += 1

    best_group = max(scores, key=scores.get)
    if scores[best_group] > 0:
        representative_names = {
            "LAM_DONG": "Lâm Đồng",
            "HA_NOI": "Hà Nội",
            "HO_CHI_MINH": "Hồ Chí Minh",
            "DA_NANG": "Đà Nẵng",
            "HAI_PHONG": "Hải Phòng",
            "CAN_THO": "Cần Thơ",
        }
        return representative_names.get(best_group, VIETNAM_PROVINCES_DATABASE[best_group][0].title())

    return "Lâm Đồng"


def build_dynamic_filter(target_province: str = "Lâm Đồng") -> Tuple[Set[str], Set[str]]:
    """
    Tự động xây dựng:
      - target_whitelist: Tập các chuỗi/từ khóa hợp lệ của tỉnh target (cả stripped & unaccented)
      - active_blacklist: Tập các chuỗi/từ khóa thuộc các nước ngoại phạm + 62 tỉnh còn lại
    """
    target_group_key = get_target_group_key(target_province)
    
    target_whitelist: Set[str] = set()
    active_blacklist: Set[str] = set()

    # 1. Thêm Nước Ngoài vào Active Blacklist (cả unaccented và stripped)
    for f_kw in FOREIGN_COUNTRIES_KEYWORDS:
        u, s = normalize_text(f_kw)
        if u: active_blacklist.add(u)
        if s: active_blacklist.add(s)

    # 2. Phân loại 63 tỉnh thành Việt Nam
    for group_key, keywords in VIETNAM_PROVINCES_DATABASE.items():
        if group_key == target_group_key:
            # Nhóm Target -> Cho vào Whitelist
            for kw in keywords:
                u, s = normalize_text(kw)
                if u: target_whitelist.add(u)
                if s: target_whitelist.add(s)
        else:
            # Các tỉnh thành khác -> Cho vào Active Blacklist
            for kw in keywords:
                u, s = normalize_text(kw)
                if len(u) >= 4:  # Tránh từ khóa ngắn bị bắt nhầm
                    active_blacklist.add(u)
                if len(s) >= 4:
                    active_blacklist.add(s)

    return target_whitelist, active_blacklist


def is_valid_location(record: dict, target_whitelist: Set[str], active_blacklist: Set[str]) -> Tuple[bool, str]:
    """
    Kiểm tra xem 1 bản ghi record (gồm address và title) có hợp lệ không.
    Trả về (is_valid: bool, reason: str).
    """
    address = record.get("address", "")
    title = record.get("title", "")

    # Chuẩn hóa address và title
    addr_unaccented, addr_stripped = normalize_text(address)
    title_unaccented, title_stripped = normalize_text(title)

    combined_unaccented = f"{addr_unaccented} {title_unaccented}".strip()
    combined_stripped = f"{addr_stripped}{title_stripped}".strip()

    # Nếu không có địa chỉ lẫn tên -> giữ lại nếu có url chuẩn để tránh xóa nhầm bản ghi
    if not combined_unaccented:
        return True, "No address/title to check"

    # ── TẦNG 1: Kiểm tra Nước Ngoài ──
    for f_kw in FOREIGN_COUNTRIES_KEYWORDS:
        f_u, f_s = normalize_text(f_kw)
        if f_u and f" {f_u} " in f" {combined_unaccented} ":
            return False, f"Foreign country detected: '{f_kw}'"
        if f_s and len(f_s) >= 4 and f_s in combined_stripped:
            return False, f"Foreign country detected (stripped): '{f_kw}'"

    # ── TẦNG 2: Kiểm tra Whitelist Target Province ──
    matches_target = False
    for t_kw in target_whitelist:
        if t_kw in combined_unaccented or t_kw in combined_stripped:
            matches_target = True
            break

    if matches_target:
        return True, "Matches target location whitelist"

    # ── TẦNG 3: Nếu không match target, kiểm tra xem có dính Tỉnh Khác không ──
    for b_kw in active_blacklist:
        if len(b_kw) < 4:
            continue
        # regex boundary hoặc sub-string match cho tỉnh khác
        if f" {b_kw} " in f" {combined_unaccented} " or (len(b_kw) >= 5 and b_kw in combined_stripped):
            return False, f"Belongs to another province: '{b_kw}'"

    # Mặc định giữ lại nếu địa chỉ nằm trong nước và không bị bắt nhầm bởi tỉnh khác
    return True, "Valid default"
