"""回归锁：账本行被删掉重建时，影子消费者不能被唯一约束卡死。

线上事故（2026-11-17 22:53 起，停摆 24 小时）：

    [情感影子] 本轮失败，保留游标与状态
    IntegrityError: UNIQUE constraint failed: shadow_event.event_id

失败 4297 次、游标停在 8345、积压 455 条、心跳 85730 秒没动。
起因是账本里的行被删除后重建：SQLite 复用 rowid，而 event.id 是内容寻址的，
重建出来的事件 id 与影子库里那条相同 → 直接 INSERT 撞 UNIQUE →
`except` 保留游标 → 下一轮从同一行重来，永远前进不了。

这条测试复刻那个现场：同 id、新 rowid，第二次 tick 必须正常跳过并推进游标。
"""
import os
import sqlite3
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BOT = os.path.join(ROOT, "bot")
if BOT not in sys.path:
    sys.path.insert(0, BOT)


class ShadowIdempotent(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="shadow_idem_")
        self._saved = {k: os.environ.get(k) for k in
                       ("DATA_DIR", "PERSONA_DATA_DIR", "EMOTION_SHADOW_ENABLED")}
        os.environ["DATA_DIR"] = os.path.join(self.root, "data")
        os.environ.pop("PERSONA_DATA_DIR", None)          # 走 DATA_DIR/persona 的默认口径
        os.environ["EMOTION_SHADOW_ENABLED"] = "1"
        os.makedirs(os.path.join(os.environ["DATA_DIR"], "persona"), exist_ok=True)
        import self_model
        import emotion_shadow
        self.sm = self_model
        self.es = emotion_shadow
        self.cog = os.path.join(os.environ["DATA_DIR"], "persona", "cognition.db")

    def tearDown(self):
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def _rebuild(self, event_id):
        """删掉这一行再用同样的值重新插入：id 不变，rowid 变（复刻重建现场）。"""
        con = sqlite3.connect(self.cog)
        cols = [r[1] for r in con.execute("PRAGMA table_info(event)")]
        row = con.execute("SELECT * FROM event WHERE id=?", (event_id,)).fetchone()
        self.assertIsNotNone(row, "前置条件：事件应存在")
        con.execute("DELETE FROM event WHERE id=?", (event_id,))
        con.execute("INSERT INTO event (%s) VALUES (%s)" %
                    (",".join(cols), ",".join("?" * len(cols))), row)
        con.commit()
        new_rowid = con.execute("SELECT rowid FROM event WHERE id=?", (event_id,)).fetchone()[0]
        con.close()
        return new_rowid

    def test_rebuilt_event_does_not_wedge_consumer(self):
        def add(text, ts, dedupe):
            return self.sm.record_event("group_message", ts=ts, session="group:1",
                                        actor_qq="2", visibility="group",
                                        payload={"text": text}, dedupe=dedupe)

        # 水位要造对，两次踩坑换来的：
        # ① 重建的行必须落在游标**之上**，否则消费者读不到，bug 复现不出来；
        # ② 又不能重建游标所在的那一行，那会触发「源已被截断」的另一道守卫。
        add("先来一句", 1000, "a0")
        self.es.tick()                                   # 建 run，游标停在 rowid 1
        eid = add("要被重建的一句", 1001, "a1")
        self.es.tick()                                   # 消费 a1，游标 2
        add("垫一句把 rowid 顶上去", 1002, "a2")
        self.es.tick()                                   # 消费 a2，游标 3

        new_rowid = self._rebuild(eid)                   # a1 被重建到末尾（id 不变）
        self.assertGreater(new_rowid, 3, "重建后的行应落在游标之上")

        second = self.es.tick()                          # 修复前：IntegrityError
        self.assertTrue(second.get("running"), second)

        con = sqlite3.connect(self.es.shadow_path())
        cursor = con.execute("SELECT cursor FROM shadow_run").fetchone()[0]
        n = con.execute("SELECT COUNT(*) FROM shadow_event").fetchone()[0]
        con.close()
        self.assertGreaterEqual(cursor, new_rowid, "游标没有推过去，下一轮还会撞同一行")
        # 已经算过的事件不再记一条：a1、a2 各一次，重建的那条不该多加
        self.assertEqual(2, n)


if __name__ == "__main__":
    unittest.main()
