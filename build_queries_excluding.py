import json
import os
import sys
import importlib.util

"""
Tạo file danh sách query, LOẠI TRỪ các khu vực đã có sẵn dữ liệu từ nguồn khác
(vd đã quét bằng Apify), để không tốn thời gian quét lại khu vực đó.

Cách dùng:
    python build_queries_excluding.py "Hoàn Kiếm,Cửa Nam,Ba Đình" queries_remaining.json

Tham số 1: danh sách khu vực muốn LOẠI TRỪ, cách nhau bởi dấu phẩy (đúng chính tả
           như trong map_scraper_hanoi_spa.py, có dấu tiếng Việt đầy đủ).
Tham số 2 (tùy chọn): tên file query xuất ra (mặc định: queries_remaining.json)
"""

DEFAULT_OUTPUT = "queries_remaining.json"


def load_build_full_query_list():
    script_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "map_scraper_hanoi_spa.py")
    if not os.path.exists(script_path):
        print("[!] Không tìm thấy map_scraper_hanoi_spa.py cùng thư mục.")
        sys.exit(1)
    spec = importlib.util.spec_from_file_location("mapscraper_mod", script_path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.build_full_query_list


def main():
    if len(sys.argv) < 2:
        print("Cách dùng: python build_queries_excluding.py \"Khu vực 1,Khu vực 2\" [ten_file_output.json]")
        sys.exit(1)

    exclude_areas = [a.strip() for a in sys.argv[1].split(",") if a.strip()]
    output_file = sys.argv[2] if len(sys.argv) > 2 else DEFAULT_OUTPUT

    build_full_query_list = load_build_full_query_list()
    queries = build_full_query_list(exclude_areas=exclude_areas)

    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(queries, f, ensure_ascii=False, indent=2)

    print(f"[*] Đã loại trừ {len(exclude_areas)} khu vực: {', '.join(exclude_areas)}")
    print(f"[+] Còn lại {len(queries)} query, đã lưu vào '{output_file}'.")
    print()
    print("[*] Chạy tiếp bằng lệnh:")
    print(f"    python map_scraper_hanoi_spa.py data.json {output_file} \"\" 10000")
    print("    (ghi thẳng vào data.json, tự chống trùng với 738 tiệm đã có)")


if __name__ == "__main__":
    main()
