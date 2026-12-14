"""mate start, stop, status, check and notify, run as processes with fake tmux, gh and curl in a temporary HOME."""
import os
import signal
import subprocess
import sys
import time
import unittest

from helpers import MATE, REPO, TOPIC, World, comment, pr


def alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:   # a zombie of ours is gone too
        with open(f'/proc/{pid}/stat') as f:
            return f.read().split(')')[-1].split()[0] != 'Z'
    except OSError:
        return True


def wait_for(cond, limit=10):
    end = time.time() + limit
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return cond()


class Commands(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.out = []

    def tearDown(self):
        self.w.close()

    def run_mate(self, *args, **extra):
        r = self.w.run(*args, **extra)
        self.out += [r.stdout, r.stderr]
        return r

    def start(self, *args):
        r = self.run_mate('start', '-d', *args)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    # ---- start ----
    def test_start_opens_the_window_starts_the_agent_and_types_the_brief(self):
        r = self.start('--autonomy', 'watch', '5')
        self.assertIn('mate', self.w.windows()['work'])
        calls = self.w.tmux_calls()
        typed = [c for c in calls if c[0] == 'send-keys']
        self.assertEqual(typed[0][-2:], ['claude --model opus', 'Enter'])
        brief = os.path.join(self.w.home, 'brief.md')
        self.assertIn(f'Read {brief} and run it.', self.w.typed())
        st = self.w.state()
        self.assertTrue(st['on'])
        self.assertEqual(st['issues'], ['5'])
        self.assertEqual(st['autonomy'], 'watch')
        self.assertTrue(alive(st['pid']))
        self.assertIn('on', r.stdout)

    def test_start_opens_the_tmux_session_where_it_is_not_there(self):
        self.w.set_windows({})
        self.start()
        self.assertEqual(self.w.windows(), {'work': ['mate']})

    def test_start_is_refused_where_the_window_is_open(self):
        self.w.set_windows({'work': ['bash', 'mate']})
        r = self.run_mate('start', '-d')
        self.assertEqual(r.returncode, 1)
        self.assertIn('already open', r.stderr)
        self.assertEqual(self.w.typed(), [])
        self.assertEqual(self.w.state(), {})

    def test_start_is_refused_while_on(self):
        self.start()
        self.w.set_windows({'work': ['bash']})   # the window closed by hand, the watcher still runs
        r = self.run_mate('start', '-d')
        self.assertEqual(r.returncode, 1)
        self.assertIn('already on', r.stderr)

    def test_start_used_wrongly_or_not_set_up_is_exit_2(self):
        for args in (['--every', '1'], ['--every'], ['--autonomy', 'all'], ['five'], ['example/repo#x'],
                     ['--colour']):
            r = self.run_mate('start', '-d', *args)
            self.assertEqual(r.returncode, 2, args)
        os.remove(os.path.join(self.w.home, 'brief.md'))
        r = self.run_mate('start', '-d')
        self.assertEqual(r.returncode, 2)
        self.assertIn('brief', r.stderr)
        self.assertEqual(self.w.state(), {})

    def test_the_watcher_types_each_change_with_the_prefix(self):
        self.w.set_gh({'prs': {REPO: [pr(2, mergeable='CONFLICTING')]}})
        self.start()
        self.assertTrue(wait_for(lambda: f'[mate] {REPO}#2 CONFLICTING' in self.w.typed()), self.w.typed())

    def test_start_in_the_foreground_runs_until_ended_and_then_stops(self):
        p = subprocess.Popen([sys.executable, MATE, 'start'], env=self.w.env, cwd=self.w.home,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            self.assertTrue(wait_for(lambda: self.w.state().get('pid') == p.pid))
            self.assertTrue(wait_for(lambda: self.w.state().get('last_check')))
            p.send_signal(signal.SIGTERM)
            out, err = p.communicate(timeout=20)
        finally:
            if p.poll() is None:
                p.kill()
        self.assertEqual(p.returncode, 0, err)
        self.assertFalse(self.w.state()['on'])
        self.assertNotIn('mate', self.w.windows()['work'])
        self.assertIn('/exit', self.w.typed())

    # ---- stop ----
    def test_stop_ends_the_watcher_sends_exit_and_marks_off(self):
        self.start()
        pid = self.w.state()['pid']
        r = self.run_mate('stop')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(wait_for(lambda: not alive(pid)))
        self.assertIn('/exit', self.w.typed())
        self.assertNotIn('mate', self.w.windows()['work'])
        st = self.w.state()
        self.assertFalse(st['on'])
        self.assertIn('until', st)

    def test_stop_while_off_is_refused(self):
        r = self.run_mate('stop')
        self.assertEqual(r.returncode, 1)

    # ---- status ----
    def test_status_says_not_running_then_running_since_then_off(self):
        r = self.run_mate('status')
        self.assertEqual(r.returncode, 1)
        self.assertIn('First Mate: off', r.stdout)
        self.start()
        r = self.run_mate('status')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertRegex(r.stdout, r'First Mate: running since \d{4}-\d\d-\d\d \d\d:\d\d')
        self.assertIn('autonomy: recommend', r.stdout)
        self.run_mate('stop')
        r = self.run_mate('status')
        self.assertEqual(r.returncode, 1)
        self.assertIn('First Mate: off', r.stdout)

    def test_status_says_when_the_watcher_is_gone(self):
        self.start()
        pid = self.w.state()['pid']
        os.kill(pid, signal.SIGKILL)
        self.assertTrue(wait_for(lambda: not alive(pid)))
        r = self.run_mate('status')
        self.assertEqual(r.returncode, 1)
        self.assertIn('watcher is not running', r.stdout)

    def test_status_says_the_last_change_and_what_is_left_for_the_person(self):
        self.start()
        self.assertTrue(wait_for(lambda: self.w.state().get('last_check')))
        ask = comment(1, 'example-bot', '[decide] q1: which way', '2099-01-01T00:00:00Z')
        self.w.set_gh({'prs': {REPO: [pr(3, draft=False, approved=True), pr(4)]},
                       'commented': [[REPO, 7]], 'comments': {f'{REPO}#7': [ask]}})
        r = self.run_mate('check')
        self.assertEqual(r.returncode, 0, r.stderr)
        r = self.run_mate('status')
        self.assertIn(f'last change:', r.stdout)
        self.assertIn(f'[mate] new pull request {REPO}#4', r.stdout)
        self.assertIn('left for you:', r.stdout)
        self.assertIn(f'{REPO}#7 https://github.com/{REPO}/issues/7#c1', r.stdout)
        self.assertIn(f'{REPO}#3 https://github.com/{REPO}/pull/3', r.stdout)
        self.assertNotIn(f'{REPO}#4 https', r.stdout)

    # ---- check ----
    def test_check_types_the_changes_now(self):
        self.start()
        self.assertTrue(wait_for(lambda: self.w.state().get('last_check')))
        self.w.set_gh({'prs': {REPO: [pr(1, mergeable='CONFLICTING')]}})
        r = self.run_mate('check')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f'[mate] new pull request {REPO}#1', self.w.typed())
        self.assertIn(f'[mate] {REPO}#1 CONFLICTING', r.stdout)

    def test_check_while_off_is_refused(self):
        self.assertEqual(self.run_mate('check').returncode, 1)

    def test_unknown_command_is_exit_2(self):
        self.assertEqual(self.run_mate('dance').returncode, 2)
        self.assertEqual(self.run_mate().returncode, 2)

    # ---- the push, and the topic kept secret ----
    def test_notify_pushes_with_the_topic_on_standard_input_only(self):
        r = self.run_mate('notify', 'Decide: #7', 'which way', 'https://example.org/7')
        self.assertEqual(r.returncode, 0, r.stderr)
        (call,) = self.w.curl_calls()
        self.assertIn(f'https://ntfy.sh/{TOPIC}', call['stdin'])
        self.assertNotIn(TOPIC, ' '.join(call['args']))
        self.assertIn('Title: Decide: #7', call['args'])
        self.assertIn('Click: https://example.org/7', call['args'])
        self.assertIn('which way', call['args'])

    def test_notify_without_a_topic_is_refused(self):
        with open(self.w.conf) as f:
            text = f.read()
        with open(self.w.conf, 'w') as f:
            f.write(text.replace(f'ntfy_topic: {TOPIC}\n', ''))
        r = self.run_mate('notify', 't', 'm', 'u')
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.w.curl_calls(), [])

    def test_the_watcher_pushes_a_pr_ready_for_the_person(self):
        self.start()
        self.assertTrue(wait_for(lambda: self.w.state().get('last_check')))
        self.w.set_gh({'prs': {REPO: [pr(3, draft=False, approved=True)]}})
        self.run_mate('check')
        titles = [a for c in self.w.curl_calls() for a in c['args'] if a.startswith('Title: ')]
        self.assertIn(f'Title: Ready: {REPO}#3', titles)

    def test_the_topic_never_appears_in_any_output_or_the_state(self):
        self.start('5')
        self.assertTrue(wait_for(lambda: self.w.state().get('last_check')))
        self.w.set_gh({'prs': {REPO: [pr(3, draft=False, approved=True)]}})
        self.run_mate('check', FAKE_CURL_FAIL='1')
        self.run_mate('notify', 't', 'm', 'u', FAKE_CURL_FAIL='1')
        self.run_mate('status')
        self.run_mate('stop')
        self.run_mate('status')
        self.run_mate('start', '--every', '99')
        self.assertTrue(any('push' in x for x in self.out), self.out)   # the failed push was said
        for x in self.out:
            self.assertNotIn(TOPIC, x)
        with open(self.w.state_path()) as f:
            self.assertNotIn(TOPIC, f.read())

    # ---- review of PR #2 ----
    def test_f1_the_watcher_with_gh_failing_does_not_call_gh_again_before_the_interval(self):
        self.w.set_gh({'fail': 1})
        self.start()
        self.assertTrue(wait_for(lambda: 'failed' in (self.w.state().get('result') or '')))
        time.sleep(2)
        with open(self.w.gh_table + '.log') as f:
            calls = f.read().splitlines()
        self.assertEqual(len(calls), 1, calls[:5])

    def test_f2_a_message_starting_with_at_reaches_curl_as_data(self):
        r = self.run_mate('notify', 'Decide: #7', '@owner which way', 'https://example.org/7')
        self.assertEqual(r.returncode, 0, r.stderr)
        (call,) = self.w.curl_calls()
        self.assertNotIn('--data-binary', call['args'])
        i = call['args'].index('--data-raw')
        self.assertEqual(call['args'][i + 1], '@owner which way')

    def test_f3_a_signal_during_start_wait_stops_cleanly(self):
        with open(self.w.conf) as f:
            text = f.read()
        with open(self.w.conf, 'w') as f:
            f.write(text.replace('start_wait: 0', 'start_wait: 5'))
        for sig in (signal.SIGTERM, signal.SIGHUP):
            self.w.set_windows({'work': ['bash']})
            p = subprocess.Popen([sys.executable, MATE, 'start'], env=self.w.env, cwd=self.w.home,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                self.assertTrue(wait_for(lambda: 'mate' in self.w.windows()['work']))
                time.sleep(0.3)
                p.send_signal(sig)
                out, err = p.communicate(timeout=20)
            finally:
                if p.poll() is None:
                    p.kill()
            self.assertEqual(p.returncode, 0, (sig, err))
            self.assertFalse(self.w.state()['on'], sig)
            self.assertNotIn('mate', self.w.windows()['work'], sig)


if __name__ == '__main__':
    unittest.main()
