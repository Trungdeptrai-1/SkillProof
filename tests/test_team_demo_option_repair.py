"""Demo seed/repair regression, using only isolated SQLite fixtures."""
import sqlite3
import unittest

from scripts.repair_team_demo_options import repair
from scripts.seed_full_team_demo import _ensure_pk


class TestDemoOptions(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.addCleanup(self.conn.close)
        self.conn.executescript("""
            CREATE TABLE users(id INTEGER PRIMARY KEY,email TEXT);
            CREATE TABLE question_bank(id INTEGER PRIMARY KEY,expert_id INTEGER,title TEXT,question_type TEXT);
            CREATE TABLE question_options(id INTEGER PRIMARY KEY,question_id INTEGER,content TEXT,is_correct INTEGER,sort_order INTEGER);
            CREATE TABLE exam_sessions(id INTEGER PRIMARY KEY,status TEXT);
            CREATE TABLE exam_answers(id INTEGER PRIMARY KEY,exam_session_id INTEGER,question_id INTEGER,selected_option_id INTEGER,score REAL);
            INSERT INTO users VALUES(1,'java_expert@skillproof.test');
            INSERT INTO question_bank VALUES
                (1,1,'Kế thừa lớp trong Java?','multiple_choice'),
                (2,1,'List comprehension Python?','multiple_choice');
            INSERT INTO question_options VALUES
                (1,1,'extends',1,1),(2,1,'implements',0,2),(3,1,'import',0,3),
                (4,2,'[x]',1,1),(5,2,'(x)',0,2),(6,2,'{x}',0,3),
                (7,2,'[x]',1,1),(8,2,'(x)',0,2),(9,2,'{x}',0,3);
            INSERT INTO exam_sessions VALUES(1,'in_progress'),(2,'completed');
            INSERT INTO exam_answers VALUES(1,1,2,7,NULL),(2,2,2,4,10);
            CREATE TRIGGER completed_answers_locked
            BEFORE UPDATE OF selected_option_id ON exam_answers
            WHEN (SELECT status FROM exam_sessions WHERE id=OLD.exam_session_id)<>'in_progress'
            BEGIN SELECT RAISE(ABORT,'locked'); END;
        """)
        self.conn.commit()

    def test_repeated_seed_avoids_new_duplicates(self):
        for _ in range(3):
            _ensure_pk(self.conn, "question_options", {"question_id":1,"content":"extends","sort_order":1}, {"is_correct":1})
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM question_options WHERE question_id=1").fetchone()[0],3)

    def test_repair_preserves_answers_and_is_idempotent(self):
        self.assertEqual(repair(self.conn),(3,1))
        self.assertEqual(repair(self.conn),(0,0))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM question_options").fetchone()[0],6)
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT selected_option_id,score FROM exam_answers ORDER BY id")],[(4,None),(4,10)])

    def test_refuses_to_change_locked_answers(self):
        self.conn.execute("INSERT INTO exam_sessions VALUES(3,'completed')")
        self.conn.execute("INSERT INTO exam_answers VALUES(3,3,2,7,10)")
        self.conn.commit()
        with self.assertRaises(RuntimeError):
            repair(self.conn)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM question_options").fetchone()[0],9)
