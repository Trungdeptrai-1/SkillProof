# SkillProof — Hướng dẫn Demo TCP Client–Server

> **Nhánh:** `feature/tcp-client-server-20261204`  
> **Ngày:** 2026-12-07  
> **Phiên bản giao thức:** TCP Socket + JSON 4-byte framing (không dùng HTTP)

---

## ⚡ MỚI: Demo ngay trong giao diện SkillProof chính

Ngoài `demo_tcp_client.py` chạy độc lập, **TCP Demo đã được tích hợp vào ứng dụng chính**:

1. `py -3.13 main.py` → đăng nhập (candidate/company)
2. Sidebar trái → nút **🔌 TCP Client Demo** (màu xanh, cuối menu)
3. Màn hình TCP Demo mở ra ngay trong ứng dụng — đầy đủ 6 tab, cùng chức năng
4. **Session TCP hoàn toàn độc lập** với session Desktop — không xung đột
5. Nút **← Quay lại Dashboard** để trở về chế độ Desktop cũ

---

## 1. Tổng quan hệ thống

SkillProof là ứng dụng Desktop Windows viết bằng Python 3.13 + PySide6 + SQLite.

### Hai phân hệ chạy trong demo này

| Phân hệ | Mô tả | Tiến trình |
|---|---|---|
| **TCP Server** | Nhận kết nối, xác thực, truy vấn SQLite | Tiến trình 1 (Terminal A) |
| **TCP Client GUI** | Giao diện PySide6 gửi/nhận TCP frames | Tiến trình 2 (Terminal B) |

**Phần Desktop cũ** (`python main.py`) vẫn hoạt động độc lập — không bị ảnh hưởng.

---

## 2. Chuẩn bị một lần duy nhất

```powershell
# 1. Seed dữ liệu demo vào skillproof.db
cd D:\SkillProof_Integration_Final
py -3.13 scripts/seed_tcp_demo.py
```

Tạo:
- **Ứng viên demo:** `tcp_candidate@demo.test` / `SkillProof2026!`
- **Doanh nghiệp demo:** `tcp_company@demo.test` / `SkillProof2026!`
- **3 tin tuyển dụng** trạng thái `published`

> Idempotent — chạy lại không lỗi, không tạo bản ghi trùng.

---

## 3. Reset demo trước mỗi lần trình diễn lại

```powershell
py -3.13 scripts/reset_tcp_demo.py
```

Chỉ xóa đơn ứng tuyển của `tcp_candidate@demo.test`.  
Không xóa tài khoản, tin tuyển dụng hay dữ liệu người dùng khác.

---

## 4. Lệnh khởi động

### Terminal A — TCP Server

```powershell
cd D:\SkillProof_Integration_Final
py -3.13 -m server.network.tcp_server --host 127.0.0.1 --port 5055
```

**Kết quả mong đợi:**
```
============================================================
  SkillProof TCP Server đang chạy
============================================================
  Địa chỉ   : 127.0.0.1:5055
  Workers   : tối đa 20 client đồng thời
============================================================
  Nhấn Ctrl+C để dừng server
============================================================
```

> **Cho LAN (các máy khác kết nối):**
> ```powershell
> py -3.13 -m server.network.tcp_server --host 0.0.0.0 --port 5055
> ```
> Server sẽ in danh sách địa chỉ IP LAN mà client có thể dùng.

### Terminal B — TCP Client GUI

```powershell
cd D:\SkillProof_Integration_Final
py -3.13 demo_tcp_client.py
```

---

## 5. Luồng demo từng bước

### Bước 1 — Kết nối

1. Trong ô **Host / IP**: nhập `127.0.0.1`
2. Trong ô **Port**: nhập `5055`
3. Nhấn **🔗 Kết nối**
4. Header chuyển sang **● Đã kết nối TCP** (màu xanh lá)
5. Status bar: `✅ Đã kết nối TCP tới 127.0.0.1:5055`

### Bước 2 — Kiểm tra kết nối

- Nhấn **📡 PING** → Log tab hiện request/response PONG
- Nhấn **ℹ️ SERVER_INFO** → Hiện phiên bản app, protocol, địa chỉ bind
- Nhấn **📋 Danh sách việc làm** → Tab Việc làm hiện 3 tin từ SQLite

> **Điểm nhấn cho giảng viên:** Tab "📡 TCP Log" cho thấy từng JSON frame gửi và nhận qua socket thật.

### Bước 3 — Đăng nhập Candidate

1. Điền email: `tcp_candidate@demo.test`
2. Điền mật khẩu: `SkillProof2026!`
3. Nhấn **🔑 Đăng nhập**
4. Khung thông tin hiện tên, email, role = `candidate`
5. App tự tải danh sách việc làm và đơn đã nộp

### Bước 4 — Xem chi tiết và ứng tuyển

1. Tab **📋 Việc làm** → chọn một tin → nhấn **🔍 Xem chi tiết**
2. Tab **🔍 Chi tiết** hiện đầy đủ thông tin: công ty, địa điểm, mô tả, yêu cầu
3. Nhấn **✉️ Ứng tuyển ngay** → chuyển sang tab **✉️ Ứng tuyển**
4. Nhập nội dung cover letter (có thể để trống)
5. Nhấn **✉️ Nộp đơn ứng tuyển**
6. Status bar: `✅ Nộp đơn thành công vào "..."`
7. Tab **📄 Đơn của tôi** tự cập nhật — hiện đơn vừa nộp trạng thái `🔵 submitted`

### Bước 5 — Đăng xuất Candidate

- Nhấn **🚪 Đăng xuất**
- Khung thông tin về trạng thái "Chưa đăng nhập"

### Bước 6 — Đăng nhập Company

1. Xóa email/mật khẩu cũ
2. Điền: `tcp_company@demo.test` / `SkillProof2026!`
3. Nhấn **🔑 Đăng nhập**
4. Role = `company` → nút **🏢 Đơn doanh nghiệp** sáng lên

### Bước 7 — Doanh nghiệp xem đơn

1. Nhấn **🏢 Đơn doanh nghiệp** hoặc tab **🏢 Đơn DN**
2. Hiện đơn vừa nộp: tên ứng viên, vị trí, trạng thái `submitted`

> **Điểm nhấn:** Dữ liệu này đến từ SQLite thật — không mock, không giả lập.

### Bước 8 — Đăng xuất và kết thúc

- Nhấn **🚪 Đăng xuất**
- Nhấn **✖ Ngắt kết nối**
- Đóng cửa sổ

---

## 6. Chạy ứng dụng Desktop cũ

```powershell
py -3.13 main.py
```

Đây là ứng dụng Desktop gốc — login, dashboard, candidate/company/expert/admin — không liên quan đến TCP demo, chạy độc lập.

---

## 7. Chạy kiểm thử

```powershell
# Network tests (nhanh, ~20 giây)
py -3.13 -m pytest tests/network/test_protocol.py tests/network/test_handlers.py ^
    tests/network/test_tcp_client.py tests/network/test_auth_actions.py ^
    tests/network/test_job_actions.py -v

# Toàn bộ regression (~6 phút)
py -3.13 -m pytest -q --ignore=tests/network/test_demo_smoke.py
```

**Kết quả đã xác minh:**

| Suite | Số test | Kết quả |
|---|---|---|
| Network core | 114 | ✅ 114 PASS |
| Full regression | 763 | ✅ 763 PASS |

---

## 8. TCP Actions đã triển khai

| Action | Yêu cầu login | Mô tả |
|---|---|---|
| `PING` | Không | Kiểm tra kết nối → PONG |
| `SERVER_INFO` | Không | Phiên bản app, protocol, bind address |
| `LIST_JOBS` | Không | Danh sách tin published từ SQLite |
| `JOB_DETAIL` | Không | Chi tiết một tin theo job_id |
| `LOGIN` | — | Xác thực PBKDF2, cấp session token |
| `LOGOUT` | Có | Thu hồi session token |
| `APPLY_JOB` | Có (candidate) | Nộp đơn, ghi vào `job_applications` |
| `MY_APPLICATIONS` | Có (candidate) | Xem đơn của ứng viên đã đăng nhập |
| `COMPANY_APPLICATIONS` | Có (company) | Xem đơn thuộc doanh nghiệp |

---

## 9. Kiến trúc giao thức TCP

```
Client                              Server
  │                                   │
  │──[4 byte length][JSON UTF-8]──────▶│  send_frame()
  │                                   │  recv_frame()
  │                                   │  dispatch(action, payload)
  │                                   │  handler(payload, connection=sqlite)
  │◀──[4 byte length][JSON UTF-8]──────│  send_frame()
  │                                   │
```

- **Không dùng HTTP, HTTPS, REST API, Flask, FastAPI**
- Frame = `[4 byte big-endian uint32 (body length)] + [JSON UTF-8 body]`
- Giới hạn frame: 4 MiB
- `recv_exact()` đọc đúng N byte dù TCP phân mảnh
- Session token: 64 hex chars, server-side only, TTL 1 giờ

---

## 10. Câu hỏi thường gặp

**Q: Server dùng SQLite nào?**  
A: `data/skillproof.db` — đường dẫn từ `app/utils/constants.py::DB_PATH`.  
Kiểm tra: `py -3.13 -c "from app.utils.constants import DB_PATH; print(DB_PATH)"`

**Q: Có phải HTTP không?**  
A: Không. Dùng `socket.socket(AF_INET, SOCK_STREAM)` thuần túy. Không có HTTP header, không có web framework.  
Kiểm tra file `shared/network/protocol.py` — chỉ import `socket`, `struct`, `json`, `uuid`.

**Q: IP/Port nào dùng để demo trên một máy?**  
A: `127.0.0.1:5055`

**Q: IP/Port nào để máy khác kết nối (LAN)?**  
A: Chạy server với `--host 0.0.0.0 --port 5055`. Server sẽ in ra các IP LAN có thể dùng.

**Q: Nếu ứng viên đã nộp đơn, demo lại thế nào?**  
A: `py -3.13 scripts/reset_tcp_demo.py` — chỉ xóa đơn của `tcp_candidate@demo.test`.

**Q: Nếu mất kết nối giữa chừng?**  
A: Client hiển thị lỗi, tự chuyển về trạng thái "Chưa kết nối". Nhấn 🔗 Kết nối và 🔑 Đăng nhập lại (session token server-side đã bị xóa khi mất kết nối).

**Q: Session token lưu ở đâu?**  
A: Trong memory của Server (`TCPSessionManager`). Restart server xóa hết token — client cần login lại.

**Q: Dữ liệu được ghi vào DB ở bước nào?**  
A: Khi `APPLY_JOB` thành công — Server thực thi `INSERT INTO job_applications` trực tiếp vào SQLite. Company truy vấn `SELECT` từ cùng file DB đó.

---

## 11. Cấu trúc file TCP

```
shared/
  network/
    protocol.py        # send_frame, recv_frame, recv_exact — giao thức đóng khung

server/
  network/
    tcp_server.py      # SkillProofTCPServer — bind/listen/accept/thread pool
    handlers.py        # dispatch() + 9 handlers nghiệp vụ
    session_manager.py # TCPSessionManager — server-side session tokens

client/
  network/
    tcp_client.py      # TCPClient — connect/send/recv/disconnect
  views/
    tcp_demo_screen.py # MỚI: màn hình TCP Demo tích hợp vào MainWindow

app/ui/
  main_window.py       # Đã thêm _show_tcp_demo() + nút từ Dashboard

scripts/
  seed_tcp_demo.py     # Nạp dữ liệu demo (idempotent)
  reset_tcp_demo.py    # Reset đơn ứng tuyển demo

demo_tcp_client.py     # Giao diện PySide6 demo độc lập (vẫn dùng được)
```

---

## 12. Rủi ro còn lại

| # | Mức | Vấn đề |
|---|---|---|
| R-1 | Thấp | Server restart xóa session — client cần login lại |
| R-2 | Thấp | Server và `main.py` dùng chung SQLite singleton; không chạy song song trên cùng process |
| R-3 | Thấp | Qt offscreen crash trong subprocess trên máy Windows không có GPU — chỉ ảnh hưởng CI subprocess, không ảnh hưởng chạy trực tiếp |
| R-4 | Thấp | Chưa có action `UPDATE_APPLICATION_STATUS` (company xét duyệt đơn) |


---

## 13. Quy trình trình diễn 5–7 phút

**Chuẩn bị (trước khi giảng viên đến):**
```powershell
py -3.13 scripts/reset_tcp_demo.py      # đơn cũ đã dọn
py -3.13 -m server.network.tcp_server    # Terminal A
```

| Phút | Thao tác | Nói gì |
|---|---|---|
| 0–1 | Mở Terminal A (Server) — chỉ IP/Port, log kết nối | "Server TCP lắng nghe 127.0.0.1:5055, dùng socket thật, không HTTP" |
| 1–2 | `py -3.13 main.py` → login Desktop bất kỳ → vào TCP Demo | "Đây là ứng dụng Desktop gốc; nút 🔌 mở luồng Client–Server" |
| 2–3 | Trong TCP Demo: Kết nối → PING → SERVER_INFO → Danh sách việc làm | "Mỗi nút gửi một JSON frame qua socket; tab TCP Log hiện gói tin" |
| 3–4 | LOGIN `tcp_candidate@demo.test` → chọn tin → Ứng tuyển | "Đơn ghi vào SQLite của Server — Client không mở DB" |
| 4–5 | Đăng xuất → LOGIN `tcp_company@demo.test` → Đơn DN | "Doanh nghiệp thấy đơn vừa nộp — phân quyền từ token Server cấp" |
| 5–6 | Quay lại Dashboard, mở chức năng Desktop cũ (Marketplace) | "Chế độ Desktop vẫn hoạt động — hai session độc lập" |
| 6–7 | Terminal A: chỉ log REQUEST/RESPONSE đầy đủ | "Mỗi gói tin đã được Server ghi log" |

**Nếu bị hỏi khó:**
- "Có HTTP không?" → mở `shared/network/protocol.py`, chỉ 4 import: socket, struct, json, uuid
- "Dữ liệu giả không?" → mở `data/skillproof.db` bằng DB browser, chỉ bảng `job_applications` có dòng mới
- "Mất kết nối?" → tắt Server, Client báo lỗi rõ; bật lại, Kết nối lại được
