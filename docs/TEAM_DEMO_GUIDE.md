# SkillProof — Hướng dẫn Demo Nhóm

> **Nhánh**: `feature/tcp-client-server-20261204`
> **Python**: 3.13 | **Framework**: PySide6 | **DB**: SQLite | **Network**: TCP Socket

---

## 1. Clone và cài đặt môi trường

### Clone repository

```powershell
git clone https://github.com/Trungdeptrai-1/SkillProof.git
cd SkillProof
git checkout feature/tcp-client-server-20261204
```

### Tạo virtual environment và cài thư viện

```powershell
# Windows PowerShell
py -3.13 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

> **requirements.txt** chứa: `PySide6==6.12.0`, `pytest==8.3.5`

---

## 2. Tạo database demo nhóm (một lệnh)

```powershell
# Từ thư mục gốc dự án:
py -3.13 scripts/setup_team_demo.py
```

Lệnh này:
1. Tạo `demo/team/skillproof_team.db` (database tổng hợp — không phải dữ liệu thật)
2. Chạy toàn bộ migrations (schema + 14 migrations)
3. Seed 15 users, 9 jobs, 6 interviews, v.v.
4. In bảng tài khoản demo ra màn hình

> **Idempotent**: Chạy lại an toàn, không tạo bản ghi trùng.

---

## 3. Tài khoản demo theo vai trò

**Mật khẩu tất cả**: `SkillProof2026!`

| Role      | Email                        |
|-----------|------------------------------|
| admin     | admin_team@skillproof.test   |
| company   | fpt_team@skillproof.test     |
| company   | vng_team@skillproof.test     |
| company   | viettel_team@skillproof.test |
| candidate | an_team@skillproof.test      |
| candidate | binh_team@skillproof.test    |
| candidate | chi_team@skillproof.test     |
| candidate | dung_team@skillproof.test    |
| expert    | java_expert@skillproof.test  |
| expert    | qa_expert@skillproof.test    |
| expert    | ai_expert@skillproof.test    |

Danh sách đầy đủ: `demo/team/ACCOUNTS.md`

---

## 4. Chạy ứng dụng Desktop

```powershell
# Trỏ về database demo nhóm
$env:SKILLPROOF_DB_PATH = "demo\team\skillproof_team.db"
py -3.13 main.py
```

**Luồng Desktop**: Welcome → Login → Dashboard (theo role) → các chức năng

---

## 5. Chạy TCP Server

### Local (một máy)

```powershell
$env:SKILLPROOF_DB_PATH = "demo\team\skillproof_team.db"
py -3.13 -m server.network.tcp_server --host 127.0.0.1 --port 5055
```

### LAN (nhiều máy cùng mạng)

Chạy trên **máy Server**:
```powershell
$env:SKILLPROOF_DB_PATH = "demo\team\skillproof_team.db"
py -3.13 -m server.network.tcp_server --host 0.0.0.0 --port 5055
```

Server sẽ tự in danh sách IP LAN. Ví dụ:
```
  LAN : 192.168.1.100:5055
```

---

## 6. Chạy TCP Demo Client

```powershell
py -3.13 demo_tcp_client.py
```

Hoặc từ trong ứng dụng Desktop: **Login → Sidebar → 🔌 TCP Client Demo**

---

## 7. Tìm IP LAN của máy Server

### Windows PowerShell

```powershell
# Cách 1: ipconfig
ipconfig | Select-String "IPv4"

# Cách 2: Get-NetIPAddress
Get-NetIPAddress -AddressFamily IPv4 | Where-Object {$_.InterfaceAlias -notlike "*Loopback*"} | Select-Object IPAddress
```

Hoặc xem trực tiếp trong output của Server khi khởi động:
```
  LAN : 192.168.x.x:5055
```

---

## 8. Kết nối nhiều máy cùng Wi-Fi/LAN

**Điều kiện**: Tất cả máy phải kết nối cùng Wi-Fi/LAN, không dùng VPN riêng.

Bước 1: Chạy Server trên một máy với `--host 0.0.0.0`

Bước 2: Trên các máy Client, mở Demo Client và nhập IP của máy Server:
```
Host: 192.168.1.100   Port: 5055
```

**Quan trọng**: Mỗi máy có thể dùng tài khoản role khác nhau để kiểm thử phỏng vấn nhiều người.

---

## 9. Cấu hình Windows Firewall (mạng riêng)

Nếu Client không kết nối được Server, cần mở port 5055:

```powershell
# Chạy PowerShell với quyền Admin
New-NetFirewallRule -DisplayName "SkillProof TCP Demo" `
    -Direction Inbound -Protocol TCP -LocalPort 5055 `
    -Action Allow -Profile Private
```

Hoặc tắt tạm Windows Defender Firewall cho **Private Network** (không khuyến khích production).

---

## 10. Kiểm thử ứng tuyển (Candidate flow)

| Bước | Thao tác | Kết quả kỳ vọng |
|---|---|---|
| 1 | Reset demo: `py -3.13 scripts/reset_team_demo.py` | DB sạch, sẵn sàng demo |
| 2 | Khởi động Server `--host 0.0.0.0 --port 5055` | Server in IP LAN |
| 3 | Client mở TCP Demo, kết nối Server | ● Đã kết nối TCP |
| 4 | LOGIN `an_team@skillproof.test` | Role: candidate |
| 5 | LIST_JOBS → chọn tin → JOB_DETAIL | Hiện đầy đủ thông tin |
| 6 | APPLY_JOB (nút Ứng tuyển ngay) | "Nộp đơn thành công" |
| 7 | MY_APPLICATIONS | Hiện đơn vừa nộp, status=submitted |
| 8 | LOGOUT → LOGIN `fpt_team@skillproof.test` | Role: company |
| 9 | COMPANY_APPLICATIONS | Hiện đơn vừa nhận |

---

## 11. Kiểm thử phỏng vấn nhiều người (Nhóm 4 máy)

### Cài đặt

- **Máy 1** (Server + Company): chạy Server + login `fpt_team@skillproof.test`
- **Máy 2** (Candidate): login `dung_team@skillproof.test`
- **Máy 3** (Expert): login `ai_expert@skillproof.test`
- **Máy 4** (QA): login bất kỳ, test quyền truy cập

### Kịch bản phỏng vấn

**Máy 1 — Company tạo lịch:**
```
Action: SCHEDULE_INTERVIEW
Payload:
  candidate_id: <ID của dung_team>
  title: "Phỏng vấn React Developer – Live Demo"
  scheduled_at: "2026-12-20 15:00:00"
  expert_ids: [<ID của ai_expert>]
```

**Máy 2 — Candidate xem lịch:**
```
Action: LIST_MY_INTERVIEWS
→ Phải thấy lịch vừa được Company tạo
```

```
Action: INTERVIEW_DETAIL
interview_id: <id vừa tạo>
→ Thấy thông tin: title, scheduled_at, candidate_name, company_name
```

**Máy 3 — Expert cập nhật trạng thái:**
```
Action: UPDATE_INTERVIEW_STATUS
interview_id: <id>, status: "in_progress"
→ Thành công (expert được phân công)
```

```
Action: SUBMIT_INTERVIEW_EVALUATION
interview_id: <id>
technical_score: 4, communication_score: 5
problem_solving_score: 4, overall_rating: 4
recommendation: "hire"
feedback: "Ứng viên có kinh nghiệm React tốt."
→ Đánh giá được lưu
```

**Máy 1 — Company xem kết quả:**
```
Action: COMPANY_INTERVIEW_RESULTS
interview_id: <id>
→ Hiện evaluations từ Expert, avg_rating
```

**Máy 4 — QA kiểm tra phân quyền:**
```
# Login bằng an_team (candidate khác) → gọi INTERVIEW_DETAIL với id trên
→ Phải báo lỗi "không có quyền truy cập"

# Login bằng vng_team (company khác) → COMPANY_INTERVIEW_RESULTS với id FPT
→ Phải báo lỗi "không thuộc doanh nghiệp của bạn"
```

---

## 12. Reset demo không mất dữ liệu thật

```powershell
py -3.13 scripts/reset_team_demo.py
```

Script này:
- Xóa đơn ứng tuyển, lịch phỏng vấn liên kết của tài khoản demo
- Tái seed dữ liệu gốc
- **KHÔNG** xóa user accounts, job postings, certificates

---

## 13. Lỗi thường gặp và cách khắc phục

| Lỗi | Nguyên nhân | Giải pháp |
|---|---|---|
| `ConnectionRefusedError` | Server chưa chạy | Khởi động Server trước |
| `Connection timed out` | Firewall chặn port | Mở port 5055 (mục 9) |
| `request_id mismatch` | Mạng không ổn định | Ngắt kết nối và kết nối lại |
| `PySide6 not found` | Chưa cài requirements | `pip install -r requirements.txt` |
| `Database not found` | Chưa chạy setup | `py -3.13 scripts/setup_team_demo.py` |
| `Login: sai mật khẩu` | Nhập sai | Mật khẩu: `SkillProof2026!` |
| Server in `0.0.0.0` | Bind tất cả interface | Dùng IP LAN hiện thị bên dưới |
| `role không có quyền` | Sai tài khoản | Xem bảng tài khoản mục 3 |
| `candidate_id không tìm thấy` | ID không đúng | Dùng LIST_MY_INTERVIEWS để lấy ID |
| `QThread: Destroyed` | Đóng TCP Demo không đúng cách | Luôn nhấn Quay lại thay vì đóng cửa sổ |

---

## 14. Cấu trúc file quan trọng

```
scripts/
  setup_team_demo.py     # Lệnh một bước setup database demo
  seed_full_team_demo.py # Seed toàn bộ dữ liệu (gọi từ setup)
  reset_team_demo.py     # Reset dữ liệu có thể thay đổi

demo/
  team/
    skillproof_team.db   # Database demo nhóm (tổng hợp, không dữ liệu thật)
    ACCOUNTS.md          # Bảng tài khoản đầy đủ

server/
  network/
    tcp_server.py        # Server: bind/listen/accept
    handlers.py          # 15 TCP actions (Phase 1–3)
    session_manager.py   # Server-side session tokens

client/
  network/
    tcp_client.py        # TCP Client library

demo_tcp_client.py       # GUI demo độc lập
docs/
  TEAM_DEMO_GUIDE.md     # File này
```

---

## 15. Danh sách TCP Actions

| Phase | Action | Role yêu cầu | Mô tả |
|---|---|---|---|
| 1 | PING | — | Kiểm tra kết nối |
| 1 | SERVER_INFO | — | Thông tin server |
| 1 | LIST_JOBS | — | Danh sách jobs published |
| 2 | LOGIN | — | Đăng nhập, nhận session token |
| 2 | LOGOUT | Đăng nhập | Thu hồi token |
| 2 | JOB_DETAIL | — | Chi tiết một job |
| 2 | APPLY_JOB | candidate | Nộp đơn ứng tuyển |
| 2 | MY_APPLICATIONS | candidate | Xem đơn của mình |
| 2 | COMPANY_APPLICATIONS | company | Xem đơn của doanh nghiệp |
| 3 | LIST_MY_INTERVIEWS | cand/comp/expert | Xem lịch phỏng vấn |
| 3 | SCHEDULE_INTERVIEW | company | Tạo lịch mới |
| 3 | INTERVIEW_DETAIL | cand/comp/expert | Chi tiết 1 lịch |
| 3 | UPDATE_INTERVIEW_STATUS | company/expert | Cập nhật trạng thái |
| 3 | SUBMIT_INTERVIEW_EVALUATION | expert | Nộp đánh giá |
| 3 | COMPANY_INTERVIEW_RESULTS | company | Xem kết quả đánh giá |

---

*Dự án SkillProof — TCP Client-Server Demo — Nhóm 4 thành viên*
