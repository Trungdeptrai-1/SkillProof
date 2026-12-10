# SkillProof — Tài khoản Demo Nhóm

> **Môi trường**: Demo nhóm (database tổng hợp — KHÔNG phải dữ liệu thật)
> **Database**: `demo/team/skillproof_team.db`
> **Mật khẩu tất cả tài khoản**: `SkillProof2026!`

---

## Bảng tài khoản

| Role      | Email                             | Tên hiển thị            | Ghi chú |
|-----------|-----------------------------------|-------------------------|---------|
| admin     | admin_team@skillproof.test        | Quản trị viên Demo      | Full access Admin Dashboard |
| company   | fpt_team@skillproof.test          | FPT Software Team       | 3 jobs published |
| company   | vng_team@skillproof.test          | VNG Corporation Team    | 3 jobs (2 published, 1 draft) |
| company   | viettel_team@skillproof.test      | Viettel Digital Team    | 3 jobs (2 published, 1 closed) |
| candidate | an_team@skillproof.test           | Nguyễn Văn An           | Java dev, 2 ứng tuyển, 1 offered |
| candidate | binh_team@skillproof.test         | Trần Thị Bình           | QA, 3 ứng tuyển |
| candidate | chi_team@skillproof.test          | Lê Minh Chi             | Python, 2 ứng tuyển, is_discoverable=1 |
| candidate | dung_team@skillproof.test         | Phạm Quốc Dũng          | React, 1 ứng tuyển (interview) |
| candidate | hoa_team@skillproof.test          | Nguyễn Thị Hoa          | BA, is_discoverable=0 |
| candidate | khanh_team@skillproof.test        | Đỗ Minh Khánh           | AI/ML, 2 ứng tuyển |
| expert    | java_expert@skillproof.test       | Chuyên gia Java Cao cấp | Contract active với FPT |
| expert    | qa_expert@skillproof.test         | Chuyên gia QA Automation| Contract active với FPT |
| expert    | ai_expert@skillproof.test         | Chuyên gia AI/ML        | Contract active với Viettel |

---

## Dữ liệu có sẵn theo vai trò

### Admin (`admin_team@skillproof.test`)
- Thống kê: 15 users, 6 candidate profiles, 3 company profiles, 3 expert profiles
- Quản lý: User Management, Skill Management, Certificate Management
- 9 skills, 4 certificates đã cấp

### Company FPT (`fpt_team@skillproof.test`)
- 3 tin tuyển dụng published
- Hồ sơ ứng tuyển: 5+ đơn từ candidates
- 2 chuyên gia hợp đồng active (java_expert, qa_expert)
- 3 lịch phỏng vấn (2 completed, 1 in_progress)
- 3 đánh giá phỏng vấn từ chuyên gia

### Company VNG (`vng_team@skillproof.test`)
- 2 tin published, 1 draft
- 3+ đơn ứng tuyển
- 1 lịch phỏng vấn scheduled

### Company Viettel (`viettel_team@skillproof.test`)
- 2 tin published, 1 closed
- 2+ đơn ứng tuyển
- 1 chuyên gia hợp đồng active (ai_expert)
- 1 lịch phỏng vấn scheduled

### Expert Java (`java_expert@skillproof.test`)
- Phân công 2 phỏng vấn (cả interviewer và observer)
- 2 đánh giá đã nộp (recommendation: strong_hire, hire)

### Expert QA (`qa_expert@skillproof.test`)
- Phân công 1 phỏng vấn (interviewer)
- 1 đánh giá đã nộp

### Expert AI (`ai_expert@skillproof.test`)
- Phân công 1 phỏng vấn scheduled (Viettel)
- Chưa có đánh giá (để test live)

### Candidate An (`an_team@skillproof.test`)
- 2 đơn: Java Backend (offered), Backend Python (submitted)
- Certificate: Java (88 điểm)
- Interview: Completed (FPT Java Backend)

### Candidate Binh (`binh_team@skillproof.test`)
- 3 đơn: QA (offered), Data Engineer (submitted), Software Tester (reviewing)
- Certificate: Software Testing (92 điểm)
- Interview: Completed (FPT QA)

---

## Trạng thái phỏng vấn hiện có

| interview_id | Candidate | Company | Status      | Expert tham gia |
|---|---|---|---|---|
| 1 | Nguyễn Văn An | FPT | completed | java_expert (IV), qa_expert (obs) |
| 2 | Trần Thị Bình | FPT | completed | qa_expert |
| 3 | Lê Minh Chi   | FPT | completed | java_expert |
| 4 | Phạm Quốc Dũng| VNG | scheduled  | — |
| 5 | Đỗ Minh Khánh | Viettel | scheduled | ai_expert |
| 6 | Trần Thị Bình | VNG | in_progress | — |

---

## Lưu ý bảo mật

- Tài khoản và mật khẩu này CHỈ dành cho môi trường demo/test.
- Không dùng trong production.
- Database `skillproof_team.db` không chứa dữ liệu cá nhân thật.
- Không commit database này lên GitHub nếu đã có dữ liệu thật.
