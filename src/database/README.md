# Module Database

Module nạp dữ liệu tên đường, phường/xã và tỉnh/thành phố, sau đó xây Compressed Word Trie để Searching tra cứu tên chuẩn. Index được xây một lần khi khởi động và dùng lại cho các địa chỉ tiếp theo.

Module viết bằng Python thuần, chỉ sử dụng thư viện chuẩn, không phụ thuộc thư viện bên ngoài.

## Flow chart

```text
street.csv, ward.csv, province.csv
                ↓
    Đọc tên chuẩn, loại bản ghi trùng
                ↓
    Chuẩn hóa khóa tra cứu
                ↓
    Xây Trie riêng cho từng loại
                ↓
    Nén các nhánh một con không kết thúc tên
                ↓
           AddressIndex
                ↓
    Searching gọi exact_lookup
                ↓
    Có kết quả → trả các tên chuẩn
    Không có   → trả tuple rỗng ()
                ↓
    Searching có thể lấy entries để tìm gần đúng
```

## Hàm cần gọi

```python
from pathlib import Path
from src.database import build_index

index = build_index(Path("data"))

matches = index.exact_lookup("street", "Gia Thượng")
# ("Gia Thượng",)

entries = index.entries("street")
# Tuple các DatabaseEntry(canonical, category, normalized)
```

- `build_index(database_dir)`: nhận đường dẫn thư mục dữ liệu, trả về `AddressIndex`. Chỉ gọi một lần khi khởi động.
- `exact_lookup(field, text)`: nhận loại `street`, `ward` hoặc `province` và chuỗi cần tra; trả tuple tên chuẩn, không tìm thấy trả `()`.
- `entries(category)`: trả tuple entry đã nạp của loại tương ứng để Searching tìm gần đúng. Không cần duyệt lại Trie.

## Input

Thư mục dữ liệu cần đủ ba file UTF-8: `street.csv`, `ward.csv`, `province.csv`. Mỗi file có đúng một cột `canonical`.

Ví dụ `street.csv`:

```csv
canonical
Gia Thượng
Nguyễn Trãi
3/2
```

Theo quy ước Searching, dữ liệu cần chứa tên có dấu và không có tiền tố hành chính. Loader giữ nguyên tên trong file, không tự xóa tiền tố. File chỉ có header được xem là loại dữ liệu rỗng.

## Output

Kết quả exact lookup là tuple chứa tên chuẩn lấy nguyên từ database:

```python
index.exact_lookup("street", "gia thượng")
# ("Gia Thượng",)

index.exact_lookup("street", "Gia Thuong")
# ("Gia Thượng",)
```

Module tạo khóa không dấu cho cả dữ liệu và chuỗi tra cứu: chuẩn hóa chữ hoa/thường, chuyển `đ` thành `d`, tách Unicode NFD rồi bỏ dấu và gộp khoảng trắng. Dấu câu được giữ nguyên. `canonical` vẫn giữ nguyên tên có dấu; ví dụ `Nguyễn Thị Định` có `normalized` là `nguyen thi dinh`.

Nếu nhiều tên chuẩn có cùng khóa không dấu, kết quả giữ đủ các tên đó. Ví dụ `Nguyễn Thị Định` và `Nguyễn Thị Đinh` cùng khớp `nguyen thi dinh`; Searching quyết định chọn tên nào.

## Risk assessments

- Tiền tố và số nhà phải được xử lý trước khi tra cứu, đồng thời giữ các tên đường dạng số như `3/2`.
- Nếu CSV còn tiền tố, tên trả về cũng còn tiền tố; cần chuẩn bị dữ liệu đúng quy ước Searching.
