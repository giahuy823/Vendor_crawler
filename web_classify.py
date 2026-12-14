"""
web_classify.py - NGUỒN DUY NHẤT để phân loại 1 URL "website" thuộc loại gì:
  - Facebook fanpage
  - Instagram
  - Link tin nhắn (WhatsApp/Zalo)
  - Link rút gọn (bit.ly/tinyurl...) hoặc platform đặt lịch (TikTok/Fresha)
  - Website thật (không khớp loại nào ở trên)

TRƯỚC ĐÂY: clean_data.py và email_harvester_v3.py mỗi file tự định nghĩa 1 bộ domain
riêng (is_facebook/is_instagram/is_messaging_link/is_shortener trong clean_data.py,
NON_WEBSITE_DOMAINS/is_non_website_url trong email_harvester_v3.py) -> 2 danh sách bị
LỆCH NHAU (vd harvester có t.co/goo.gl/tiktok.com/fresha.com nhưng clean_data.py không có,
clean_data.py có "bitly.com" nhưng harvester không có). Sửa 1 chỗ mà quên chỗ kia sẽ khiến
2 script phân loại KHÁC NHAU trên cùng 1 URL.

BÂY GIỜ: cả 2 file import trực tiếp từ đây, chỉ cần sửa 1 nơi duy nhất.
"""

from urllib.parse import urlparse

# Link tin nhắn (không phải website, không có email trong "About")
MESSAGING_DOMAINS = {
    "wa.me", "wa.link", "api.whatsapp.com",                 # WhatsApp
    "zalo.me", "chat.zalo.me", "zaloapp.com",               # Zalo
    "open.kakao.com",                                       # KakaoTalk (Spas Hàn Quốc hay dùng)
    "t.me", "telegram.me",                                  # Telegram
    "line.me",                                              # Line
    "m.me",                                                 # Messenger short link
}

# Link rút gọn / platform đặt lịch / TMĐT / Sàn trung gian - không phải website doanh nghiệp riêng chứa email
SHORTENER_OR_BOOKING_DOMAINS = {
    "bit.ly", "tinyurl.com", "bitly.com", "t.co", "goo.gl", # Rút gọn link
    "tiktok.com",                                           # TikTok
    "fresha.com",                                           # Booking platform
    "foody.vn", "riviu.vn",                                 # Review/Booking ẩm thực, dịch vụ
    "shopee.vn", "lazada.vn", "tiki.vn",                    # Thương mại điện tử
    "linktr.ee", "bio.link", "lin.ee", "solo.to", "beacons.ai",  # Link-in-bio (rất hay gặp ở bio Instagram, không phải website riêng)

    # Nền tảng đặt phòng, du lịch, danh bạ & đại lý du lịch (OTA) trung gian
    "booking.com", "agoda.com", "tripadvisor.com", "tripadvisor.com.vn", 
    "hotels.com", "expedia.com", "traveloka.com", "klook.com", 
    "planetofhotels.com", "hotelmix.vn", "zenhotels.com", 
    "bluepillow.com", "vio.com", "freecancellations.com", 
    "airbnb.com", "expediagroup.com", "trivago.com", "trivago.vn", 
    "hotelscombined.com", "hotelscombined.vn", "vntrip.vn", "mytour.vn", 
    "vietnambooking.com", "chudu24.com",
    
    # Trang vàng, danh bạ & review dịch vụ địa phương
    "nicelocal.vn", "nicelocal.com", "toplist.vn", "infobeauty.net", 
    "vymaps.com", "lozi.vn", "sheis.vn", "diadiemanuong.com", 
    "mapcarta.com", "placesmap.net", "wanderlog.com", "salonhero.vn", 
    "isalon.vn"
}

# Gộp tất cả domain KHÔNG phải website thật (dùng cho email_harvester_v3.py để biết
# domain nào cần bỏ qua bước quét website thông thường)
NON_WEBSITE_DOMAINS = MESSAGING_DOMAINS | SHORTENER_OR_BOOKING_DOMAINS


def domain_from_url(url: str) -> str:
    """Trích xuất domain gốc (không có www.) từ 1 URL, chữ thường."""
    if not url:
        return ""
    try:
        host = urlparse(url).hostname or ""
        return host[4:] if host.startswith("www.") else host.lower()
    except Exception:
        return ""


def is_facebook(url: str) -> bool:
    d = domain_from_url(url)
    return any(x in d for x in ("facebook.com", "fb.com", "fb.me"))


def is_instagram(url: str) -> bool:
    return "instagram.com" in domain_from_url(url)


def is_messaging_link(url: str) -> bool:
    return domain_from_url(url) in MESSAGING_DOMAINS


def is_shortener(url: str) -> bool:
    d = domain_from_url(url)
    return any(d == dom or d.endswith("." + dom) for dom in SHORTENER_OR_BOOKING_DOMAINS)


def is_non_website_url(url: str) -> bool:
    """True nếu URL không phải là 1 website kinh doanh thật (MXH/tin nhắn/rút gọn/booking)."""
    if not url:
        return False
    d = domain_from_url(url)
    return any(d == dom or d.endswith("." + dom) for dom in NON_WEBSITE_DOMAINS)
