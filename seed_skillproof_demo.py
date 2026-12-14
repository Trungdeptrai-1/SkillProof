"""SkillProof demo seed, commit dd7f19c. Creates an isolated SQLite database.
Run from repository root: py -3.13 seed_skillproof_demo.py
"""
from __future__ import annotations

import getpass
import os
import sqlite3
from pathlib import Path
from datetime import datetime, timedelta

ROOT = Path(__file__).resolve().parent
# Also works when downloaded to the repository root.
DB_FILE = ROOT / 'data' / 'skillproof_demo.db'
if DB_FILE.exists():
    raise SystemExit(f'Demo database already exists: {DB_FILE}. No data changed.')
DB_FILE.parent.mkdir(parents=True, exist_ok=True)
os.environ['SKILLPROOF_DB_PATH'] = str(DB_FILE)

from app.utils.helpers import hash_password, is_strong_password
from server.database.connection import db
from server.database.schema import create_all_tables

password = getpass.getpass('Enter NEW demo password for all demo accounts: ')
valid, why = is_strong_password(password)
if not valid:
    raise SystemExit(f'Password not strong enough: {why}')
confirm = getpass.getpass('Confirm demo password: ')
if password != confirm:
    raise SystemExit('Passwords do not match. No database was created.')

try:
    create_all_tables()
    conn = db.get_connection()
    conn.row_factory = sqlite3.Row
    password_hash = hash_password(password)

    def insert(table, **values):
        columns = ','.join(values)
        placeholders = ','.join('?' for _ in values)
        return conn.execute(
            f'INSERT INTO {table} ({columns}) VALUES ({placeholders})',
            tuple(values.values()),
        ).lastrowid

    users = {}
    accounts = [
        ('admin_demo', 'admin', 'Quản trị SkillProof'),
        ('fpt_demo', 'company', 'FPT Software Demo'),
        ('vng_demo', 'company', 'VNG Demo'),
        ('viettel_demo', 'company', 'Viettel Digital Demo'),
        ('an_demo', 'candidate', 'Nguyễn Văn An'),
        ('binh_demo', 'candidate', 'Trần Thị Bình'),
        ('chi_demo', 'candidate', 'Lê Minh Chi'),
        ('dung_demo', 'candidate', 'Phạm Quốc Dũng'),
        ('hoa_demo', 'candidate', 'Nguyễn Thị Hoa'),
        ('khanh_demo', 'candidate', 'Đỗ Minh Khánh'),
        ('expert_java', 'expert', 'Chuyên gia Java'),
        ('expert_test', 'expert', 'Chuyên gia Kiểm thử'),
        ('instructor_demo', 'instructor', 'Giảng viên Demo'),
        ('student_demo', 'student', 'Học viên Demo'),
    ]
    for username, role, full_name in accounts:
        users[username] = insert(
            'users', username=username, email=f'{username}@example.test',
            password=password_hash, full_name=full_name, role=role, is_active=1,
        )

    conn.execute(
        "INSERT OR REPLACE INTO app_settings(key,value) VALUES('setup_done','1')"
    )

    for user, name, industry, address in [
        ('fpt_demo', 'FPT Software (Demo)', 'Công nghệ phần mềm', 'Đà Nẵng'),
        ('vng_demo', 'VNG Corporation (Demo)', 'Sản phẩm số', 'TP. Hồ Chí Minh'),
        ('viettel_demo', 'Viettel Digital (Demo)', 'Viễn thông', 'Hà Nội'),
    ]:
        insert('company_profiles', user_id=users[user], company_name=name,
               industry=industry, address=address, is_verified=1,
               description='Dữ liệu giả lập phục vụ demo SkillProof.')

    for username, headline, experience, discoverable in [
        ('an_demo', 'Java Backend Developer', 2, 1),
        ('binh_demo', 'QA Automation Engineer', 3, 1),
        ('chi_demo', 'Python Developer', 1, 1),
        ('dung_demo', 'Frontend React Developer', 2, 1),
        ('hoa_demo', 'Business Analyst', 4, 0),
        ('khanh_demo', 'AI/ML Engineer', 2, 1),
    ]:
        insert('candidate_profiles', user_id=users[username], headline=headline,
               years_experience=experience, is_discoverable=discoverable,
               bio='Hồ sơ giả lập để thử chức năng tuyển dụng hai chiều.')

    for username, title, specialization in [
        ('expert_java', 'Senior Software Architect', 'Java, Backend, SQL'),
        ('expert_test', 'QA Lead', 'Software Testing, Automation'),
    ]:
        insert('expert_profiles', user_id=users[username], title=title,
               specialization=specialization, hourly_rate=350000,
               is_verified=1, bio='Chuyên gia mẫu SkillProof.')

    skills = {}
    for name, category in [
        ('Python', 'Programming'), ('Java', 'Programming'),
        ('SQL', 'Database'), ('React', 'Frontend'),
        ('Software Testing', 'Quality Assurance'),
        ('Machine Learning', 'AI'), ('Business Analysis', 'Analysis'),
        ('Git', 'Tools'), ('Communication', 'Soft skills'),
    ]:
        skills[name] = insert('skills', name=name, category=category,
                              description=f'Kỹ năng {name}', level='intermediate')

    jobs = {}
    roles = [
        ('fpt_demo', 'Java Backend Developer', 'Đà Nẵng', 'Java, SQL, REST API'),
        ('fpt_demo', 'QA Automation Engineer', 'Đà Nẵng', 'Testing, Selenium, API'),
        ('fpt_demo', 'Python Developer', 'Hà Nội', 'Python, SQL, Git'),
        ('vng_demo', 'Frontend React Developer', 'TP. Hồ Chí Minh', 'React, JavaScript'),
        ('vng_demo', 'Product Business Analyst', 'TP. Hồ Chí Minh', 'BA, SQL'),
        ('vng_demo', 'Data Engineer', 'TP. Hồ Chí Minh', 'Python, ETL, SQL'),
        ('viettel_demo', 'AI/ML Engineer', 'Hà Nội', 'Python, Machine Learning'),
        ('viettel_demo', 'Backend Python Developer', 'Hà Nội', 'Python, REST API'),
        ('viettel_demo', 'Software Tester', 'Đà Nẵng', 'Manual Testing, Automation'),
    ]
    for company, title, location, requirements in roles:
        jobs[title] = insert('job_postings', company_id=users[company],
                             title=title, location=location,
                             description=f'Tuyển {title} (dữ liệu demo).',
                             requirements=requirements, status='published')

    applications = {}
    for candidate, job, status in [
        ('an_demo', 'Java Backend Developer', 'offered'),
        ('an_demo', 'Backend Python Developer', 'submitted'),
        ('binh_demo', 'QA Automation Engineer', 'offered'),
        ('binh_demo', 'Software Tester', 'reviewing'),
        ('chi_demo', 'Python Developer', 'offered'),
        ('chi_demo', 'Data Engineer', 'shortlisted'),
        ('dung_demo', 'Frontend React Developer', 'interview'),
        ('hoa_demo', 'Product Business Analyst', 'rejected'),
        ('khanh_demo', 'AI/ML Engineer', 'assessment'),
    ]:
        applications[(candidate, job)] = insert(
            'job_applications', job_posting_id=jobs[job],
            candidate_id=users[candidate], status=status,
            cover_letter='Tôi mong muốn ứng tuyển vị trí này (dữ liệu demo).'
        )

    for candidate, job in [
        ('an_demo', 'Python Developer'),
        ('binh_demo', 'Software Tester'),
        ('khanh_demo', 'Data Engineer'),
    ]:
        insert('saved_job_postings', candidate_id=users[candidate],
               job_posting_id=jobs[job])

    now = datetime.now().replace(microsecond=0)
    ts = lambda offset=0: (now + timedelta(days=offset)).strftime('%Y-%m-%d %H:%M:%S')

    # Interviews with consistent Company/Candidate ownership and hiring decisions.
    for candidate, job, company, response in [
        ('an_demo', 'Java Backend Developer', 'fpt_demo', 'accepted'),
        ('binh_demo', 'QA Automation Engineer', 'fpt_demo', 'declined'),
        ('chi_demo', 'Python Developer', 'fpt_demo', None),
    ]:
        interview_id = insert('interviews', candidate_id=users[candidate],
                              company_id=users[company], title=f'Phỏng vấn {job}',
                              scheduled_at=ts(-2), status='completed', duration_min=45)
        insert('application_interviews',
               application_id=applications[(candidate, job)],
               interview_id=interview_id, decision='offered',
               decision_note='Đạt yêu cầu (dữ liệu demo)', decided_at=ts(-1),
               offer_response=response,
               offer_responded_at=ts() if response is not None else None)

    insert('interviews', candidate_id=users['dung_demo'],
           company_id=users['vng_demo'], title='Phỏng vấn React Developer',
           scheduled_at=ts(2), status='scheduled', duration_min=60)

    insert('company_expert_contracts',
           company_id=users['fpt_demo'], expert_id=users['expert_java'],
           contract_code='DEMO-EXPERT-JAVA-001', status='active')
    insert('company_expert_contracts',
           company_id=users['fpt_demo'], expert_id=users['expert_test'],
           contract_code='DEMO-EXPERT-QA-001', status='active')

    # Direct recruitment invitation respects candidate's discoverability opt-in.
    insert('direct_recruitment_invitations',
           company_id=users['viettel_demo'],
           job_posting_id=jobs['AI/ML Engineer'],
           candidate_id=users['chi_demo'],
           message='Mời trao đổi về vị trí AI/ML (demo).', status='pending')

    for title, company, skill, expert, question, options in [
        ('Đánh giá Java cơ bản', 'fpt_demo', 'Java', 'expert_java',
         'Từ khóa nào dùng để kế thừa lớp trong Java?',
         [('extends', 1), ('implements', 0), ('import', 0)]),
        ('Đánh giá QA cơ bản', 'fpt_demo', 'Software Testing', 'expert_test',
         'Regression testing nhằm mục đích gì?',
         [('Kiểm tra lỗi hồi quy', 1), ('Thiết kế giao diện', 0), ('Tăng RAM', 0)]),
    ]:
        paper = insert('exam_papers', title=title,
                       description='Đề đánh giá mẫu SkillProof', skill_id=skills[skill],
                       created_by=users[company], total_points=10,
                       duration_min=15, is_published=1)
        question_id = insert('question_bank', expert_id=users[expert],
                             skill_id=skills[skill], question_type='multiple_choice',
                             title=question, content=question,
                             difficulty='easy', points=10, is_published=1)
        for order, (answer, correct) in enumerate(options):
            insert('question_options', question_id=question_id,
                   content=answer, is_correct=correct, sort_order=order)
        insert('exam_paper_questions', exam_paper_id=paper,
               question_id=question_id, sort_order=1, points=10)
        if skill == 'Java':
            # Pending exam invitation deliberately has no exam session yet.
            insert('recruitment_invitations',
                   job_posting_id=jobs['Java Backend Developer'],
                   company_id=users[company], candidate_id=users['khanh_demo'],
                   exam_paper_id=paper, status='pending', expires_at=ts(7))

    for candidate, skill, score in [
        ('an_demo', 'Java', 88), ('binh_demo', 'Software Testing', 92),
        ('chi_demo', 'Python', 85), ('khanh_demo', 'Machine Learning', 90),
    ]:
        insert('assessments', user_id=users[candidate],
               skill_id=skills[skill], score=score,
               notes='Kết quả giả lập, không phải chứng nhận thật.')
        insert('certificates', user_id=users[candidate],
               skill_id=skills[skill], score=score,
               cert_code=f'DEMO-{candidate.upper()}-{skills[skill]:03d}',
               status='active')

    # Course and enrollment samples for legacy training screens.
    course = insert('courses', title='Python nền tảng (Demo)',
                    skill_id=skills['Python'],
                    instructor_id=users['instructor_demo'],
                    duration_hours=24, is_published=1)
    insert('enrollments', user_id=users['student_demo'],
           course_id=course, progress=35.0)

    problems = conn.execute('PRAGMA foreign_key_check').fetchall()
    if problems:
        raise RuntimeError(f'Foreign key check failed: {problems[:5]}')
    conn.commit()
    print(f'\nSUCCESS: {DB_FILE}')
    for table in ('users', 'company_profiles', 'candidate_profiles',
                  'expert_profiles', 'skills', 'job_postings',
                  'job_applications', 'saved_job_postings',
                  'direct_recruitment_invitations', 'recruitment_invitations',
                  'interviews', 'application_interviews',
                  'exam_papers', 'question_bank', 'certificates'):
        count = conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]
        print(f'{table}: {count}')
    print('All demo usernames are listed in the script; they share the chosen password.')
finally:
    db.close()
