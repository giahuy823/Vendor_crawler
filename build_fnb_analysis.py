# -*- coding: utf-8 -*-
"""
Script phân tích toàn diện file Excel 'Nhà hàng Hà Nội Tổng 9000+ dữ liệu.xlsx'
và khởi tạo 4 bộ file JSON chuẩn phục vụ thu thập dữ liệu Google Maps F&B.
"""

import os
import json
import re
import pandas as pd
import numpy as np

EXCEL_PATH = r"Folder_ThamKhao\Nhà hàng Hà Nội Tổng 9000+ dữ liệu.xlsx"

# 1. Đọc dữ liệu Excel
print(f"[*] Đang đọc file Excel: {EXCEL_PATH}...")
df = pd.read_excel(EXCEL_PATH)
total_records = len(df)
print(f"[*] Đã đọc {total_records} dòng dữ liệu.")

cat_counts = df['CategoryName'].value_counts(dropna=False).to_dict()

# 2. Xây dựng phân loại chi tiết cho toàn bộ 214 CategoryName
# Quy ước: action = "KEEP" (Giữ) hoặc "EXCLUDE" (Loại bỏ)
# group: Nhóm A-H hoặc nhóm B2B / Nguyên liệu / Dịch vụ / Rác

EXCLUDED_CATEGORIES_MAP = {
    # Nhóm A: B2B, Nhà sản xuất, Nhà phân phối, Bán buôn
    "Seafood wholesaler": {
        "group": "B2B & Cung ứng thực phẩm",
        "reason": "Đơn vị bán buôn thủy hải sản B2B, không phục vụ khách ăn uống trực tiếp",
        "subgroup": "A. Công ty và đơn vị cung ứng",
        "exception_rule": "Nếu tên có chứa 'nhà hàng', 'quán', 'lẩu', 'nướng' thì giữ lại do Maps gán sai nhãn"
    },
    "Catering food and drink supplier": {
        "group": "B2B & Cung ứng thực phẩm",
        "reason": "Nhà cung cấp suất ăn công nghiệp / tiệc lưu động B2B, không có địa điểm quán ăn cố định",
        "subgroup": "A. Công ty và đơn vị cung ứng",
        "exception_rule": "Nếu tên là nhà hàng có dịch vụ tiệc tại chỗ thì giữ lại"
    },
    "Dried seafood store": {
        "group": "Bán lẻ nguyên liệu",
        "reason": "Cửa hàng bán đồ khô, hải sản khô (nguyên liệu mang về)",
        "subgroup": "B. Nhà cung cấp nguyên liệu",
        "exception_rule": None
    },
    "Food manufacturer": {
        "group": "B2B & Cung ứng thực phẩm",
        "reason": "Nhà máy, xưởng chế biến thực phẩm đóng gói công nghiệp",
        "subgroup": "A. Công ty và đơn vị cung ứng",
        "exception_rule": None
    },
    "Food products supplier": {
        "group": "B2B & Cung ứng thực phẩm",
        "reason": "Nhà phân phối nguyên liệu, thực phẩm B2B cho nhà hàng, quán ăn",
        "subgroup": "A. Công ty và đơn vị cung ứng",
        "exception_rule": None
    },
    "Food manufacturing supply": {
        "group": "B2B & Cung ứng thực phẩm",
        "reason": "Đơn vị cung ứng phụ gia, vật tư cho nhà máy thực phẩm",
        "subgroup": "A. Công ty và đơn vị cung ứng",
        "exception_rule": None
    },
    "Food processing company": {
        "group": "B2B & Cung ứng thực phẩm",
        "reason": "Công ty gia công, chế biến thực phẩm",
        "subgroup": "A. Công ty và đơn vị cung ứng",
        "exception_rule": None
    },
    "Food producer": {
        "group": "B2B & Cung ứng thực phẩm",
        "reason": "Đơn vị nuôi trồng, sản xuất nông sản thực phẩm thô",
        "subgroup": "A. Công ty và đơn vị cung ứng",
        "exception_rule": None
    },
    "Wholesaler": {
        "group": "B2B & Cung ứng thực phẩm",
        "reason": "Đơn vị bán buôn tổng hợp",
        "subgroup": "A. Công ty và đơn vị cung ứng",
        "exception_rule": None
    },
    "Wholesale food store": {
        "group": "B2B & Cung ứng thực phẩm",
        "reason": "Đại lý bán sỉ thực phẩm",
        "subgroup": "A. Công ty và đơn vị cung ứng",
        "exception_rule": None
    },
    "Frozen food manufacturer": {
        "group": "B2B & Cung ứng thực phẩm",
        "reason": "Nhà máy sản xuất thực phẩm đông lạnh",
        "subgroup": "A. Công ty và đơn vị cung ứng",
        "exception_rule": None
    },
    "Seafood farm": {
        "group": "B2B & Cung ứng thực phẩm",
        "reason": "Đầm nuôi, trang trại nuôi trồng thủy hải sản",
        "subgroup": "A. Công ty và đơn vị cung ứng",
        "exception_rule": "Nếu có mô hình nhà hàng sinh thái / hồ câu phục vụ ăn uống thì giữ lại"
    },
    "Staple food package": {
        "group": "B2B & Cung ứng thực phẩm",
        "reason": "Đơn vị đóng gói gạo, ngũ cốc, thực phẩm thiết yếu",
        "subgroup": "A. Công ty và đơn vị cung ứng",
        "exception_rule": None
    },
    "Caterer": {
        "group": "B2B & Cung ứng thực phẩm",
        "reason": "Đơn vị nấu cỗ, cung cấp tiệc lưu động không có quán ăn đón khách",
        "subgroup": "A. Công ty và đơn vị cung ứng",
        "exception_rule": "Nếu là nhà hàng tiệc cưới có đón khách lẻ thì giữ"
    },

    # Nhóm B: Nhà cung cấp nguyên liệu, chợ, tiệm thực phẩm thô
    "Health food store": {
        "group": "Bán lẻ nguyên liệu & TPCN",
        "reason": "Cửa hàng bán thực phẩm chức năng, đồ bổ đóng hộp (không phục vụ món ăn chế biến)",
        "subgroup": "B. Nhà cung cấp nguyên liệu",
        "exception_rule": None
    },
    "Seafood market": {
        "group": "Bán lẻ nguyên liệu",
        "reason": "Chợ / vựa bán hải sản tươi sống mang về",
        "subgroup": "B. Nhà cung cấp nguyên liệu",
        "exception_rule": "Nếu có khu chế biến ăn tại chỗ dạng nhà hàng hải sản thì giữ"
    },
    "Organic food store": {
        "group": "Bán lẻ nguyên liệu",
        "reason": "Cửa hàng rau củ quả, thực phẩm hữu cơ sạch đóng gói",
        "subgroup": "B. Nhà cung cấp nguyên liệu",
        "exception_rule": None
    },
    "Butcher shop": {
        "group": "Bán lẻ nguyên liệu",
        "reason": "Cửa hàng thịt tươi sống",
        "subgroup": "B. Nhà cung cấp nguyên liệu",
        "exception_rule": "Nếu tên là 'Kong Buffet', 'Lẩu Nướng' thì giữ lại do Maps gán nhầm category"
    },
    "Frozen food store": {
        "group": "Bán lẻ nguyên liệu",
        "reason": "Cửa hàng bán đồ đông lạnh nguyên liệu (thịt bò, cá viên đông lạnh)",
        "subgroup": "B. Nhà cung cấp nguyên liệu",
        "exception_rule": None
    },
    "Food store": {
        "group": "Bán lẻ nguyên liệu",
        "reason": "Cửa hàng tạp hóa, bán đồ khô ăn liền",
        "subgroup": "B. Nhà cung cấp nguyên liệu",
        "exception_rule": None
    },
    "Meat products store": {
        "group": "Bán lẻ nguyên liệu",
        "reason": "Cửa hàng giò chả, thịt sơ chế bán mang về",
        "subgroup": "B. Nhà cung cấp nguyên liệu",
        "exception_rule": None
    },
    "Grocery store": {
        "group": "Bán lẻ nguyên liệu",
        "reason": "Cửa hàng bách hóa tổng hợp",
        "subgroup": "B. Nhà cung cấp nguyên liệu",
        "exception_rule": None
    },
    "Fresh food market": {
        "group": "Bán lẻ nguyên liệu",
        "reason": "Chợ nông sản thực phẩm tươi",
        "subgroup": "B. Nhà cung cấp nguyên liệu",
        "exception_rule": None
    },
    "Gourmet grocery store": {
        "group": "Bán lẻ nguyên liệu",
        "reason": "Cửa hàng thực phẩm nhập khẩu cao cấp (rượu vang, phô mai mang về)",
        "subgroup": "B. Nhà cung cấp nguyên liệu",
        "exception_rule": "Nếu có quầy bistro/deli phục vụ tại bàn thì giữ"
    },
    "Convenience store": {
        "group": "Bán lẻ nguyên liệu",
        "reason": "Cửa hàng tiện lợi 24/7 (Circle K, 7-Eleven...)",
        "subgroup": "B. Nhà cung cấp nguyên liệu",
        "exception_rule": None
    },
    "General store": {
        "group": "Bán lẻ nguyên liệu",
        "reason": "Cửa hàng tạp hóa thông thường",
        "subgroup": "B. Nhà cung cấp nguyên liệu",
        "exception_rule": None
    },
    "Market": {
        "group": "Bán lẻ nguyên liệu",
        "reason": "Chợ dân sinh",
        "subgroup": "B. Nhà cung cấp nguyên liệu",
        "exception_rule": None
    },
    "Store": {
        "group": "Bán lẻ thông thường",
        "reason": "Cửa hàng bán lẻ không xác định F&B",
        "subgroup": "B. Nhà cung cấp nguyên liệu",
        "exception_rule": None
    },

    # Nhóm C: Phi F&B, Thiết bị, Dịch vụ, Sự kiện, Bất động sản, Lưu trú
    "Restaurant supply store": {
        "group": "Thiết bị & Vật tư F&B",
        "reason": "Cửa hàng bán bát đĩa, nồi xoong, dụng cụ nhà hàng",
        "subgroup": "C. Những ngành không liên quan đến F&B",
        "exception_rule": None
    },
    "Bar restaurant furniture store": {
        "group": "Thiết bị & Vật tư F&B",
        "reason": "Cửa hàng bàn ghế, nội thất quán bar nhà hàng",
        "subgroup": "C. Những ngành không liên quan đến F&B",
        "exception_rule": None
    },
    "Food processing equipment": {
        "group": "Thiết bị & Vật tư F&B",
        "reason": "Đơn vị bán máy móc chế biến thực phẩm",
        "subgroup": "C. Những ngành không liên quan đến F&B",
        "exception_rule": None
    },
    "Kitchen supply store": {
        "group": "Thiết bị & Vật tư F&B",
        "reason": "Cửa hàng bán thiết bị nhà bếp",
        "subgroup": "C. Những ngành không liên quan đến F&B",
        "exception_rule": None
    },
    "Kitchen remodeler": {
        "group": "Dịch vụ & Xây dựng",
        "reason": "Đơn vị thi công, sửa chữa nhà bếp",
        "subgroup": "C. Những ngành không liên quan đến F&B",
        "exception_rule": None
    },
    "Grill store": {
        "group": "Thiết bị & Vật tư F&B",
        "reason": "Cửa hàng bán bếp nướng, lò nướng BBQ",
        "subgroup": "C. Những ngành không liên quan đến F&B",
        "exception_rule": None
    },
    "Building materials supplier": {
        "group": "Dịch vụ & Xây dựng",
        "reason": "Nhà cung cấp vật liệu xây dựng",
        "subgroup": "C. Những ngành không liên quan đến F&B",
        "exception_rule": None
    },
    "Food and beverage consultant": {
        "group": "Dịch vụ chuyên nghiệp",
        "reason": "Văn phòng tư vấn setup vận hành F&B",
        "subgroup": "C. Những ngành không liên quan đến F&B",
        "exception_rule": None
    },
    "Business development service": {
        "group": "Dịch vụ chuyên nghiệp",
        "reason": "Công ty dịch vụ phát triển kinh doanh",
        "subgroup": "C. Những ngành không liên quan đến F&B",
        "exception_rule": None
    },
    "Recruiter": {
        "group": "Dịch vụ chuyên nghiệp",
        "reason": "Công ty tuyển dụng nhân sự",
        "subgroup": "C. Những ngành không liên quan đến F&B",
        "exception_rule": None
    },
    "Taxi service": {
        "group": "Vận tải",
        "reason": "Dịch vụ taxi đưa đón",
        "subgroup": "C. Những ngành không liên quan đến F&B",
        "exception_rule": None
    },
    "Electric vehicle charging station": {
        "group": "Giao thông & Tiện ích",
        "reason": "Trạm sạc xe điện",
        "subgroup": "C. Những ngành không liên quan đến F&B",
        "exception_rule": None
    },
    "Second hand store": {
        "group": "Bán lẻ",
        "reason": "Cửa hàng đồ cũ / thanh lý",
        "subgroup": "C. Những ngành không liên quan đến F&B",
        "exception_rule": None
    },
    "Wedding venue": {
        "group": "Địa điểm sự kiện",
        "reason": "Trung tâm tiệc cưới sự kiện thuần túy",
        "subgroup": "C. Những ngành không liên quan đến F&B",
        "exception_rule": "Nếu có nhà hàng đón khách ăn uống hàng ngày thì giữ"
    },
    "Event venue": {
        "group": "Địa điểm sự kiện",
        "reason": "Trung tâm tổ chức sự kiện",
        "subgroup": "C. Những ngành không liên quan đến F&B",
        "exception_rule": None
    },
    "Convention center": {
        "group": "Địa điểm sự kiện",
        "reason": "Trung tâm hội nghị triển lãm",
        "subgroup": "C. Những ngành không liên quan đến F&B",
        "exception_rule": None
    },
    "Wedding planner": {
        "group": "Dịch vụ sự kiện",
        "reason": "Đơn vị lên kế hoạch đám cưới",
        "subgroup": "C. Những ngành không liên quan đến F&B",
        "exception_rule": None
    },
    "Event planner": {
        "group": "Dịch vụ sự kiện",
        "reason": "Công ty tổ chức sự kiện",
        "subgroup": "C. Những ngành không liên quan đến F&B",
        "exception_rule": None
    },
    "Training center": {
        "group": "Giáo dục đào tạo",
        "reason": "Trung tâm đào tạo nghề",
        "subgroup": "C. Những ngành không liên quan đến F&B",
        "exception_rule": None
    },
    "Bus stop": {
        "group": "Giao thông công cộng",
        "reason": "Điểm dừng xe buýt",
        "subgroup": "C. Những ngành không liên quan đến F&B",
        "exception_rule": None
    },
    "Tourist attraction": {
        "group": "Du lịch & Thắng cảnh",
        "reason": "Điểm tham quan du lịch",
        "subgroup": "C. Những ngành không liên quan đến F&B",
        "exception_rule": "Nếu là điểm ẩm thực làng nghề (chả cá, bánh cuốn...) thì giữ"
    },
    "Hotel": {
        "group": "Lưu trú",
        "reason": "Khách sạn thuần lưu trú",
        "subgroup": "C. Những ngành không liên quan đến F&B",
        "exception_rule": "Nếu tên là 'Restaurant in Hotel', 'Rooftop Bar', 'Sky Dining' thì giữ"
    },
    "5-star hotel·": {
        "group": "Lưu trú",
        "reason": "Khách sạn 5 sao lưu trú",
        "subgroup": "C. Những ngành không liên quan đến F&B",
        "exception_rule": "Nếu là nhà hàng ẩm thực cao cấp trong khách sạn 5 sao thì giữ"
    },
    "RV park": {
        "group": "Lưu trú & Dã ngoại",
        "reason": "Bãi đỗ xe cắm trại",
        "subgroup": "C. Những ngành không liên quan đến F&B",
        "exception_rule": None
    },
    "Farm": {
        "group": "Nông nghiệp",
        "reason": "Nông trại",
        "subgroup": "C. Những ngành không liên quan đến F&B",
        "exception_rule": "Nếu có mô hình nhà hàng trang trại ẩm thực phục vụ khách thì giữ"
    },
    "Fishing pond": {
        "group": "Giải trí",
        "reason": "Hồ câu cá giải trí",
        "subgroup": "C. Những ngành không liên quan đến F&B",
        "exception_rule": "Nếu có bếp chế biến cá phục vụ ăn uống nhậu tại hồ thì giữ"
    },
    "Barbecue area": {
        "group": "Tiện ích công cộng",
        "reason": "Khu vực bếp nướng công viên ngoài trời",
        "subgroup": "C. Những ngành không liên quan đến F&B",
        "exception_rule": None
    },
    "Religious institution": {
        "group": "Tôn giáo",
        "reason": "Cơ sở tôn giáo",
        "subgroup": "C. Những ngành không liên quan đến F&B",
        "exception_rule": "Nếu là quán cơm chay trong khuôn viên chùa thì giữ"
    },
    "Video karaoke": {
        "group": "Giải trí về đêm",
        "reason": "Quán hát karaoke thuần túy",
        "subgroup": "C. Những ngành không liên quan đến F&B",
        "exception_rule": "Nếu là mô hình Karaoke & Restaurant phục vụ ăn uống thì giữ"
    },
    "Cabaret club": {
        "group": "Giải trí về đêm",
        "reason": "Câu lạc bộ khiêu vũ / biểu diễn đêm",
        "subgroup": "C. Những ngành không liên quan đến F&B",
        "exception_rule": None
    },
    "Night club": {
        "group": "Giải trí về đêm",
        "reason": "Vũ trường, sàn nhảy",
        "subgroup": "C. Những ngành không liên quan đến F&B",
        "exception_rule": "Nếu là Gastro-lounge có phục vụ ăn uống đồ ăn Tây thì giữ"
    },

    # Nhóm D: Rác giao diện Google Maps & Dữ liệu rỗng
    "Add hours": {
        "group": "Rác giao diện Google Maps",
        "reason": "Nút bấm 'Thêm giờ mở cửa' trên giao diện Google Maps bị bóc nhầm",
        "subgroup": "D. Rác giao diện Google Maps",
        "exception_rule": "Cần dựa vào tên địa điểm để cứu nếu tên là nhà hàng F&B"
    },
    "Add a photo": {
        "group": "Rác giao diện Google Maps",
        "reason": "Nút bấm 'Thêm ảnh' trên giao diện Google Maps bị bóc nhầm",
        "subgroup": "D. Rác giao diện Google Maps",
        "exception_rule": "Cần dựa vào tên địa điểm để cứu nếu tên là nhà hàng F&B"
    }
}

# 3. Tạo phân loại toàn bộ 214 CategoryName
category_analysis_list = []
fnb_keep_count = 0
excluded_count = 0

for cat, count in cat_counts.items():
    cat_str = str(cat).strip()
    pct = round((count / total_records) * 100, 2)
    
    if pd.isna(cat) or cat_str.lower() in ['nan', 'none', '']:
        category_analysis_list.append({
            "category_name": "NaN (Thiếu Category)",
            "raw_category": None,
            "count": count,
            "percentage": pct,
            "action": "EXCLUDE (Mặc định Category)",
            "group": "Dữ liệu thiếu / Lỗi trích xuất",
            "is_fnb": False,
            "reason": "Google Maps không hiển thị category hoặc scraper không nhặt được category",
            "context_rule": "Cứu bản ghi nếu Tên địa điểm chứa từ khóa nhà hàng/quán ăn (như 'Nhà hàng', 'Quán lẩu', 'Hải sản')"
        })
        excluded_count += count
    elif cat_str in EXCLUDED_CATEGORIES_MAP:
        info = EXCLUDED_CATEGORIES_MAP[cat_str]
        category_analysis_list.append({
            "category_name": cat_str,
            "raw_category": cat_str,
            "count": count,
            "percentage": pct,
            "action": "EXCLUDE",
            "group": info["group"],
            "is_fnb": False,
            "reason": info["reason"],
            "subgroup": info["subgroup"],
            "context_rule": info.get("exception_rule")
        })
        excluded_count += count
    else:
        # Nhóm F&B phục vụ thực tế (KEEP)
        # Tự động gán nhóm A-H cho từng category
        group_name = "F&B - Nhà hàng ẩm thực"
        sub_group = "A. Nhà hàng theo loại hình"
        cat_lower = cat_str.lower()

        if any(w in cat_lower for w in ["japanese", "korean", "chinese", "thai", "indian", "italian", "french", "american", "mexican", "taiwanese", "spanish", "singaporean", "african", "russian", "laotian", "middle eastern", "halal", "british", "ukrainian", "moroccan", "portuguese", "belgian", "austrian", "vietnamese"]):
            group_name = "F&B - Ẩm thực quốc tế"
            sub_group = "B. Nhà hàng theo quốc gia và nền ẩm thực"
        elif any(w in cat_lower for w in ["seafood", "barbecue", "bbq", "pho", "hot pot", "chicken", "pizza", "rice", "fish", "porridge", "sushi", "ramen", "udon", "dim sum", "dumpling", "steak", "meat", "tofu", "noodle", "crab", "oyster", "yakiniku", "taco", "tapas", "gyudon", "toast", "hamburger", "sundae", "takoyaki"]):
            group_name = "F&B - Chuyên món & Đặc sản"
            sub_group = "C. Nhà hàng theo món ăn"
        elif any(w in cat_lower for w in ["fast food", "takeout", "delivery", "food court", "hawker stall", "diner", "cafeteria", "snack bar", "frituur", "street food", "small plates"]):
            group_name = "F&B - Quán bình dân & Mô hình nhỏ"
            sub_group = "D. Quán ăn bình dân và mô hình nhỏ"
        elif any(w in cat_lower for w in ["coffee", "cafe", "brewpub", "beer garden", "bar", "wine bar", "cocktail bar", "pub", "gastropub", "beer hall", "karaoke bar", "izakaya"]):
            group_name = "F&B - Cafe, Bar & Đồ uống"
            sub_group = "E. Cafe và đồ uống"
        elif any(w in cat_lower for w in ["bakery", "dessert", "ice cream", "sweet", "pancake", "cendol"]):
            group_name = "F&B - Bánh & Tráng miệng"
            sub_group = "F. Bánh và món tráng miệng"
        elif any(w in cat_lower for w in ["vegetarian", "vegan", "raw food", "organic", "health food"]):
            group_name = "F&B - Ẩm thực chay & Thực dưỡng"
            sub_group = "C. Nhà hàng theo món ăn"

        category_analysis_list.append({
            "category_name": cat_str,
            "raw_category": cat_str,
            "count": count,
            "percentage": pct,
            "action": "KEEP",
            "group": group_name,
            "subgroup": sub_group,
            "is_fnb": True,
            "reason": "Mô hình kinh doanh ẩm thực / đồ uống phục vụ khách hàng trực tiếp tại chỗ hoặc mang đi",
            "context_rule": "Thu thập đầy đủ thông tin địa chỉ, menu, số điện thoại"
        })
        fnb_keep_count += count

print(f"[*] Phân loại xong: {len(category_analysis_list)} categories.")
print(f"    - Tổng bản ghi thuộc F&B giữ lại: {fnb_keep_count} ({round(fnb_keep_count/total_records*100, 2)}%)")
print(f"    - Tổng bản ghi bị loại trừ/xem xét: {excluded_count} ({round(excluded_count/total_records*100, 2)}%)")

# Ghi File 2: category_analysis.json
with open("category_analysis.json", "w", encoding="utf-8") as f:
    json.dump({
        "metadata": {
            "source_file": "Nhà hàng Hà Nội Tổng 9000+ dữ liệu.xlsx",
            "total_records": total_records,
            "total_categories": len(category_analysis_list),
            "fnb_keep_records": fnb_keep_count,
            "excluded_records": excluded_count
        },
        "analysis": category_analysis_list
    }, f, ensure_ascii=False, indent=2)
print("[+] Đã tạo file: category_analysis.json")


# 4. Ghi File 3: excluded_categories.json
excluded_summary = {
    "metadata": {
        "description": "Danh sách các CategoryName và loại hình kinh doanh bị LOẠI BỎ khỏi hệ thống thu thập F&B",
        "principles": [
            "LOẠI BỎ triệt để các đơn vị chỉ cung ứng nguyên liệu, sản xuất công nghiệp, phân phối B2B.",
            "LOẠI BỎ các ngành phi F&B (vật tư, thiết bị bếp, lưu trú, sự kiện, giáo dục).",
            "LOẠI BỎ rác giao diện Google Maps (Add hours, Add a photo).",
            "NGOẠI LỆ QUAN TRỌNG: Không loại trừ máy móc dựa trên chữ Bar, Market, Hotel, Butcher shop nếu tên địa điểm chứng minh đó là mô hình ăn uống phục vụ trực tiếp (ví dụ: 'Kong Buffet Lẩu Nướng' gắn nhãn 'Butcher shop' -> VẪN GIỮ)."
        ]
    },
    "groups": {
        "A_cong_ty_cung_ung_b2b": {
            "title": "A. Công ty và đơn vị cung ứng, sản xuất, bán buôn",
            "categories": [item for item in category_analysis_list if item.get("subgroup") == "A. Công ty và đơn vị cung ứng"]
        },
        "B_nha_cung_cap_nguyen_lieu": {
            "title": "B. Nhà cung cấp nguyên liệu, chợ, tiệm thực phẩm thô",
            "categories": [item for item in category_analysis_list if item.get("subgroup") == "B. Nhà cung cấp nguyên liệu"]
        },
        "C_nganh_khong_lien_quan": {
            "title": "C. Những ngành không liên quan đến dịch vụ ăn uống F&B",
            "categories": [item for item in category_analysis_list if item.get("subgroup") == "C. Những ngành không liên quan đến F&B"]
        },
        "D_rac_giao_dien_maps": {
            "title": "D. Rác giao diện Google Maps & Dữ liệu thiếu",
            "categories": [item for item in category_analysis_list if item.get("subgroup") == "D. Rác giao diện Google Maps" or item["raw_category"] is None]
        }
    }
}

with open("excluded_categories.json", "w", encoding="utf-8") as f:
    json.dump(excluded_summary, f, ensure_ascii=False, indent=2)
print("[+] Đã tạo file: excluded_categories.json")


# 5. Xây dựng Bộ Google Maps Search Query Toàn diện (Song ngữ Anh - Việt, Sâu, Ngách)
# Bao phủ tối đa các nhóm A -> H theo yêu cầu đề bài
fnb_categories_queries = [
    # ==================== NHÓM A: NHÀ HÀNG THEO LOẠI HÌNH & PHÂN KHÚC ====================
    {
        "group": "A. Nhà hàng theo loại hình & phân khúc",
        "category": "Nhà hàng ẩm thực tổng hợp (General & Casual Dining)",
        "queries": [
            "nhà hàng Hà Nội", "quán ăn Hà Nội", "nhà hàng ngon Hà Nội",
            "restaurant Hanoi", "best restaurants in Hanoi", "casual dining restaurant Hanoi"
        ]
    },
    {
        "group": "A. Nhà hàng theo loại hình & phân khúc",
        "category": "Nhà hàng gia đình (Family Restaurant)",
        "queries": [
            "nhà hàng gia đình Hà Nội", "quán ăn gia đình Hà Nội", "quán ăn ấm cúng Hà Nội",
            "family restaurant Hanoi", "family friendly restaurant Hanoi"
        ]
    },
    {
        "group": "A. Nhà hàng theo loại hình & phân khúc",
        "category": "Nhà hàng cao cấp & Fine Dining",
        "queries": [
            "nhà hàng cao cấp Hà Nội", "nhà hàng sang trọng Hà Nội", "nhà hàng fine dining Hà Nội",
            "fine dining restaurant Hanoi", "luxury restaurant Hanoi", "michelin restaurant Hanoi"
        ]
    },
    {
        "group": "A. Nhà hàng theo loại hình & phân khúc",
        "category": "Nhà hàng Buffet",
        "queries": [
            "nhà hàng buffet Hà Nội", "buffet nướng lẩu Hà Nội", "buffet hải sản Hà Nội", "buffet chay Hà Nội",
            "buffet restaurant Hanoi", "seafood buffet Hanoi", "hotpot buffet Hanoi"
        ]
    },
    {
        "group": "A. Nhà hàng theo loại hình & phân khúc",
        "category": "Bistro & Quán ăn Âu hiện đại",
        "queries": [
            "bistro Hà Nội", "quán bistro Hà Nội", "bistro restaurant Hanoi", "french bistro Hanoi"
        ]
    },
    {
        "group": "A. Nhà hàng theo loại hình & phân khúc",
        "category": "Ẩm thực kết hợp (Fusion Restaurant)",
        "queries": [
            "nhà hàng fusion Hà Nội", "ẩm thực kết hợp Hà Nội", "asian fusion restaurant Hanoi", "fusion dining Hanoi"
        ]
    },
    {
        "group": "A. Nhà hàng theo loại hình & phân khúc",
        "category": "Bữa sáng & Brunch (Breakfast & Brunch)",
        "queries": [
            "quán ăn sáng Hà Nội", "ăn sáng ngon Hà Nội", "quán brunch Hà Nội",
            "breakfast restaurant Hanoi", "brunch restaurant Hanoi", "all day breakfast Hanoi"
        ]
    },

    # ==================== NHÓM B: NHÀ HÀNG THEO QUỐC GIA & NỀN ẨM THỰC ====================
    {
        "group": "B. Nhà hàng theo quốc gia & nền ẩm thực",
        "category": "Ẩm thực Việt Nam (Vietnamese Restaurant)",
        "queries": [
            "nhà hàng Việt Nam Hà Nội", "quán ăn Việt Nam Hà Nội", "ẩm thực truyền thống Hà Nội", "cơm quê Hà Nội",
            "vietnamese restaurant Hanoi", "authentic vietnamese food Hanoi", "traditional vietnamese restaurant Hanoi"
        ]
    },
    {
        "group": "B. Nhà hàng theo quốc gia & nền ẩm thực",
        "category": "Ẩm thực Nhật Bản (Japanese Restaurant)",
        "queries": [
            "nhà hàng Nhật Bản Hà Nội", "quán ăn Nhật Hà Nội", "japanese restaurant Hanoi",
            "authentic japanese restaurant Hanoi", "izakaya Hanoi", "quán nhậu Nhật Bản Hà Nội"
        ]
    },
    {
        "group": "B. Nhà hàng theo quốc gia & nền ẩm thực",
        "category": "Ẩm thực Hàn Quốc (Korean Restaurant)",
        "queries": [
            "nhà hàng Hàn Quốc Hà Nội", "quán ăn Hàn Quốc Hà Nội", "korean restaurant Hanoi",
            "korean bbq restaurant Hanoi", "quán nướng Hàn Quốc Hà Nội", "thịt nướng Hàn Quốc Hà Nội"
        ]
    },
    {
        "group": "B. Nhà hàng theo quốc gia & nền ẩm thực",
        "category": "Ẩm thực Trung Hoa (Chinese Restaurant)",
        "queries": [
            "nhà hàng Trung Hoa Hà Nội", "nhà hàng Trung Quốc Hà Nội", "nhà hàng Quảng Đông Hà Nội", "ẩm thực Tứ Xuyên Hà Nội",
            "chinese restaurant Hanoi", "cantonese restaurant Hanoi", "sichuan restaurant Hanoi"
        ]
    },
    {
        "group": "B. Nhà hàng theo quốc gia & nền ẩm thực",
        "category": "Ẩm thực Thái Lan (Thai Restaurant)",
        "queries": [
            "nhà hàng Thái Lan Hà Nội", "quán ăn Thái Hà Nội", "thai restaurant Hanoi", "lẩu Thái Hà Nội", "thai street food Hanoi"
        ]
    },
    {
        "group": "B. Nhà hàng theo quốc gia & nền ẩm thực",
        "category": "Ẩm thực Ấn Độ & Trung Đông (Indian & Middle Eastern)",
        "queries": [
            "nhà hàng Ấn Độ Hà Nội", "indian restaurant Hanoi", "halal restaurant Hanoi", "nhà hàng hồi giáo Halal Hà Nội",
            "middle eastern restaurant Hanoi", "lebanese restaurant Hanoi"
        ]
    },
    {
        "group": "B. Nhà hàng theo quốc gia & nền ẩm thực",
        "category": "Ẩm thực Ý (Italian Restaurant)",
        "queries": [
            "nhà hàng Ý Hà Nội", "quán ăn Ý Hà Nội", "italian restaurant Hanoi", "pizza pasta Hanoi", "authentic italian restaurant Hanoi"
        ]
    },
    {
        "group": "B. Nhà hàng theo quốc gia & nền ẩm thực",
        "category": "Ẩm thực Pháp & Châu Âu (French & European Restaurant)",
        "queries": [
            "nhà hàng Pháp Hà Nội", "quán ăn Pháp Hà Nội", "french restaurant Hanoi",
            "european restaurant Hanoi", "nhà hàng Châu Âu Hà Nội", "western restaurant Hanoi"
        ]
    },
    {
        "group": "B. Nhà hàng theo quốc gia & nền ẩm thực",
        "category": "Ẩm thực Mỹ & Mexico (American & Mexican)",
        "queries": [
            "nhà hàng Mỹ Hà Nội", "american restaurant Hanoi", "steakhouse Hanoi",
            "nhà hàng Mexico Hà Nội", "mexican restaurant Hanoi", "taco restaurant Hanoi"
        ]
    },
    {
        "group": "B. Nhà hàng theo quốc gia & nền ẩm thực",
        "category": "Ẩm thực Đài Loan & Singapore (Taiwanese & Singaporean)",
        "queries": [
            "nhà hàng Đài Loan Hà Nội", "taiwanese restaurant Hanoi", "nhà hàng Singapore Hà Nội", "singaporean restaurant Hanoi"
        ]
    },

    # ==================== NHÓM C: NHÀ HÀNG THEO MÓN ĂN & NGUYÊN LIỆU ĐẶC SẢN ====================
    {
        "group": "C. Nhà hàng theo món ăn & nguyên liệu đặc sản",
        "category": "Nhà hàng Lẩu (Hot Pot Restaurant)",
        "queries": [
            "quán lẩu Hà Nội", "nhà hàng lẩu Hà Nội", "hot pot restaurant Hanoi",
            "lẩu bò Hà Nội", "lẩu gà lá é Hà Nội", "lẩu ếch măng cay Hà Nội", "lẩu hải sản Hà Nội", "lẩu riêu cua bắp bò Hà Nội"
        ]
    },
    {
        "group": "C. Nhà hàng theo món ăn & nguyên liệu đặc sản",
        "category": "Nhà hàng Nướng & BBQ (Barbecue & Grill)",
        "queries": [
            "quán nướng Hà Nội", "nhà hàng nướng Hà Nội", "barbecue restaurant Hanoi",
            "bbq restaurant Hanoi", "nướng ngói Hà Nội", "nướng chảo gang Hà Nội", "yakiniku restaurant Hanoi"
        ]
    },
    {
        "group": "C. Nhà hàng theo món ăn & nguyên liệu đặc sản",
        "category": "Nhà hàng Hải sản (Seafood Restaurant)",
        "queries": [
            "nhà hàng hải sản Hà Nội", "quán hải sản Hà Nội", "quán ốc Hà Nội", "hải sản tươi sống quán ăn Hà Nội",
            "seafood restaurant Hanoi", "crab house Hanoi", "oyster bar Hanoi"
        ]
    },
    {
        "group": "C. Nhà hàng theo món ăn & nguyên liệu đặc sản",
        "category": "Phở Hà Nội (Pho Restaurant)",
        "queries": [
            "quán phở Hà Nội", "phở bò Hà Nội", "phở gà Hà Nội", "phở cuốn Hà Nội", "phở gia truyền Hà Nội",
            "pho restaurant Hanoi", "best pho in Hanoi", "vietnamese noodle soup Hanoi"
        ]
    },
    {
        "group": "C. Nhà hàng theo món ăn & nguyên liệu đặc sản",
        "category": "Các món Bún & Mì (Bun & Noodle Shop)",
        "queries": [
            "bún chả Hà Nội", "bún đậu mắm tôm Hà Nội", "bún riêu cua Hà Nội", "bún cá cay Hà Nội", "bún bò Huế Hà Nội",
            "bún thang Hà Nội", "mì vằn thắn Hà Nội", "miến lươn Hà Nội", "noodle shop Hanoi"
        ]
    },
    {
        "group": "C. Nhà hàng theo món ăn & nguyên liệu đặc sản",
        "category": "Cơm Việt & Cơm Niêu (Rice Restaurant)",
        "queries": [
            "quán cơm niêu Hà Nội", "cơm tấm Hà Nội", "cơm gà Hội An Hà Nội", "cơm văn phòng Hà Nội", "cơm gia đình Hà Nội",
            "rice restaurant Hanoi", "claypot rice Hanoi"
        ]
    },
    {
        "group": "C. Nhà hàng theo món ăn & nguyên liệu đặc sản",
        "category": "Bít tết & Steak (Steakhouse)",
        "queries": [
            "quán steak Hà Nội", "bít tết Hà Nội", "nhà hàng bít tết Hà Nội", "steakhouse Hanoi", "beefsteak restaurant Hanoi"
        ]
    },
    {
        "group": "C. Nhà hàng theo món ăn & nguyên liệu đặc sản",
        "category": "Sushi & Sashimi (Sushi Restaurant)",
        "queries": [
            "quán sushi Hà Nội", "nhà hàng sushi Hà Nội", "sashimi tươi sống Hà Nội", "sushi restaurant Hanoi", "sushi bar Hanoi"
        ]
    },
    {
        "group": "C. Nhà hàng theo món ăn & nguyên liệu đặc sản",
        "category": "Ramen & Udon (Japanese Noodles)",
        "queries": [
            "quán mì ramen Hà Nội", "mì udon Hà Nội", "ramen restaurant Hanoi", "udon noodle restaurant Hanoi"
        ]
    },
    {
        "group": "C. Nhà hàng theo món ăn & nguyên liệu đặc sản",
        "category": "Dim Sum & Sủi cảo (Dim Sum & Dumplings)",
        "queries": [
            "quán dimsum Hà Nội", "nhà hàng dim sum Hà Nội", "sủi cảo Hà Nội", "dim sum restaurant Hanoi", "dumpling restaurant Hanoi"
        ]
    },
    {
        "group": "C. Nhà hàng theo món ăn & nguyên liệu đặc sản",
        "category": "Pizza & Burger (Fast Casual Western)",
        "queries": [
            "quán pizza Hà Nội", "pizza restaurant Hanoi", "tiệm hamburger Hà Nội", "burger restaurant Hanoi"
        ]
    },
    {
        "group": "C. Nhà hàng theo món ăn & nguyên liệu đặc sản",
        "category": "Ẩm thực Chay (Vegetarian & Vegan Restaurant)",
        "queries": [
            "quán cơm chay Hà Nội", "nhà hàng chay Hà Nội", "buffet chay Hà Nội", "lẩu chay Hà Nội",
            "vegetarian restaurant Hanoi", "vegan restaurant Hanoi"
        ]
    },
    {
        "group": "C. Nhà hàng theo món ăn & nguyên liệu đặc sản",
        "category": "Món Gà, Vịt, Ngỗng & Bồ câu (Poultry Restaurant)",
        "queries": [
            "quán gà tươi Hà Nội", "gà nướng lu Hà Nội", "gà rán Hà Nội", "quán vịt quay Hà Nội", "vịt nướng Hà Nội", "lẩu vịt om sấu Hà Nội",
            "chicken restaurant Hanoi", "fried chicken Hanoi", "roast duck restaurant Hanoi"
        ]
    },
    {
        "group": "C. Nhà hàng theo món ăn & nguyên liệu đặc sản",
        "category": "Đặc sản Bò tơ, Dê núi, Lợn mán",
        "queries": [
            "bò tơ Hà Nội", "quán lẩu bò Hà Nội", "nhà hàng dê núi Hà Nội", "thịt dê Ninh Bình Hà Nội", "thịt lợn mán mẹt Hà Nội",
            "goat meat restaurant Hanoi", "beef restaurant Hanoi"
        ]
    },
    {
        "group": "C. Nhà hàng theo món ăn & nguyên liệu đặc sản",
        "category": "Cháo dinh dưỡng & Cháo đặc sản (Porridge Restaurant)",
        "queries": [
            "quán cháo Hà Nội", "cháo sườn Hà Nội", "cháo ếch Singapore Hà Nội", "cháo lòng Hà Nội", "porridge restaurant Hanoi"
        ]
    },

    # ==================== NHÓM D: QUÁN ĂN BÌNH DÂN & MÔ HÌNH NHỎ ====================
    {
        "group": "D. Quán ăn bình dân & mô hình nhỏ",
        "category": "Ẩm thực đường phố (Street Food & Food Court)",
        "queries": [
            "quán ăn đường phố Hà Nội", "street food Hanoi", "khu ẩm thực Hà Nội", "food court Hanoi", "chợ ẩm thực đêm Hà Nội"
        ]
    },
    {
        "group": "D. Quán ăn bình dân & mô hình nhỏ",
        "category": "Cơm bình dân & Cơm văn phòng (Local Diner)",
        "queries": [
            "quán cơm bình dân Hà Nội", "cơm văn phòng giao tận nơi Hà Nội", "quán ăn bình dân ngon Hà Nội", "local eatery Hanoi"
        ]
    },
    {
        "group": "D. Quán ăn bình dân & mô hình nhỏ",
        "category": "Bánh mì & Đồ ăn nhanh đường phố",
        "queries": [
            "tiệm bánh mì Hà Nội", "bánh mì chảo Hà Nội", "bánh mì pate Hà Nội", "sandwich shop Hanoi", "vietnamese banh mi Hanoi"
        ]
    },
    {
        "group": "D. Quán ăn bình dân & mô hình nhỏ",
        "category": "Đồ ăn vặt & Đồ mang đi (Snack Bar & Takeaway)",
        "queries": [
            "quán ăn vặt Hà Nội", "tiệm ăn vặt học sinh Hà Nội", "snack bar Hanoi", "takeaway restaurant Hanoi", "delivery restaurant Hanoi"
        ]
    },

    # ==================== NHÓM E: CAFE VÀ ĐỒ UỐNG ====================
    {
        "group": "E. Cafe và đồ uống",
        "category": "Cà phê & Specialty Coffee (Coffee Shop & Roastery)",
        "queries": [
            "quán cafe Hà Nội", "quán cà phê đẹp Hà Nội", "cà phê trứng Hà Nội", "specialty coffee Hanoi",
            "coffee shop Hanoi", "coffee roastery Hanoi", "cafe làm việc Hà Nội"
        ]
    },
    {
        "group": "E. Cafe và đồ uống",
        "category": "Trà sữa, Trà chanh & Trà thảo mộc (Tea House & Bubble Tea)",
        "queries": [
            "quán trà sữa Hà Nội", "tiệm trà chanh Hà Nội", "quán trà đạo Hà Nội", "tiệm trà thảo mộc Hà Nội",
            "milk tea shop Hanoi", "bubble tea shop Hanoi", "tea house Hanoi"
        ]
    },
    {
        "group": "E. Cafe và đồ uống",
        "category": "Nước ép & Sinh tố tươi (Juice & Smoothie Bar)",
        "queries": [
            "quán nước ép sinh tố Hà Nội", "quán nước mía Hà Nội", "fresh juice bar Hanoi", "smoothie shop Hanoi"
        ]
    },
    {
        "group": "E. Cafe và đồ uống",
        "category": "Bia hơi, Quán nhậu & Beer Garden (Beer Bar & Pub)",
        "queries": [
            "quán bia hơi Hà Nội", "bia thủ công Hà Nội", "quán bia tươi Hà Nội", "beer garden Hanoi",
            "craft beer bar Hanoi", "brewpub Hanoi", "quán nhậu lai rai Hà Nội", "pub Hà Nội"
        ]
    },
    {
        "group": "E. Cafe và đồ uống",
        "category": "Quán rượu, Cocktail Bar & Lounge (Wine & Cocktail Bar)",
        "queries": [
            "cocktail bar Hanoi", "wine bar Hanoi", "quán bar nhẹ nhàng Hà Nội", "rooftop bar Hanoi", "speakeasy bar Hanoi", "lounge bar Hanoi"
        ]
    },

    # ==================== NHÓM F: BÁNH VÀ MÓN TRÁNG MIỆNG ====================
    {
        "group": "F. Bánh và món tráng miệng",
        "category": "Tiệm bánh ngọt & Bánh sinh nhật (Bakery & Cake Shop)",
        "queries": [
            "tiệm bánh kem Hà Nội", "tiệm bánh ngọt Hà Nội", "bakery Hanoi", "pastry shop Hanoi", "cake shop Hanoi"
        ]
    },
    {
        "group": "F. Bánh và món tráng miệng",
        "category": "Quán Chè & Tào phớ truyền thống (Sweet Soup & Tofu Pudding)",
        "queries": [
            "quán chè ngon Hà Nội", "chè sầu riêng Hà Nội", "chè bưởi Hà Nội", "tào phớ Hà Nội", "dessert shop Hanoi"
        ]
    },
    {
        "group": "F. Bánh và món tráng miệng",
        "category": "Quán Kem & Gelato (Ice Cream & Gelato Shop)",
        "queries": [
            "tiệm kem ngon Hà Nội", "quán kem tươi Hà Nội", "gelato shop Hanoi", "ice cream shop Hanoi"
        ]
    },
    {
        "group": "F. Bánh và món tráng miệng",
        "category": "Bánh nướng & Đồ ăn vặt ngọt (Waffle, Donut, Pancake)",
        "queries": [
            "tiệm bánh donut Hà Nội", "waffle shop Hanoi", "tiệm bánh crepe Hà Nội"
        ]
    },

    # ==================== NHÓM G: ĐỊA ĐIỂM ĂN UỐNG CHUYÊN BIỆT & BẢN ĐỊA ====================
    {
        "group": "G. Địa điểm ăn uống chuyên biệt & bản địa",
        "category": "Quán Ốc & Nhuyễn thể (Snail & Shellfish Eatery)",
        "queries": [
            "quán ốc luộc Hà Nội", "quán ốc hương sốt trứng muối Hà Nội", "hải sản ốc bình dân Hà Nội", "snail restaurant Hanoi"
        ]
    },
    {
        "group": "G. Địa điểm ăn uống chuyên biệt & bản địa",
        "category": "Chả cá Lã Vọng & Món Cá sông (Fish Restaurant)",
        "queries": [
            "quán chả cá Lã Vọng Hà Nội", "chả cá lăng Hà Nội", "quán cá lăng sông Đà Hà Nội", "fish restaurant Hanoi"
        ]
    },
    {
        "group": "G. Địa điểm ăn uống chuyên biệt & bản địa",
        "category": "Bánh cuốn & Món cuốn Việt Nam (Steamed Rice Rolls)",
        "queries": [
            "quán bánh cuốn nóng Hà Nội", "bánh cuốn Thanh Trì Hà Nội", "quán bánh xèo nem lụi Hà Nội"
        ]
    },
    {
        "group": "G. Địa điểm ăn uống chuyên biệt & bản địa",
        "category": "Món Nhậu & Lòng dồi đặc sản (Offal & Izakaya Style)",
        "queries": [
            "quán lòng bò nướng Hà Nội", "quán lòng lợn tiết canh Hà Nội", "lẩu cháo lòng Hà Nội", "quán nhậu đêm Hà Nội"
        ]
    },

    # ==================== NHÓM H: CÁC MÔ HÌNH F&B NGÁCH & KẾT HỢP ====================
    {
        "group": "H. Các mô hình F&B ngách & kết hợp",
        "category": "Rooftop Dining & Sky Bar",
        "queries": [
            "nhà hàng rooftop Hà Nội", "rooftop restaurant Hanoi", "sky dining restaurant Hanoi"
        ]
    },
    {
        "group": "H. Các mô hình F&B ngách & kết hợp",
        "category": "Cafe thú cưng & Board Game Cafe",
        "queries": [
            "cafe mèo Hà Nội", "pet cafe Hanoi", "board game cafe Hanoi"
        ]
    },
    {
        "group": "H. Các mô hình F&B ngách & kết hợp",
        "category": "Bếp ăn trên mây & Giao hàng nhanh (Cloud Kitchen & Delivery)",
        "queries": [
            "bếp ăn online Hà Nội", "cloud kitchen Hanoi", "đặt đồ ăn đêm Hà Nội"
        ]
    }
]

# Đếm tổng số query
total_search_queries = sum(len(c["queries"]) for c in fnb_categories_queries)

# Ghi File 1: fnb_search_queries.json
fnb_queries_json_data = {
    "metadata": {
        "source_file": "Nhà hàng Hà Nội Tổng 9000+ dữ liệu.xlsx",
        "total_categories": len(fnb_categories_queries),
        "total_queries": total_search_queries,
        "description": "Bộ từ khóa tìm kiếm Google Maps bao phủ toàn diện 100% ngành F&B (Nhà hàng, Quán ăn, Cafe, Bar, Tráng miệng, Mô hình ngách)",
        "languages": ["vi", "en"]
    },
    "categories": fnb_categories_queries
}

with open("fnb_search_queries.json", "w", encoding="utf-8") as f:
    json.dump(fnb_queries_json_data, f, ensure_ascii=False, indent=2)
print(f"[+] Đã tạo file: fnb_search_queries.json với {total_search_queries} queries trong {len(fnb_categories_queries)} nhóm danh mục.")


# 6. Ghi File 4: fnb_query_coverage.json (Báo cáo độ bao phủ & Đánh giá rủi ro)
coverage_report = {
    "metadata": {
        "source_dataset": "Nhà hàng Hà Nội Tổng 9000+ dữ liệu.xlsx",
        "total_records_analyzed": total_records,
        "unique_categories_found": len(cat_counts),
        "total_fnb_groups_defined": 8,
        "total_fnb_subcategories": len(fnb_categories_queries),
        "total_search_queries_generated": total_search_queries
    },
    "group_breakdown": {
        "group_A_loai_hinh_phan_khuc": {
            "title": "A. Nhà hàng theo loại hình & phân khúc",
            "subcategories_count": 7,
            "queries_count": sum(len(c["queries"]) for c in fnb_categories_queries if c["group"].startswith("A"))
        },
        "group_B_quoc_gia_am_thuc": {
            "title": "B. Nhà hàng theo quốc gia & nền ẩm thực",
            "subcategories_count": 10,
            "queries_count": sum(len(c["queries"]) for c in fnb_categories_queries if c["group"].startswith("B"))
        },
        "group_C_mon_an_dac_san": {
            "title": "C. Nhà hàng theo món ăn & nguyên liệu đặc sản",
            "subcategories_count": 15,
            "queries_count": sum(len(c["queries"]) for c in fnb_categories_queries if c["group"].startswith("C"))
        },
        "group_D_binh_dan_mo_hinh_nho": {
            "title": "D. Quán ăn bình dân & mô hình nhỏ",
            "subcategories_count": 4,
            "queries_count": sum(len(c["queries"]) for c in fnb_categories_queries if c["group"].startswith("D"))
        },
        "group_E_cafe_do_uong": {
            "title": "E. Cafe và đồ uống",
            "subcategories_count": 5,
            "queries_count": sum(len(c["queries"]) for c in fnb_categories_queries if c["group"].startswith("E"))
        },
        "group_F_banh_trang_mieng": {
            "title": "F. Bánh và món tráng miệng",
            "subcategories_count": 4,
            "queries_count": sum(len(c["queries"]) for c in fnb_categories_queries if c["group"].startswith("F"))
        },
        "group_G_chuyen_biet_ban_dia": {
            "title": "G. Địa điểm ăn uống chuyên biệt & bản địa",
            "subcategories_count": 4,
            "queries_count": sum(len(c["queries"]) for c in fnb_categories_queries if c["group"].startswith("G"))
        },
        "group_H_ngach_va_ket_hop": {
            "title": "H. Các mô hình F&B ngách & kết hợp",
            "subcategories_count": 3,
            "queries_count": sum(len(c["queries"]) for c in fnb_categories_queries if c["group"].startswith("H"))
        }
    },
    "popular_vs_niche_analysis": {
        "popular_types": [
            "Restaurant", "Vietnamese restaurant", "Seafood restaurant", "Hot pot restaurant",
            "Barbecue restaurant", "Pho restaurant", "Coffee shop", "Buffet restaurant"
        ],
        "niche_indigenous_types_covered": [
            "Quán ốc / hải sản vỉa hè", "Chả cá lăng / Chả cá Lã Vọng", "Bún đậu mắm tôm",
            "Bún chả Hà Nội", "Bánh cuốn nóng", "Cơm niêu gia đình", "Lẩu ếch măng cay",
            "Gà nướng lu / Gà đồi", "Bò tơ / Bò nướng tảng", "Dê núi Ninh Bình", "Vịt quay / Lẩu vịt om sấu",
            "Bia hơi Hà Nội", "Trà chanh vỉa hè", "Tào phớ / Chè truyền thống", "Izakaya / Quán nhậu Nhật Bản",
            "Rooftop bar & dining", "Speakeasy cocktail bar"
        ]
    },
    "risk_assessment_and_mitigation": {
        "high_risk_queries": [
            {
                "query_pattern": "hải sản [khu vực]",
                "risk": "Dễ trả về 'vựa hải sản', 'chợ đầu mối hải sản', 'kho sỉ hải sản đông lạnh'",
                "mitigation": "Bắt buộc gắn kèm các từ định vị loại hình ăn uống: 'nhà hàng hải sản', 'quán hải sản', 'buffet hải sản', 'hải sản tươi sống quán ăn'"
            },
            {
                "query_pattern": "thịt bò / thịt dê [khu vực]",
                "risk": "Dễ trả về lò mổ, quầy thịt tươi sống tại chợ",
                "mitigation": "Dùng 'quán lẩu bò', 'bò tơ quán', 'bít tết', 'nhà hàng dê núi'"
            },
            {
                "query_pattern": "bánh ngọt / bánh mì [khu vực]",
                "risk": "Dễ trả về xưởng sản xuất bánh công nghiệp B2B",
                "mitigation": "Dùng 'tiệm bánh kem', 'quán bánh ngọt', 'tiệm bánh mì', 'bakery'"
            },
            {
                "query_pattern": "cafe / cà phê [khu vực]",
                "risk": "Dễ trả về công ty chế biến hạt cà phê xuất khẩu hoặc đại lý bán hạt",
                "mitigation": "Dùng 'quán cafe', 'quán cà phê đẹp', 'coffee shop', 'cafe không gian đẹp'"
            }
        ],
        "filter_logic_enhancement_for_scraper": [
            "Kiểm tra blacklist từ khóa cấm ở Bước 1 qua URL (extract_title_from_url) và Bước 2 (Category & Title)",
            "Chặn ngay các từ khóa: 'wholesaler', 'supplier', 'manufacturer', 'công ty', 'cty', 'vật liệu', 'nội thất'",
            "Không loại bỏ mù quáng từ 'butcher shop' hoặc 'market' nếu tên địa điểm có chứa các từ khóa ẩm thực mạnh như 'buffet', 'lẩu', 'nướng', 'nhà hàng'"
        ]
    }
}

with open("fnb_query_coverage.json", "w", encoding="utf-8") as f:
    json.dump(coverage_report, f, ensure_ascii=False, indent=2)
print("[+] Đã tạo file: fnb_query_coverage.json")

print("\n" + "=" * 60)
print("✅ HOÀN TẤT TẠO TOÀN BỘ 4 FILE JSON PHÂN TÍCH VÀ BỘ QUERY F&B!")
print("=" * 60)
