# SkillProof

> Hệ thống quản lý và chứng nhận kỹ năng chuyên nghiệp — Desktop App

[![Python](https://img.shields.io/badge/Python-3.13-blue?logo=python)](https://python.org)
[![PySide6](https://img.shields.io/badge/PySide6-6.12-green?logo=qt)](https://doc.qt.io/qtforpython/)
[![SQLite](https://img.shields.io/badge/Database-SQLite-lightblue?logo=sqlite)](https://sqlite.org)

---

## Giới thiệu

**SkillProof** là ứng dụng desktop giúp tổ chức quản lý kỹ năng của nhân sự hoặc học viên, bao gồm:

- Quản lý hồ sơ kỹ năng cá nhân
- Đánh giá năng lực theo chuẩn
- Cấp và xác thực chứng chỉ
- Theo dõi lộ trình học tập
- Quản lý khoá học và giảng viên

---

## Yêu cầu hệ thống

| Thành phần | Phiên bản tối thiểu |
|------------|---------------------|
| Python     | 3.13+               |
| PySide6    | 6.12.0              |
| SQLite     | tích hợp sẵn Python |
| HĐH        | Windows 10/11, macOS 13+, Ubuntu 22+ |

---

## Cài đặt

```bash
# 1. Clone dự án
git clone <repo-url>
cd SkillProof_New

# 2. Tạo môi trường ảo
python -m venv .venv

# 3. Kích hoạt môi trường ảo
# Windows:
.venv\Scripts\activate
# macOS/Linux:
source .venv/bin/activate

# 4. Cài đặt thư viện
pip install -r requirements.txt
```

---

## Chạy ứng dụng (Client–Server)

Chạy Server trong một terminal, sau đó mở Client trong terminal khác tại thư mục dự án.

```powershell
# Terminal 1 — ví dụ dùng cơ sở dữ liệu demo đã chuẩn bị
$env:SKILLPROOF_DB_PATH="demo\team\skillproof_team.db"
py -3.13 -m server.network.tcp_server --host 127.0.0.1 --port 5055
```

```powershell
# Terminal 2 — Client
py -3.13 main.py
```

Nhập IP/port tương ứng trên màn hình đăng nhập. SQLite do Server quản lý;
Client sử dụng TCP. Khi chạy nhiều máy trong LAN, Server có thể bind
`0.0.0.0` và Client nhập IP LAN thật của máy Server. Chỉ dùng trên mạng
kiểm thử tin cậy; giao thức chưa triển khai TLS.

## Chạy kiểm thử

```bash
# Chạy toàn bộ test suite
python -m pytest tests/ -v

# Chạy nhanh không verbose
python -m pytest tests/ -q
```

---

CI also runs syntax checks and the full pytest suite for pull requests to
`main` and pushes to `main`. See [docs/CI_GUIDE.md](docs/CI_GUIDE.md).

For verified demo flows and current feature limitations, see
[docs/DEMO_GUIDE.md](docs/DEMO_GUIDE.md).

---

## Kiến trúc Client–Server kết hợp MVC

```text
PySide6 View → Remote Adapter → DesktopTcpSession → TCPClient
                    TCP JSON / framing 4 byte
TCP Server → Handler / kiểm tra session, role → Service / Repository → SQLite
```

- Client: `main.py`, `app/ui/main_window.py`, `client/views/`.
- Adapter: `app/integration/remote_adapters.py`.
- Network: `client/network/tcp_client.py`, `desktop_tcp_session.py`,
  `server/network/tcp_server.py`, `handlers.py`, `shared/network/protocol.py`.
- Dữ liệu: `server/database/` và các model/service tương ứng.
- TCP Network Monitor: lịch sử từng kết nối, mã request, độ trễ, bộ lọc và CSV;
  chỉ lưu metadata, không lưu giá trị tài liệu hoặc mật khẩu.

Bốn vai trò nghiệp vụ chính là Candidate, Company, Expert và Admin.
Luồng tuyển dụng gồm hồ sơ, ứng tuyển, bài đánh giá, chấm điểm, phỏng vấn,
quyết định tuyển dụng và chứng chỉ. Video/audio UDP cần kiểm thử thiết bị thật;
không đánh đồng kết quả signaling với nghiệm thu media đa máy.

| Thành viên | Phạm vi |
|---|---|
| Nguyễn Quốc Trung (`Trungdeptrai-1`) | Tích hợp MVC, điều phối PR, kiểm thử tích hợp |
| Đinh Xuân Phát (`dinhxuanphat909-crypto`) | Database, Model, Migration |
| Huỳnh Ngọc Dũng (`huynhdung123`) | Controller, Services, phân quyền |
| Nguyễn Thị Thu Thảo (`thao2351220224-cmd`) | Giao diện PySide6 |

Chi tiết nhánh, nhiệm vụ và nghiệm thu: [docs/TEAM_ASSIGNMENTS.md](docs/TEAM_ASSIGNMENTS.md).

---

## Cấu trúc dự án

```
SkillProof_New/
├── main.py                     # Điểm vào chính
├── requirements.txt
├── README.md
├── .gitignore
│
├── server/                     # Tầng TCP Server và nghiệp vụ
│   ├── controllers/            # Điều phối View ↔ Service
│   ├── services/               # Auth, registration, setup, Admin workflows
│   ├── models/                 # UserModel, SkillModel, admin DTOs
│   └── database/               # SQLite, schema và migrations
├── client/                     # PySide6 desktop views
│   ├── views/                  # Auth, role dashboards, profiles, collaboration, Admin
│   ├── components/             # Widget dùng lại
│   └── assets/
├── docs/                       # Team assignments, CI guide, demo guide
│
├── app/                        # Compatibility modules và màn hình nghiệp vụ khác
│   ├── ui/
│   │   ├── screens/            # Compatibility wrappers cho client.views
│   │   ├── components/         # Widget tái sử dụng
│   │   ├── dialogs/            # Hộp thoại
│   │   └── main_window.py      # Cửa sổ chính
│   │
│   ├── database/               # Compatibility imports
│   ├── models/                 # Compatibility imports / domain DTO
│   ├── services/               # Nghiệp vụ cũ chưa chuyển
│   └── utils/
│       ├── constants.py        # Hằng số toàn cục
│       ├── styles.py           # Qt Stylesheets
│       └── helpers.py          # Hàm tiện ích
│
├── assets/
│   ├── icons/
│   └── images/
│
└── data/                       # Tạo khi chạy lần đầu
    ├── skillproof.db           # File SQLite
    └── logs/                   # Log files
```

---

## Tài khoản mặc định (dev)

> ⚠️ **Giai đoạn 01.1+:** Không còn tài khoản admin hardcode.  
> Lần đầu chạy ứng dụng, màn hình **First-Run Setup** sẽ yêu cầu tạo admin với mật khẩu mạnh.  
> Mật khẩu được mã hóa PBKDF2-SHA256 (600,000 iterations, salt ngẫu nhiên).

**Nếu nâng cấp từ Giai đoạn 01 cũ** (có admin seed `admin/admin`):  
- Admin cũ bị vô hiệu hóa tự động (MIG-003).  
- Xóa `data/skillproof.db` và chạy lại để thiết lập admin mới.  
- Hoặc dùng màn hình Reset Admin khi `setup_done=reset_required`.

---

## Schema CSDL

| Bảng          | Mô tả                              |
|---------------|------------------------------------|
| `users`       | Người dùng hệ thống                |
| `skills`      | Danh mục kỹ năng                   |
| `certificates`| Chứng chỉ được cấp                 |
| `courses`     | Khoá học                           |
| `enrollments` | Đăng ký khoá học                   |
| `assessments` | Kết quả đánh giá                   |
| `app_settings`| Cài đặt ứng dụng (key-value)       |

---

## Lộ trình phát triển

- [x] Nền tảng ứng dụng (main.py, cấu trúc thư mục)
- [x] Màn hình chào mừng
- [x] Kết nối SQLite + Schema
- [x] Màn hình đăng nhập / đăng xuất (Giai đoạn 01)
- [x] First-Run Admin Setup — không hardcode mật khẩu (Giai đoạn 01.1)
- [x] PBKDF2-SHA256 per-user salt, lazy migration hash cũ (Giai đoạn 01.1)
- [x] Test suite tự động — auth, session, migration, nghiệp vụ và MVC regression
- [ ] Dashboard người dùng theo role
- [ ] Quản lý kỹ năng
- [ ] Quản lý chứng chỉ
- [ ] Quản lý khoá học
- [ ] Báo cáo & thống kê
- [ ] Xuất PDF chứng chỉ

---

## Bảo mật & An toàn dữ liệu

> Các mục sau **không được** đưa lên Git / GitHub:

| Mục            | Lý do                                              |
|----------------|----------------------------------------------------|
| `.venv/`       | Môi trường ảo — cài lại bằng `pip install -r requirements.txt` |
| `data/*.db`    | Chứa dữ liệu người dùng và hash mật khẩu          |
| `data/logs/`   | Log có thể chứa thông tin nhạy cảm                |
| `.env*`        | Biến môi trường, API key                          |
| `secrets.*`    | File chứa thông tin bí mật                        |

Tất cả các mục trên đã được cấu hình trong `.gitignore`.

---

## Đóng góp

1. Fork repository
2. Tạo branch tính năng: `git checkout -b feature/ten-tinh-nang`
3. Commit: `git commit -m "feat: mô tả thay đổi"`
4. Push: `git push origin feature/ten-tinh-nang`
5. Tạo Pull Request

---

## License

MIT © 2024 SkillProof Team
