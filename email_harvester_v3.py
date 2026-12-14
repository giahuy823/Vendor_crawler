import json
import time
import os
import re
import random
import unicodedata
import logging
import sys
import atexit
import urllib.request
from urllib.parse import urljoin, urlparse, quote
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

from web_classify import is_non_website_url, is_facebook, is_instagram

try:
    from map_scraper_hanoi_spa import USE_MY_CHROME_PROFILE, CHROME_PROFILE_PATH
except ImportError:
    USE_MY_CHROME_PROFILE = False
    CHROME_PROFILE_PATH = r"C:\Users\LENOVO\AppData\Local\Google\Chrome\User Data"

# ==================== CẤU HÌNH ====================
TARGET_JSON_FILE = sys.argv[1] if len(sys.argv) > 1 else "data.json"
LOG_FILE = sys.argv[2] if len(sys.argv) > 2 else "harvester.log"

if len(sys.argv) > 3:
    CHROME_PROFILE_PATH = sys.argv[3]
CHECKPOINT_EVERY = 5
MAX_RETRIES = 2
MIN_DELAY, MAX_DELAY = 1.0, 1.8
COOLDOWN_AFTER_BLOCK = (30, 60)

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
]
VIEWPORTS = [
    {"width": 1366, "height": 768}, {"width": 1440, "height": 900},
    {"width": 1536, "height": 864}, {"width": 1920, "height": 1080},
]

DISCARD_WORDS = {
    "example", "domain", "email.com", "yourdomain", "sentry.io",
    "wixpress", "test", "demo", "placeholder", "schema.org", "w3.org",
    "godaddy", "cloudflare", "googleusercontent", "gstatic", "react",
    "wordpress", "sentry", "yourcompany", "username", "abcxyz",
    "@2x", "font-awesome", "fontawesome", "polyfill", "bing.com",
    "microsoft.com", "duckduckgo.com",
    
    # Từ khóa lọc email rác & các tên miền trung gian đặt phòng, OTA
    "booking.com", "agoda.com", "tripadvisor", "fresha.com", "bluepillow", 
    "vio.com", "freecancellations", "traveloka", "klook", 
    "hotels.com", "expedia", "planetofhotels", "vntrip", "mytour", 
    "nicelocal", "toplist", "riviu.vn", "foody.vn",
    
    # Từ khóa tác giả viết thư viện/code mẫu & lập trình viên
    "hervieu.me", "rzajac", "jusasi", "angelin.sirbu", "s.giordani",
    "jquery", "bootstrap", "swiper", "slick-carousel", "fancyapps", 
    "modernizr", "wix.com", "squarespace", "shopify", "wp.com", "github.com",
    "author", "developer", "template", "theme", "plugin", "support@free",
}
FAKE_EMAIL_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico", ".css", ".js")

GENERIC_BIZ_WORDS = {
    # Spa & Beauty
    "spa", "salon", "beauty", "clinic", "center", "trung", "tam", "tham",
    "my", "vien", "tiem",
    
    # Khách sạn & Homestay (Accommodation)
    "hotel", "motel", "hostel", "homestay", "house", "home", "stay", 
    "boutique", "condotel", "villa", "resort", "khach", "san", "nha", 
    "nghi", "phong", "nghi", "luu", "tru", "apartment", "can", "ho",
    
    # Địa danh & Từ chung
    "danang", "da", "nang", "hanoi", "ha", "noi", "the", "and", "of",
}

NOISE_WORDS = {
    "free", "offer", "sale", "meals", "meal", "discount", "promo", "promotion",
    "best", "new", "hot", "off", "only", "top", "review", "voucher", "deal",
    "special", "gift", "combo", "package",
}

# ==================== ĐỌC PROXY XOAY VÒNG ====================
PROXIES = []
current_proxy_index = 0

if os.path.exists("proxies.txt"):
    try:
        with open("proxies.txt", "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    PROXIES.append(line)
        print(f"[*] Đã nạp {len(PROXIES)} proxy từ 'proxies.txt' để chạy xoay vòng.")
    except Exception as e:
        print(f"[!] Không đọc được file proxies.txt: {e}")

def get_current_playwright_proxy():
    global current_proxy_index
    if not PROXIES:
        return None
    p_str = PROXIES[current_proxy_index % len(PROXIES)]
    try:
        cleaned = p_str.replace("http://", "").replace("https://", "")
        if "@" in cleaned:
            auth, host_port = cleaned.split("@", 1)
            username, password = auth.split(":", 1)
            return {
                "server": f"http://{host_port}",
                "username": username,
                "password": password
            }
        else:
            return {"server": f"http://{cleaned}"}
    except Exception as e:
        return {"server": f"http://{p_str}"}

def get_current_http_proxy_handler():
    global current_proxy_index
    if not PROXIES:
        return None
    p_str = PROXIES[current_proxy_index % len(PROXIES)]
    proxy_url = p_str if p_str.startswith("http") else f"http://{p_str}"
    return urllib.request.ProxyHandler({'http': proxy_url, 'https': proxy_url})

def rotate_proxy():
    global current_proxy_index
    if PROXIES:
        current_proxy_index += 1
        log(f"   [!] Thực hiện xoay proxy sang địa chỉ mới (Index: {current_proxy_index % len(PROXIES)})")

# Cấu hình logger
logging.basicConfig(
    filename=LOG_FILE, level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s", encoding="utf-8",
)

def log(msg, level="info"):
    print(msg)
    getattr(logging, level)(msg)

# ==================== CHỐNG BOT (DELAY) ====================
def human_delay(a=MIN_DELAY, b=MAX_DELAY):
    time.sleep(random.uniform(a, b))

def clean_url_protocol(url):
    if not url:
        return url
    url = url.strip()
    if url.startswith("//"):
        return "https:" + url
    elif not url.startswith("http://") and not url.startswith("https://") and not url.startswith("mailto:") and not url.startswith("tel:"):
        return "https://" + url
    return url

# ==================== PHÂN GIẢI LINK GOOGLE MAPS RÚT GỌN ====================
def resolve_short_url(url):
    """Phân giải link rút gọn maps.app.goo.gl thành link Maps đầy đủ chứa place_id/CID"""
    url = clean_url_protocol(url)
    if not url or "maps.app.goo.gl" not in url:
        return url
    
    proxy_handler = get_current_http_proxy_handler()
    handlers = [proxy_handler] if proxy_handler else []
    opener = urllib.request.build_opener(*handlers)
    
    log(f"   -> Đang phân giải liên kết rút gọn: {url} ...")
    try:
        req = urllib.request.Request(
            url, 
            method="HEAD", 
            headers={"User-Agent": USER_AGENTS[0]}
        )
        with opener.open(req, timeout=6) as resp:
            resolved_url = resp.url
            log(f"   [+] Đã phân giải link rút gọn thành: {resolved_url}")
            return resolved_url
    except Exception as e:
        log(f"   [!] Lỗi phân giải link Maps rút gọn {url}: {e}. Dùng proxy khác...", "warning")
        rotate_proxy()
        return url

# ==================== SMART FALLBACK: HTTP CLIENT STATIC CRAWL ====================
def fetch_html_static(url, timeout=8):
    """Tải nhanh HTML tĩnh của trang web bằng urllib và proxy để tối ưu tốc độ cào"""
    url = clean_url_protocol(url)
    proxy_handler = get_current_http_proxy_handler()
    handlers = [proxy_handler] if proxy_handler else []
    opener = urllib.request.build_opener(*handlers)
    
    try:
        req = urllib.request.Request(
            url, 
            headers={
                "User-Agent": random.choice(USER_AGENTS),
                "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7"
            }
        )
        with opener.open(req, timeout=timeout) as response:
            content_type = response.headers.get('Content-Type', '').lower()
            if 'text' in content_type or 'html' in content_type or 'xml' in content_type:
                html_bytes = response.read()
                charset = 'utf-8'
                match = re.search(r'charset=([\w-]+)', content_type)
                if match:
                    charset = match.group(1)
                try:
                    return html_bytes.decode(charset, errors='ignore')
                except Exception:
                    return html_bytes.decode('utf-8', errors='ignore')
    except Exception as e:
        log(f"   [!] HTTP static fetch failed for {url}: {e}", "warning")
    return None

def extract_social_links_from_html(html, base_url):
    """Trích xuất link Facebook/Instagram từ HTML tĩnh bằng regex"""
    result = {"facebook": None, "instagram": None}
    try:
        hrefs = re.findall(r'href=["\'](https?://[^"\']+)["\']', html, re.IGNORECASE)
        for href in hrefs:
            href_lower = href.lower()
            if not result["facebook"] and "facebook.com" in href_lower:
                if "/sharer" not in href_lower and "share.php" not in href_lower \
                        and "/plugins/" not in href_lower and "l.facebook.com" not in href_lower:
                    result["facebook"] = href.split('?')[0]
            if not result["instagram"] and "instagram.com" in href_lower:
                if "/p/" not in href_lower and "/reel/" not in href_lower:
                    result["instagram"] = href.split('?')[0]
            if result["facebook"] and result["instagram"]:
                break
    except Exception:
        pass
    return result

def find_contact_link_in_html(html, base_url):
    """Tìm link liên hệ từ HTML tĩnh bằng regex"""
    contact_keywords = ["contact", "liên hệ", "lien-he", "about", "giới thiệu", "gioi-thieu", "support", "hỗ trợ"]
    try:
        links = re.findall(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', html, re.IGNORECASE | re.DOTALL)
        for href, text in links:
            text_lower = text.lower()
            href_lower = href.lower()
            if any(kw in href_lower or kw in text_lower for kw in contact_keywords):
                return urljoin(base_url, href)
    except Exception:
        pass
    return None

# ==================== CHUẨN HÓA TIẾNG VIỆT & SO KHỚP TÊN ====================
def normalize_vn(text):
    if not text:
        return ""
    text = unicodedata.normalize('NFD', text)
    text = ''.join(c for c in text if unicodedata.category(c) != 'Mn')
    text = text.replace('đ', 'd').replace('Đ', 'D')
    text = text.lower()
    text = re.sub(r'[^a-z0-9]', ' ', text)
    return text

def business_keywords(title):
    norm = normalize_vn(title)
    all_words = norm.split()

    tier1 = [w for w in all_words if len(w) >= 4 and w not in GENERIC_BIZ_WORDS and w not in NOISE_WORDS]
    if tier1:
        return tier1

    tier2 = [w for w in all_words if len(w) >= 3 and w not in GENERIC_BIZ_WORDS and w not in NOISE_WORDS]
    if tier2:
        return tier2

    tier3 = [w for w in all_words if len(w) >= 3 and w not in NOISE_WORDS]
    return tier3

def email_matches_business(email, title):
    if not email or not title:
        return False
    email_norm = (normalize_vn(email.split('@')[0]) + " " + normalize_vn(email.split('@')[-1])).replace(" ", "")
    keywords = business_keywords(title)
    if not keywords:
        return False
    for kw in keywords:
        if kw in email_norm:
            return True
    return False

# ==================== CHỐNG BOT & TỐI ƯU HÓA PLAYWRIGHT ====================
def new_stealth_context(browser, proxy_config=None):
    context = browser.new_context(
        user_agent=random.choice(USER_AGENTS),
        viewport=random.choice(VIEWPORTS),
        locale="vi-VN",
        proxy=proxy_config
    )
    context.add_init_script(
        """
        Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
        window.chrome = { runtime: {} };
        Object.defineProperty(navigator, 'languages', { get: () => ['vi-VN', 'vi', 'en-US'] });
        Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3, 4, 5] });
        """
    )
    return context

def setup_resource_blocking(context_or_page, is_maps=False):
    """Chặn các tài nguyên thừa (hình ảnh, stylesheet trên web ngoài Maps, media, font và script analytics) để tăng tốc 2-5 lần"""
    def block_resources(route):
        resource_type = route.request.resource_type
        url = route.request.url.lower()
        
        # Chặn hình ảnh, font, media
        if resource_type in ["image", "font", "media"]:
            route.abort()
        # Chặn CSS đối với các website thường để cào nhanh hơn (Google Maps cần CSS để render panel nên bỏ qua)
        elif resource_type == "stylesheet" and not is_maps:
            route.abort()
        # Chặn các dịch vụ analytics, tracking phổ biến
        elif any(track in url for track in ["google-analytics", "fbods", "facebook.net", "connect.facebook.net", "doubleclick", "googleadservices"]):
            route.abort()
        else:
            route.continue_()
            
    context_or_page.route("**/*", block_resources)

def safe_goto(page, url, timeout=20000, retries=MAX_RETRIES):
    url = clean_url_protocol(url)
    for attempt in range(1, retries + 2):
        try:
            page.goto(url, timeout=timeout, wait_until="domcontentloaded")
            return True
        except PWTimeout:
            log(f"   [!] Timeout khi tải {url} (lần {attempt})", "warning")
        except Exception as e:
            log(f"   [!] Lỗi khi tải {url}: {e} (lần {attempt})", "warning")
        if attempt <= retries:
            human_delay(0.8, 1.5)
    return False

def page_text_safe(page):
    try:
        return page.locator("body").inner_text()
    except Exception:
        return ""

def page_html_source_safe(page):
    try:
        return page.content()
    except Exception:
        return ""

def find_emails_in_html_source(page):
    html = page_html_source_safe(page)
    return find_emails_in_text(html)

# Biến toàn cục tích lũy số điện thoại tìm được cho bản ghi hiện tại
CURRENT_RECORD_PHONES = set()

def find_phones_in_html(html):
    if not html:
        return []
    
    # Từ khóa chỉ các bên thứ ba, đặt phòng trung gian hoặc tổng đài hỗ trợ
    booking_keywords = [
        "booking", "agoda", "tripadvisor", "fresha", "bluepillow", "vio.com", 
        "freecancellations", "traveloka", "klook", "trivago", 
        "foody", "riviu", "shopee", "lazada", "tiki", "hotline booking",
        "tổng đài đặt", "cskh", "chăm sóc khách hàng", "thiết kế web", 
        "web design", "developer", "lập trình", "bản quyền", "copyright"
    ]
    
    known_third_party_phones = {
        "02844582026", "02844582393", # Agoda
        "02839113500",                # Booking.com
        "19002083",                   # Foody
        "19006067",                   # Shopee
    }
    
    phones = []
    # Tìm các đường dẫn gọi điện href="tel:..."
    raw_matches = re.finditer(r'href=["\']tel:([^"\']+)["\']', html, re.IGNORECASE)
    for m in raw_matches:
        tel = m.group(1)
        start, end = m.start(), m.end()
        
        # Kiểm tra ngữ cảnh HTML xung quanh (50 ký tự)
        context_start = max(0, start - 50)
        context_end = min(len(html), end + 50)
        context = html[context_start:context_end].lower()
        if any(kw in context for kw in booking_keywords):
            continue
            
        # Làm sạch và chuẩn hóa đầu số
        cleaned = re.sub(r'[^\d+]', '', tel)
        if cleaned.startswith('+84'):
            cleaned = '0' + cleaned[3:]
        elif cleaned.startswith('84') and len(cleaned) > 9:
            cleaned = '0' + cleaned[2:]
            
        if cleaned in known_third_party_phones:
            continue
            
        if len(cleaned) in (10, 11) and cleaned.startswith('0'):
            phones.append(cleaned)
    return phones

def find_phones_in_text(text):
    if not text:
        return []
        
    booking_keywords = [
        "booking", "agoda", "tripadvisor", "fresha", "bluepillow", "vio.com", 
        "freecancellations", "traveloka", "klook", "trivago", 
        "foody", "riviu", "shopee", "lazada", "tiki", "hotline booking",
        "tổng đài đặt", "cskh", "chăm sóc khách hàng", "thiết kế web", 
        "web design", "developer", "lập trình", "bản quyền", "copyright"
    ]
    
    known_third_party_phones = {
        "02844582026", "02844582393", # Agoda
        "02839113500",                # Booking.com
        "19002083",                   # Foody
        "19006067",                   # Shopee
    }
    
    # Quét Regex tìm các chuỗi số điện thoại Việt Nam tiềm năng hoặc Hotline
    raw_matches = re.finditer(r'(?:\+84|84|0|1800|1900)(?:[\s.-]*\d){6,10}', text)
    phones = []
    for m in raw_matches:
        match_str = m.group()
        start, end = m.start(), m.end()
        
        # Kiểm tra ngữ cảnh văn bản xung quanh (50 ký tự)
        context_start = max(0, start - 50)
        context_end = min(len(text), end + 50)
        context = text[context_start:context_end].lower()
        if any(kw in context for kw in booking_keywords):
            continue
            
        cleaned = re.sub(r'[^\d+]', '', match_str)
        if cleaned.startswith('+84'):
            cleaned = '0' + cleaned[3:]
        elif cleaned.startswith('84') and len(cleaned) > 9:
            cleaned = '0' + cleaned[2:]
            
        if cleaned in known_third_party_phones:
            continue
        
        # Kiểm tra độ dài hợp lệ của số di động/bàn (10-11 số bắt đầu bằng 0)
        if cleaned.startswith('0'):
            if len(cleaned) in (10, 11):
                phones.append(cleaned)
        # Kiểm tra Hotline (8 hoặc 10 số bắt đầu bằng 1800 hoặc 1900)
        elif cleaned.startswith(('1800', '1900')):
            if len(cleaned) in (8, 10):
                phones.append(cleaned)
    return phones

def remove_html_noise(text):
    if not text:
        return ""
    # Loại bỏ các thẻ script và nội dung bên trong
    text = re.sub(r'<script\b[^<]*(?:(?!<\/script>)<[^<]*)*<\/script>', '', text, flags=re.IGNORECASE)
    # Loại bỏ các thẻ style và nội dung bên trong
    text = re.sub(r'<style\b[^<]*(?:(?!<\/style>)<[^<]*)*<\/style>', '', text, flags=re.IGNORECASE)
    # Loại bỏ các thẻ svg và nội dung bên trong
    text = re.sub(r'<svg\b[^<]*(?:(?!<\/svg>)<[^<]*)*<\/svg>', '', text, flags=re.IGNORECASE)
    # Loại bỏ comment HTML
    text = re.sub(r'<!--.*?-->', '', text, flags=re.DOTALL)
    return text

def decode_obfuscated_emails(text):
    if not text:
        return []
    if "<" in text and ">" in text:
        # Trích xuất số điện thoại trước khi xóa nhiễu tag HTML
        html_phones = find_phones_in_html(text)
        text_phones = find_phones_in_text(text)
        for p in html_phones + text_phones:
            CURRENT_RECORD_PHONES.add(p)
        text = remove_html_noise(text)
    else:
        text_phones = find_phones_in_text(text)
        for p in text_phones:
            CURRENT_RECORD_PHONES.add(p)
    pattern = re.compile(
        r'([a-zA-Z0-9._%-]+)\s*[\[\(]\s*at\s*[\]\)]\s*'
        r'([a-zA-Z0-9-]+)\s*[\[\(]\s*dot\s*[\]\)]\s*'
        r'([a-zA-Z]{2,})',
        re.IGNORECASE
    )
    candidates = []
    for m in pattern.finditer(text):
        local, domain, tld = m.group(1), m.group(2), m.group(3)
        email = f"{local}@{domain}.{tld}".lower()
        candidates.append(email)
    return find_emails_in_text(" ".join(candidates))

def extract_social_links_from_page(page):
    result = {"facebook": None, "instagram": None}
    try:
        links = page.locator('a[href]').all()
        for link in links:
            try:
                href = (link.get_attribute('href') or "").strip()
                href_lower = href.lower()
                if not result["facebook"] and "facebook.com" in href_lower:
                    if "/sharer" not in href_lower and "share.php" not in href_lower \
                            and "/plugins/" not in href_lower and "l.facebook.com" not in href_lower:
                        result["facebook"] = href.split('?')[0]
                if not result["instagram"] and "instagram.com" in href_lower:
                    if "/p/" not in href_lower and "/reel/" not in href_lower:
                        result["instagram"] = href.split('?')[0]
                if result["facebook"] and result["instagram"]:
                    break
            except Exception:
                continue
    except Exception:
        pass
    return result

def is_search_blocked(text):
    text_l = text.lower()
    block_signals = [
        "unusual traffic", "captcha", "detected unusual",
        "our systems have detected", "verify you are human",
        "sorry, we just need to make sure", "checking your browser",
    ]
    return any(kw in text_l for kw in block_signals)

# ==================== LỌC EMAIL TRONG VĂN BẢN ====================
PLACEHOLDER_LOCAL_PARTS = {
    "your", "yourname", "youremail", "name", "email", "user", "username",
    "sample", "someone", "anyone", "firstname", "lastname", "fullname",
    "yourcompany", "companyname", "recipient", "sender",
}

FAKE_TLD_SUFFIXES = {
    "html", "htm", "php", "asp", "aspx", "jsp", "js", "css", "json", "xml",
    "png", "jpg", "jpeg", "gif", "svg", "webp", "ico", "pdf", "doc", "docx",
    "zip", "rar", "exe", "txt", "csv",
}

def find_emails_in_text(text):
    if not text:
        return []
    if "<" in text and ">" in text:
        # Trích xuất số điện thoại trước khi xóa nhiễu tag HTML
        html_phones = find_phones_in_html(text)
        text_phones = find_phones_in_text(text)
        for p in html_phones + text_phones:
            CURRENT_RECORD_PHONES.add(p)
        text = remove_html_noise(text)
    else:
        text_phones = find_phones_in_text(text)
        for p in text_phones:
            CURRENT_RECORD_PHONES.add(p)
    emails = re.findall(r'[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}', text)
    valid_emails = []
    for email in emails:
        email_lower = email.lower().strip().rstrip('.')
        if email_lower.endswith(FAKE_EMAIL_SUFFIXES):
            continue
        if any(word in email_lower for word in DISCARD_WORDS):
            continue
        local_part = email_lower.split('@')[0]
        if len(local_part) > 40:
            continue
        if len(local_part) < 2:
            continue
        if local_part in PLACEHOLDER_LOCAL_PARTS:
            continue
        domain_part = email_lower.split('@')[-1]
        if not re.match(r'^[a-z0-9.-]+\.[a-z]{2,24}$', domain_part):
            continue
        tld_part = domain_part.rsplit('.', 1)[-1]
        if tld_part in FAKE_TLD_SUFFIXES:
            continue
        domain_first_label = domain_part.split('.')[0]
        if len(domain_first_label) < 2:
            continue
        if email_lower not in valid_emails:
            valid_emails.append(email_lower)
    return valid_emails

def collect_all_emails(emails, website=None):
    if not emails:
        return None

    ordered = list(emails)
    if website:
        try:
            site_domain = urlparse(website).netloc.lower().replace("www.", "").split(':')[0]
            if site_domain:
                domain_match = [e for e in ordered if site_domain in e.split('@')[-1]]
                others = [e for e in ordered if e not in domain_match]
                ordered = domain_match + others
        except Exception:
            pass

    non_noreply = [e for e in ordered if not re.search(r'no-?reply|do-?not-?reply', e)]
    noreply_list = [e for e in ordered if re.search(r'no-?reply|do-?not-?reply', e)]
    final = non_noreply if non_noreply else noreply_list

    seen = set()
    unique = []
    for e in final:
        if e not in seen:
            seen.add(e)
            unique.append(e)

    return " - ".join(unique) if unique else None

def extract_mailto(page):
    try:
        emails = []
        for el in page.locator('a[href^="mailto:"]').all():
            href = el.get_attribute('href') or ""
            raw = href.replace('mailto:', '').split('?')[0].strip().lower()
            for part in re.split(r'[,;\s]+', raw):
                part = part.strip()
                if part and '@' in part and not any(w in part for w in DISCARD_WORDS):
                    if part not in emails:
                        emails.append(part)
        return ' - '.join(emails) if emails else None
    except Exception:
        pass
    return None

# ==================== BƯỚC 0: TRUY CẬP LINK GOOGLE MAPS ====================
def crawl_maps_url(page, maps_url):
    """
    Truy cập link Google Maps (cột 'url') để lấy thêm website/facebook/địa chỉ
    và trích xuất thêm các link Kết quả trên web (Web results) ở cuối panel.
    """
    result = {"website": None, "address": None, "email": None, "email_source": None, "web_results_links": []}
    if not maps_url or "google.com/maps" not in maps_url:
        return result
    
    # Phân giải link rút gọn
    actual_maps_url = resolve_short_url(maps_url)
    
    log(f"   -> Đang truy cập link Google Maps để lấy thông tin gốc...")
    try:
        # Cài đặt chặn tài nguyên Playwright riêng cho Google Maps (Không chặn CSS để render bảng)
        setup_resource_blocking(page.context if hasattr(page, "context") else page, is_maps=True)
        
        if not safe_goto(page, actual_maps_url, timeout=20000):
            return result
        human_delay(1.0, 1.8)

        mail = extract_mailto(page)
        if mail:
            result["email"] = mail
            result["email_source"] = actual_maps_url

        # Tìm link website
        try:
            site_link = page.locator('a[data-item-id="authority"]').first
            href = site_link.get_attribute('href', timeout=3000)
            if href and "google.com" not in href:
                result["website"] = href
        except Exception:
            pass

        # Tìm địa chỉ
        try:
            addr_el = page.locator('button[data-item-id="address"]').first
            addr_text = addr_el.inner_text(timeout=3000)
            if addr_text:
                result["address"] = addr_text.strip()
        except Exception:
            pass

        # === CUỘN BẢNG CHI TIẾT ĐỂ TẢI "KẾT QUẢ TRÊN WEB" (WEB RESULTS) ===
        try:
            scrollable = page.locator("div.dS8AEf").first
            if scrollable.count() > 0:
                log("   -> Đang cuộn panel chi tiết để tải mục 'Kết quả trên web'...")
                for _ in range(3):
                    page.evaluate('(el) => el.scrollTop = el.scrollHeight', scrollable.element_handle())
                    time.sleep(0.3)
            else:
                page.keyboard.press("End")
                time.sleep(0.4)
        except Exception as se:
            log(f"   [!] Lỗi khi cuộn panel: {se}", "warning")

        # === TRÍCH XUẤT LIÊN KẾT TỪ "KẾT QUẢ TRÊN WEB" ===
        try:
            heading_xpath = (
                '//*[self::div or self::span or self::h2 or self::h3]'
                '[text()="Kết quả trên web" or text()="Web results" or '
                'contains(text(), "Kết quả trên web") or contains(text(), "Web results")]'
            )
            heading = page.locator(f'xpath={heading_xpath}').first
            if heading.count() > 0:
                log("   -> Tìm thấy mục 'Kết quả trên web' (Web Results). Đang trích xuất liên kết...")
                js_extract = """
                (heading) => {
                    let links = [];
                    let current = heading;
                    for (let i = 0; i < 4; i++) {
                        if (!current) break;
                        let anchors = current.querySelectorAll('a[href]');
                        for (let a of anchors) {
                            let href = a.getAttribute('href');
                            if (href && !href.includes('google.com') && !href.includes('gstatic.com') && 
                                !href.startsWith('tel:') && !href.startsWith('mailto:')) {
                                if (!links.includes(href)) {
                                    links.push(href);
                                }
                            }
                        }
                        if (links.length > 0) break;
                        
                        let sibling = current.nextElementSibling;
                        while (sibling) {
                            let s_anchors = sibling.querySelectorAll('a[href]');
                            for (let a of s_anchors) {
                                let href = a.getAttribute('href');
                                if (href && !href.includes('google.com') && !href.includes('gstatic.com') && 
                                    !href.startsWith('tel:') && !href.startsWith('mailto:')) {
                                    if (!links.includes(href)) {
                                        links.push(href);
                                    }
                                }
                            }
                            sibling = sibling.nextElementSibling;
                        }
                        if (links.length > 0) break;
                        current = current.parentElement;
                    }
                    return links;
                }
                """
                extracted_urls = page.evaluate(js_extract, heading.element_handle())
                if extracted_urls:
                    cleaned_urls = []
                    for url in extracted_urls:
                        url_clean = url.strip()
                        if url_clean and url_clean not in cleaned_urls:
                            cleaned_urls.append(url_clean)
                    result["web_results_links"] = cleaned_urls
                    log(f"   -> Tìm thấy {len(cleaned_urls)} liên kết liên quan từ Web Results: {cleaned_urls}")
            else:
                log("   -> Không tìm thấy mục 'Kết quả trên web' trên trang Maps này.")
        except Exception as ee:
            log(f"   [!] Lỗi khi trích xuất Web Results: {ee}", "warning")

    except Exception as e:
        log(f"   [!] Lỗi khi quét Google Maps: {e}", "warning")
    
    # Thiết lập lại việc chặn tài nguyên chuẩn sau khi thoát Google Maps
    setup_resource_blocking(page.context if hasattr(page, "context") else page, is_maps=False)
    return result

def crawl_maps_by_name(page, title, address):
    query = f"{title} {address.split(',')[0].strip() if address and address != 'N/A' else ''}" .strip()
    search_url = f"https://www.google.com/maps/search/{quote(query)}"
    log(f"   -> [Được 4] Tìm trực tiếp trên Google Maps: {query}")
    try:
        setup_resource_blocking(page.context if hasattr(page, "context") else page, is_maps=True)
        if not safe_goto(page, search_url, timeout=15000):
            return None, None
        human_delay(1.0, 1.8)

        try:
            first_result = page.locator('a[href*="/maps/place/"]').first
            if first_result.count() > 0:
                first_result.click()
                human_delay(0.8, 1.2)
        except Exception:
            pass

        mail = extract_mailto(page)
        if mail:
            return mail, search_url

        try:
            site_link = page.locator('a[data-item-id="authority"]').first
            href = site_link.get_attribute('href', timeout=3000)
            if href and "google.com" not in href and not is_non_website_url(href):
                log(f"   -> [Được 4] Tìm thấy website từ Maps panel: {href}")
                ws_email, _, ws_source = crawl_website_for_email(page, href)
                if ws_email:
                    return ws_email, ws_source
        except Exception:
            pass

    except Exception as e:
        log(f"   [!] Lỗi khi tìm trên Google Maps: {e}", "warning")
    setup_resource_blocking(page.context if hasattr(page, "context") else page, is_maps=False)
    return None, None

# ==================== FACEBOOK ====================
def crawl_facebook_for_email(page, url):
    log(f"   -> Đang quét Fanpage Facebook: {url}")
    try:
        clean_url = url.split('?')[0].rstrip('/')
        if "facebook.com" in clean_url and "mbasic.facebook.com" not in clean_url:
            # Sử dụng mbasic.facebook.com thay cho m.facebook.com để tải cực nhẹ và né các popup phiền toái tốt hơn
            clean_url = clean_url.replace("www.facebook.com", "mbasic.facebook.com").replace(
                "m.facebook.com", "mbasic.facebook.com"
            ).replace("//facebook.com", "//mbasic.facebook.com")
            
        about_url = clean_url
        if not clean_url.endswith('/about') and "profile.php" not in clean_url:
            about_url = f"{clean_url}/about"

        if not safe_goto(page, about_url):
            return None, None
        human_delay()

        all_found = []
        mail_str = extract_mailto(page)
        if mail_str:
            all_found.extend([e.strip() for e in mail_str.split(' - ') if e.strip()])

        all_found.extend(find_emails_in_text(page_text_safe(page)))
        all_found.extend(find_emails_in_html_source(page))
        all_found.extend(decode_obfuscated_emails(page_text_safe(page) + " " + page_html_source_safe(page)))

        result = collect_all_emails(all_found, url)
        if result:
            log(f"   -> Tìm thấy email trên Fanpage Facebook: {result}")
            return result, about_url
        return None, None
    except Exception as e:
        log(f"   [!] Lỗi khi quét Fanpage Facebook: {e}", "warning")
    return None, None

# ==================== INSTAGRAM ====================
def crawl_instagram_for_email(page, url):
    log(f"   -> Đang quét Instagram: {url}")
    try:
        if not safe_goto(page, url, timeout=15000):
            return None, None
        human_delay(1.0, 1.8)

        all_found = []
        mail_str = extract_mailto(page)
        if mail_str:
            all_found.extend([e.strip() for e in mail_str.split(' - ') if e.strip()])

        all_found.extend(find_emails_in_text(page_text_safe(page)))
        all_found.extend(find_emails_in_html_source(page))

        result = collect_all_emails(all_found, url)
        if result:
            log(f"   -> Tìm thấy email trên Instagram: {result}")
            return result, url
        return None, None
    except Exception as e:
        log(f"   [!] Lỗi khi quét Instagram: {e}", "warning")
    return None, None

# ==================== WEBSITE (SMART FALLBACK) ====================
def crawl_website_for_email(page, url):
    """
    Quét website để tìm email.
    SỬ DỤNG SMART FALLBACK: Tải trang chủ bằng HTTP Client trước. Nếu tìm thấy email, 
    ta trả về luôn để tiết kiệm thời gian khởi động Playwright. Nếu không thấy,
    ta mới dùng Playwright mở trình duyệt để render JS đầy đủ.
    """
    log(f"   -> Đang quét Website: {url}")
    discovered_social = {"facebook": None, "instagram": None}
    main_found = []
    contact_found = []
    contact_url = None
    
    # --- BƯỚC 1: SMART FALLBACK (HTTP STATIC FETCH) ---
    html_static = fetch_html_static(url)
    if html_static:
        log("      [+] Đã tải xong HTML tĩnh. Đang phân tích email...")
        main_found.extend(find_emails_in_text(html_static))
        main_found.extend(decode_obfuscated_emails(html_static))
        
        # Tìm link MXH và link liên hệ từ HTML tĩnh
        social_links = extract_social_links_from_html(html_static, url)
        discovered_social.update(social_links)
        contact_url = find_contact_link_in_html(html_static, url)
        
        if contact_url and contact_url != url:
            log(f"      [+] Tải HTTP tĩnh trang liên hệ con: {contact_url}")
            html_contact = fetch_html_static(contact_url)
            if html_contact:
                contact_found.extend(find_emails_in_text(html_contact))
                contact_found.extend(decode_obfuscated_emails(html_contact))
                contact_social = extract_social_links_from_html(html_contact, url)
                if not discovered_social["facebook"] and contact_social["facebook"]:
                    discovered_social["facebook"] = contact_social["facebook"]
                if not discovered_social["instagram"] and contact_social["instagram"]:
                    discovered_social["instagram"] = contact_social["instagram"]
        
        result = collect_all_emails(main_found + contact_found, url)
        if result:
            source = url if main_found else (contact_url or url)
            log(f"   ✓ [Smart Fallback] Tìm thấy email qua HTTP tĩnh: {result}")
            return result, discovered_social, source
            
    # --- BƯỚC 2: RENDER BẰNG PLAYWRIGHT (Nếu HTTP tĩnh không tìm thấy email) ---
    log("      [-] Không tìm thấy email qua HTTP tĩnh. Chuyển sang dùng Playwright...")
    try:
        if not safe_goto(page, url):
            return None, discovered_social, None
        human_delay()

        mail_str = extract_mailto(page)
        if mail_str:
            main_found.extend([e.strip() for e in mail_str.split(' - ') if e.strip()])

        main_found.extend(find_emails_in_text(page_text_safe(page)))
        main_found.extend(find_emails_in_html_source(page))
        main_found.extend(decode_obfuscated_emails(
            page_text_safe(page) + " " + page_html_source_safe(page)
        ))

        discovered_social = extract_social_links_from_page(page)

        # Tìm và quét trang liên hệ con
        contact_keywords = [
            "contact", "liên hệ", "lien-he", "about", "giới thiệu",
            "gioi-thieu", "support", "hỗ trợ",
        ]
        try:
            for link in page.locator('a').all():
                try:
                    href = link.get_attribute('href')
                    text = link.inner_text().lower()
                    if href and any(kw in href.lower() or kw in text for kw in contact_keywords):
                        contact_url = urljoin(url, href)
                        break
                except Exception:
                    continue
        except Exception:
            pass

        if contact_url and contact_url != url:
            log(f"   -> Chuyển hướng quét trang liên hệ con: {contact_url}")
            if safe_goto(page, contact_url, timeout=15000):
                human_delay(1.0, 1.8)
                mail_str2 = extract_mailto(page)
                if mail_str2:
                    contact_found.extend([e.strip() for e in mail_str2.split(' - ') if e.strip()])
                contact_found.extend(find_emails_in_text(page_text_safe(page)))
                contact_found.extend(find_emails_in_html_source(page))
                contact_found.extend(decode_obfuscated_emails(
                    page_text_safe(page) + " " + page_html_source_safe(page)
                ))
                contact_social = extract_social_links_from_page(page)
                if not discovered_social["facebook"] and contact_social["facebook"]:
                    discovered_social["facebook"] = contact_social["facebook"]
                if not discovered_social["instagram"] and contact_social["instagram"]:
                    discovered_social["instagram"] = contact_social["instagram"]

    except Exception as e:
        log(f"   [!] Lỗi khi quét Website: {e}", "warning")

    result = collect_all_emails(main_found + contact_found, url)
    if result:
        source = url if main_found else (contact_url or url)
        if ' - ' in result:
            log(f"   -> Tìm thấy {len(result.split(' - '))} email trên website: {result}")
        else:
            log(f"   -> Tìm thấy email trên website: {result}")
        return result, discovered_social, source
    return None, discovered_social, None

def build_query(title, address):
    admin_region = ""
    if address and address != "N/A" and "," in address:
        admin_region = address.split(',', 1)[1].strip()
    return f'{title} {admin_region} email'.strip() if admin_region else f'{title} email'

# ==================== TÌM KIẾM ĐA CÔNG CỤ ====================
def search_duckduckgo(page, title, address):
    query = build_query(title, address)
    url = f"https://duckduckgo.com/html/?q={quote(query)}"
    log(f"   -> Đang tìm trên DuckDuckGo: {query}")
    try:
        if not safe_goto(page, url, timeout=15000):
            return None, False, url
        human_delay(0.8, 1.5)
        text = page_text_safe(page)
        if is_search_blocked(text):
            return None, True, url
        found = find_emails_in_text(text)
        return found, False, url
    except Exception as e:
        log(f"   [!] Lỗi khi tìm trên DuckDuckGo: {e}", "warning")
        return None, False, url

def search_bing(page, title, address):
    query = build_query(title, address)
    url = f"https://www.bing.com/search?q={quote(query)}"
    log(f"   -> Đang tìm trên Bing: {query}")
    try:
        if not safe_goto(page, url, timeout=15000):
            return None, False, url
        human_delay(0.8, 1.5)
        text = page_text_safe(page)
        if is_search_blocked(text):
            return None, True, url
        found = find_emails_in_text(text)
        return found, False, url
    except Exception as e:
        log(f"   [!] Lỗi khi tìm trên Bing: {e}", "warning")
        return None, False, url

def search_google(page, title, address):
    query = build_query(title, address)
    url = f"https://www.google.com/search?q={quote(query)}"
    log(f"   -> Đang tìm trên Google: {query}")
    try:
        if not safe_goto(page, url, timeout=15000):
            return None, False, url
        human_delay(3, 5)
        text = page_text_safe(page)
        if is_search_blocked(text):
            return None, True, url
        found = find_emails_in_text(text)
        return found, False, url
    except Exception as e:
        log(f"   [!] Lỗi khi tìm trên Google: {e}", "warning")
        return None, False, url

SEARCH_ENGINES = [
    ("duckduckgo", search_duckduckgo),
    ("bing", search_bing),
]

def search_web_for_email(page, title, address, website, blocked_engines):
    engines = [e for e in SEARCH_ENGINES if e[0] not in blocked_engines]
    discovered_fb = None
    blocked_this_call = False
    for name, fn in engines:
        found, blocked, search_url = fn(page, title, address)
        if blocked:
            log(f"   [!] {name} đang chặn (captcha/unusual traffic). Tự động đổi proxy và xoay vòng...", "warning")
            rotate_proxy()
            blocked_engines.add(name)
            blocked_this_call = True
            continue
        if found:
            confident = [e for e in found if email_matches_business(e, title)]
            best = collect_all_emails(confident, website)
            if best:
                log(f"   -> Tìm thấy email liên quan qua {name}: {best}")
                return best, discovered_fb, search_url, blocked_this_call
            else:
                log(f"   -> {name} có email nhưng không khớp tên tiệm -> bỏ qua.")

        if not discovered_fb:
            try:
                fb_links = page.locator('a[href*="facebook.com"]').all()
                for fb_link in fb_links:
                    href = (fb_link.get_attribute('href') or "").strip()
                    href_lower = href.lower()
                    if "facebook.com" in href_lower and "/sharer" not in href_lower \
                            and "share.php" not in href_lower and "l.facebook.com" not in href_lower \
                            and "/plugins/" not in href_lower and "/login" not in href_lower:
                        discovered_fb = href.split('?')[0]
                        break
            except Exception:
                pass

    if discovered_fb:
        log(f"   -> [Bước 3.5] Tìm thấy Fanpage Facebook từ kết quả search: {discovered_fb}")
        fb_email, fb_source = crawl_facebook_for_email(page, discovered_fb)
        if fb_email:
            return fb_email, discovered_fb, fb_source, blocked_this_call

    return None, discovered_fb, None, blocked_this_call

# ==================== GHI FILE AN TOÀN ====================
def atomic_save(records, target_file):
    tmp_file = target_file + ".tmp"
    try:
        with open(tmp_file, 'w', encoding='utf-8') as f:
            json.dump(records, f, ensure_ascii=False, indent=2)
        os.replace(tmp_file, target_file)
        return True
    except Exception as e:
        log(f"   [!] Lỗi khi ghi tệp: {e}", "error")
        return False

# ==================== PHƯƠNG THỨC KHỞI TẠO BROWSER ====================
def create_browser_instance(p):
    proxy_config = get_current_playwright_proxy()
    headless_mode = "--show-browser" not in sys.argv  # Cho phép truyền tham số --show-browser để debug
    
    if USE_MY_CHROME_PROFILE:
        log(f"[*] Đang sử dụng Chrome thật: {CHROME_PROFILE_PATH}...")
        context = p.chromium.launch_persistent_context(
            CHROME_PROFILE_PATH, channel="chrome", headless=headless_mode, proxy=proxy_config
        )
        browser = None
    else:
        log(f"[*] Đang sử dụng trình duyệt ảo mặc định (Headless={headless_mode})...")
        browser = p.chromium.launch(headless=headless_mode)
        context = new_stealth_context(browser, proxy_config)
        
    setup_resource_blocking(context, is_maps=False)
    page = context.pages[0] if context.pages else context.new_page()
    return browser, context, page

def recreate_playwright_session(p, browser, context, page):
    """Đóng phiên cũ và khởi tạo phiên Chrome mới kèm theo xoay vòng Proxy"""
    log("[*] Đóng phiên trình duyệt cũ để giải phóng RAM...")
    try:
        page.close()
        context.close()
        if browser:
            browser.close()
    except Exception:
        pass
    rotate_proxy()
    return create_browser_instance(p)

# ==================== HÀM CHÍNH KHỞI CHẠY ====================
def _release_lock(lock_path):
    try:
        if os.path.exists(lock_path):
            os.remove(lock_path)
    except Exception:
        pass

def harvest_emails():
    target_file = TARGET_JSON_FILE
    if not os.path.exists(target_file):
        json_files = [f for f in os.listdir('.') if f.endswith('.json')]
        if not json_files:
            log("[!] Không tìm thấy file JSON nào trong thư mục hiện tại.", "error")
            return
        target_file = json_files[0]

    lock_file = target_file + ".lock"
    if os.path.exists(lock_file):
        log(f"[!] Tệp '{target_file}' đang bị khóa bởi tiến trình khác (lock: {lock_file}).", "error")
        return
    try:
        with open(lock_file, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
    except Exception as e:
        log(f"[!] Không tạo được file khóa: {e}", "warning")
    atexit.register(_release_lock, lock_file)

    stale_marker = target_file + ".done"
    if os.path.exists(stale_marker):
        try:
            os.remove(stale_marker)
            log(f"[*] Đã xóa cờ hoàn thành cũ '{stale_marker}'.")
        except Exception as e:
            log(f"[!] Không xóa được cờ cũ: {e}", "warning")

    log(f"[*] Bắt đầu xử lý tệp dữ liệu: {target_file}")
    with open(target_file, 'r', encoding='utf-8') as f:
        records = json.load(f)

    to_process = [r for r in records if not r.get("email") or r["email"].strip() == ""]
    log(f"[*] Tổng số địa điểm: {len(records)}")
    log(f"[*] Số địa điểm thiếu email cần bổ sung: {len(to_process)}")

    if not to_process:
        log("[*] Tất cả bản ghi đều đã có email. Tool dừng hoạt động!")
        return

    success_count = 0
    processed_since_checkpoint = 0
    blocked_engines = set()

    with sync_playwright() as p:
        # Khởi tạo browser
        browser, context, page = create_browser_instance(p)

        for idx, item in enumerate(to_process):
            stt = item.get("stt")
            title = item.get("title", "Không rõ tên")
            website = item.get("website", "").strip()
            facebook = item.get("facebook", "").strip()
            instagram = item.get("instagram", "").strip()
            address = item.get("address", "").strip()
            maps_url = item.get("url", "").strip()
            phone = item.get("phone", "").strip()
            need_phone = not phone or phone == ""
            CURRENT_RECORD_PHONES.clear()
            
            email_found = None
            email_source = None
            discovered_social = {"facebook": None, "instagram": None}
            web_results_links = []
            visited_maps = False
            need_session_refresh = False  # khởi tạo TRƯỚC try để luôn có giá trị dù bước nào bên trong lỗi sớm

            log(f"\n[{idx + 1}/{len(to_process)}] Đang xử lý STT {stt}: {title}...")

            try:
                # Bước 0: Google Maps nếu thiếu website/địa chỉ
                if maps_url and (not website or not address):
                    maps_info = crawl_maps_url(page, maps_url)
                    visited_maps = True
                    web_results_links = maps_info.get("web_results_links", [])
                    
                    if maps_info.get("email"):
                        email_found = maps_info["email"]
                        email_source = maps_info.get("email_source")
                    if not website and maps_info.get("website"):
                        website = maps_info["website"]
                        item["website"] = website
                    if not address and maps_info.get("address"):
                        address = maps_info["address"]
                        item["address"] = address

                # Phân loại lại website mới lấy từ Maps
                if website and is_facebook(website):
                    if not facebook:
                        facebook = website
                        item["facebook"] = facebook
                    website = ""
                elif website and is_instagram(website):
                    if not instagram:
                        instagram = website
                        item["instagram"] = instagram
                    website = ""
                elif website and is_non_website_url(website):
                    log(f"   -> Website '{website}' là link MXH/tin nhắn, bỏ qua quét website.")
                    website = ""

                # Bước 1: Quét website gốc
                if not email_found and website:
                    email_found, discovered_social, email_source = crawl_website_for_email(page, website)

                # Bước 1.5: Quét FB/IG tìm thấy từ website
                if not email_found and discovered_social.get("facebook"):
                    fb_url = discovered_social["facebook"]
                    log(f"   -> [Bước 1.5] Tìm thấy link Facebook trên website: {fb_url}")
                    email_found, email_source = crawl_facebook_for_email(page, fb_url)
                    if not facebook:
                        facebook = fb_url
                        item["facebook"] = facebook

                if discovered_social.get("instagram") and not instagram:
                    instagram = discovered_social["instagram"]
                    item["instagram"] = instagram

                if not email_found and discovered_social.get("instagram"):
                    ig_url = discovered_social["instagram"]
                    log(f"   -> [Bước 1.5] Tìm thấy link Instagram trên website: {ig_url}")
                    email_found, email_source = crawl_instagram_for_email(page, ig_url)

                # Bước 2: Quét facebook cột riêng
                if not email_found and facebook:
                    email_found, email_source = crawl_facebook_for_email(page, facebook)

                # Bước 2.5: Quét instagram cột riêng
                if not email_found and instagram:
                    email_found, email_source = crawl_instagram_for_email(page, instagram)

                # === BƯỚC 2.7 (MỚI): TRUY CẬP MAPS LẤY WEB RESULTS NẾU CHƯA TỪNG TRUY CẬP ===
                if not email_found and maps_url and not visited_maps:
                    log(f"   -> [Bước 2.7] Chưa tìm thấy email. Truy cập Maps để lấy các Kết quả trên web (Web Results)...")
                    maps_info = crawl_maps_url(page, maps_url)
                    visited_maps = True
                    web_results_links = maps_info.get("web_results_links", [])
                    if maps_info.get("email"):
                        email_found = maps_info["email"]
                        email_source = maps_info.get("email_source")
                    if not website and maps_info.get("website"):
                        website = maps_info["website"]
                        item["website"] = website
                    if not address and maps_info.get("address"):
                        address = maps_info["address"]
                        item["address"] = address

                # === BƯỚC 2.8 (MỚI): CÀO EMAIL TỪ CÁC LINK TRONG WEB RESULTS ===
                if not email_found and web_results_links:
                    log(f"   -> [Bước 2.8] Bắt đầu cào email từ các link ở mục Kết quả trên web (Web Results)...")
                    # Lọc các liên kết trung gian/bị chặn và chỉ cào tối đa 2 liên kết đầu tiên để tiết kiệm thời gian
                    valid_web_links = [l for l in web_results_links if not is_non_website_url(l)]
                    for web_link in valid_web_links[:2]:
                        if is_facebook(web_link):
                            log(f"      - Đang cào Facebook từ Web Results: {web_link}")
                            email_found, email_source = crawl_facebook_for_email(page, web_link)
                            if not facebook:
                                facebook = web_link
                                item["facebook"] = facebook
                        elif is_instagram(web_link):
                            log(f"      - Đang cào Instagram từ Web Results: {web_link}")
                            email_found, email_source = crawl_instagram_for_email(page, web_link)
                            if not instagram:
                                instagram = web_link
                                item["instagram"] = instagram
                        else:
                            log(f"      - Đang cào Website từ Web Results: {web_link}")
                            email_found, _, email_source = crawl_website_for_email(page, web_link)
                        
                        if email_found:
                            break

                # Bước 3 + 3.5: Tìm kiếm rộng (chỉ chạy nếu hoàn toàn chưa có website chính thức và Facebook chính thức)
                if not email_found and not website and not facebook:
                    email_found, search_fb, search_source, blocked_this_round = search_web_for_email(
                        page, title, address, website, blocked_engines
                    )
                    email_source = search_source
                    if search_fb and not facebook:
                        item["facebook"] = search_fb
                    need_session_refresh = blocked_this_round

                # Bước 4: Fallback Google Maps
                if not email_found and maps_url:
                    email_found, email_source = crawl_maps_by_name(page, title, address)

            except Exception as e:
                log(f"   [!] Lỗi không mong muốn khi xử lý STT {stt}: {e}", "error")

            if email_found:
                item["email"] = email_found
                item["source"] = email_source or ""
                success_count += 1
                if email_source:
                    log(f"✓ Đã tìm thấy email: {email_found} (nguồn: {email_source})")
                else:
                    log(f"✓ Đã tìm thấy email: {email_found}")
            else:
                log("[-] Không tìm thấy email đủ tin cậy cho địa điểm này -> để trống.")

            # Ghi nhận số điện thoại nếu còn thiếu và tìm thấy số mới
            if need_phone and CURRENT_RECORD_PHONES:
                sorted_phones = sorted(list(CURRENT_RECORD_PHONES))
                phone_str = " - ".join(sorted_phones)
                item["phone"] = phone_str
                log(f"   ✓ Bổ sung số điện thoại mới: {phone_str}")

            processed_since_checkpoint += 1
            if processed_since_checkpoint >= CHECKPOINT_EVERY:
                if atomic_save(records, target_file):
                    processed_since_checkpoint = 0
                    log(f"[*] Đã ghi checkpoint vào file: {target_file}")

            human_delay()

            # Làm mới phiên trình duyệt định kỳ (giải quyết rò rỉ RAM & xoay proxy),
            # HOẶC ngay lập tức nếu vừa bị 1 search engine chặn (proxy chỉ thực sự đổi
            # khi context được tạo lại - trước đây rotate_proxy() chỉ tăng index nhưng
            # phiên browser hiện tại vẫn dùng proxy cũ đã bị chặn cho tới đủ 25 bản ghi).
            if (idx + 1) % 25 == 0 or need_session_refresh:
                if need_session_refresh:
                    log("   -> Vừa bị chặn ở bước tìm kiếm, làm mới phiên + đổi proxy ngay để không lãng phí lượt cào tiếp theo.")
                browser, context, page = recreate_playwright_session(p, browser, context, page)
                blocked_engines.clear()

        # Đóng kết nối khi kết thúc
        try:
            context.close()
            if browser:
                browser.close()
        except Exception:
            pass

    if atomic_save(records, target_file):
        log(f"\n[+] HOÀN THÀNH! Đã tìm thấy thêm {success_count} email mới.")
        log(f"[+] Dữ liệu đã được lưu trực tiếp vào tệp: {target_file}")
        try:
            with open(target_file + ".done", "w", encoding="utf-8") as f:
                json.dump({"success_count": success_count, "total_processed": len(to_process)}, f)
        except Exception as e:
            log(f"   [!] Không ghi được file .done: {e}", "warning")
    else:
        log("[!] CẢNH BÁO: Lưu file cuối cùng thất bại, kiểm tra log để biết chi tiết.", "error")

if __name__ == "__main__":
    harvest_emails()