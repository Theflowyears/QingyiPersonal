"""A live window and a continuous observation are separate pieces of evidence."""

import unittest

from desktop.qq_native.session_health import classify_view, update


class SessionHealthTests(unittest.TestCase):
    def test_login_and_offline_controls_take_precedence_over_cached_navigation(self):
        main = [("消息", "toggle button"), ("联系人", "toggle button"), ("空间", "push button")]

        def classify(rows, complete=True):
            return classify_view({"complete": complete, "catalog": [{"name": n, "role": r} for n, r in rows]})

        self.assertEqual(classify(main), "signed_in_surface")
        self.assertEqual(classify(main, complete=False), "unverified_surface")
        self.assertEqual(classify(main + [("网络连接异常", "static")]), "signed_in_surface")
        self.assertEqual(classify(main + [("网络连接异常", "alert")]), "offline_notice")
        self.assertEqual(classify(main + [("二维码", "image"), ("账密登录", "static")]), "login_required")

    def test_unobserved_interval_ends_the_streak_without_inventing_a_disconnect(self):
        first = update({}, "signed_in_surface", "20:100", epoch="boot", wall=1000, mono=3, max_gap=25)
        next_ = update(first, "signed_in_surface", "20:100", epoch="boot", wall=1015, mono=18, max_gap=25)
        self.assertEqual(next_["signed_in_streak_s"], 15)
        unknown = update(next_, "observation_unavailable", "20:100", epoch="boot", wall=1030, mono=33, max_gap=25)
        self.assertEqual(unknown["confirmed_interruptions"], 0)
        self.assertEqual(unknown["unknown_samples"], 1)
        later = update(unknown, "signed_in_surface", "20:100", epoch="boot", wall=1060, mono=63, max_gap=25)
        self.assertEqual(later["signed_in_streak_s"], 0)
        self.assertEqual(later["longest_observed_s"], 15)
        self.assertEqual(later["sampling_gaps"], 1)

    def test_relogin_with_same_pid_and_new_start_time_is_a_new_session(self):
        def observe(old, phase, process, time):
            return update(old, phase, process, epoch="boot", wall=1000 + time, mono=time, max_gap=25)

        signed = observe({}, "signed_in_surface", "20:100", 1)
        disconnected = observe(signed, "login_required", "20:100", 15)
        self.assertEqual(disconnected["confirmed_interruptions"], 1)
        self.assertEqual(disconnected["last_interruption_at"], 1015)
        self.assertEqual(disconnected["last_interruption_reason"], "login_required")
        waiting = observe(disconnected, "login_required", "20:100", 30)
        self.assertEqual(waiting["confirmed_interruptions"], 1)
        recovered = observe(waiting, "signed_in_surface", "20:150", 44)
        self.assertEqual(recovered["process_changes"], 1)
        self.assertEqual(recovered["signed_in_streak_s"], 0)
        self.assertEqual(recovered["signed_in_since"], 1044)
        self.assertEqual(recovered["confirmed_recoveries"], 1)
        self.assertEqual(recovered["last_recovery_at"], 1044)
        still_online = observe(recovered, "signed_in_surface", "20:150", 59)
        self.assertEqual(still_online["confirmed_recoveries"], 1)
