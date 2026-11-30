# Development Address Dictionary (`data/`)

Thư mục này chứa **bộ từ điển địa danh phát triển (development reference dataset)** theo đúng quy ước đầu ra chuẩn: các giá trị `province`, `ward`, `street` là **tên chuẩn có dấu, không kèm tiền tố hành chính** (`Tỉnh`, `Thành phố`, `Phường`, `Xã`, `Đường`, `Phố`, `Ngõ`, `Hẻm`, `Ngách`...).

> **Lưu ý theo `contract.md`:** Không hard-code dữ liệu này vào thuật toán và không giả định có quan hệ phân cấp `street -> ward -> province`. Khi giảng viên cung cấp file chính thức, toàn bộ giá trị đầu ra chuẩn sẽ lấy trực tiếp từ dữ liệu mới được nạp.

## Cấu trúc các file hiện có

| File | Mục đích | Định dạng |
| --- | --- | --- |
| `province.csv`, `ward.csv`, `street.csv` | Bộ CSV chuẩn 1 cột `canonical` (64 tỉnh cũ+mới, 370 phường/xã, 248 đường) tương thích trực tiếp với `src/database/loader.py` (`build_index`) | UTF-8 CSV, header `canonical` |
| `provinces.txt`, `wards.txt`, `streets.txt` | Bản text thuần 1 tên/dòng tương ứng để đọc nhanh hoặc kiểm thử | UTF-8 plain text |
| `prefixes.json` | Quy tắc tiền tố hành chính (`Thành phố`, `Tỉnh`, `Phường`, `Xã`, `Đường`, `Phố`), tiền tố ngõ/hẻm/ngách và viết tắt | JSON |
| `aliases.json` | Bảng alias/viết tắt phổ biến (`HCM`, `TPHCM`, `BRVT`, `TTH`, `CMT8`, `QL1A`, `3 thang 2`...) | JSON ánh xạ `canonical -> [aliases]` |
