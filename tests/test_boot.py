"""The First Mate at boot (#4): mate enable and disable, mate start --resume as the unit runs it, the message when it
stops (mate stopped, the unit's OnFailure=), the message when it misses its checks (mate overdue, the timer), and the
log they quote. systemctl and loginctl are fakes; nothing real is enabled."""
import json
import os
import signal
import socket
import subprocess
import sys
import time
import unittest

from helpers import MATE, REPO, World, posted
from test_commands import alive, wait_for

HOST = socket.gethostname()
UNITS = ['first-mate.service', 'first-mate-check.timer']


def message(call):
    return posted(call)['message']


def title(call):
    return posted(call)['title']


class Boot(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.procs = []

    def tearDown(self):
        for p in self.procs:
            if p.poll() is None:
                p.kill()
                p.communicate()
        self.w.close()

    def start(self, *args):
        r = self.w.run('start', '-d', *args)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def resume(self):
        p = subprocess.Popen([sys.executable, MATE, 'start', '--resume'], env=self.w.env, cwd=self.w.home,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.procs.append(p)
        return p

    def kill_watcher(self):
        pid = self.w.state()['pid']
        os.kill(pid, signal.SIGKILL)
        self.assertTrue(wait_for(lambda: not alive(pid)))

    # ---- mate enable, disable, and status ----
    def test_enable_enables_the_unit_and_the_timer_and_says_the_linger_command_where_off(self):
        self.w.write_units()
        r = self.w.run('enable', FAKE_LINGER='no')
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = self.w.systemd_calls()
        self.assertIn(['--user', 'daemon-reload'], calls)
        self.assertTrue(any(c[:2] == ['--user', 'enable'] and set(UNITS) <= set(c) for c in calls), calls)
        self.assertIn('loginctl enable-linger', r.stdout + r.stderr)

    def test_enable_with_linger_on_does_not_ask_for_it(self):
        self.w.write_units()
        r = self.w.run('enable', FAKE_LINGER='yes')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn('enable-linger', r.stdout + r.stderr)
        self.assertIn('boot', r.stdout)

    def test_enable_without_the_units_is_exit_2_and_names_install_sh(self):
        r = self.w.run('enable')
        self.assertEqual(r.returncode, 2)
        self.assertIn('install.sh', r.stderr)
        self.assertFalse(any('enable' in c for c in self.w.systemd_calls()))

    def test_enable_where_systemctl_fails_is_exit_1(self):
        self.w.write_units()
        r = self.w.run('enable', FAKE_SYSTEMD_FAIL='1')
        self.assertEqual(r.returncode, 1)

    def test_enable_where_linger_cannot_be_told_says_so(self):
        # review 6
        self.w.write_units()
        r = self.w.run('enable', FAKE_LINGER_FAIL='1')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn('linger is off', r.stdout)
        self.assertIn('loginctl show-user', r.stdout)

    def test_disable_disables_the_unit_and_the_timer(self):
        self.w.write_units()
        self.w.run('enable', FAKE_LINGER='yes')
        r = self.w.run('disable')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(any(c[:2] == ['--user', 'disable'] and set(UNITS) <= set(c)
                            for c in self.w.systemd_calls()))

    def test_status_says_whether_it_starts_at_boot(self):
        r = self.w.run('status')
        self.assertIn('starts at boot: no', r.stdout)
        self.w.write_units()
        self.w.run('enable', FAKE_LINGER='yes')
        r = self.w.run('status', FAKE_LINGER='yes')
        self.assertIn('starts at boot: yes', r.stdout)
        r = self.w.run('status', FAKE_LINGER='no')
        self.assertIn('loginctl enable-linger', r.stdout)

    # ---- mate start --resume, as the unit runs it ----
    def test_resume_with_the_state_off_does_not_start(self):
        self.start()
        self.w.run('stop')
        calls = len(self.w.tmux_calls())
        r = self.w.run('start', '--resume')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn('mate', self.w.windows()['work'])
        self.assertEqual(len(self.w.tmux_calls()), calls)
        self.assertFalse(self.w.state()['on'])

    def test_resume_with_no_state_does_not_start(self):
        r = self.w.run('start', '--resume')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.w.tmux_calls(), [])
        self.assertEqual(self.w.state(), {})

    def test_resume_after_a_reboot_starts_as_it_last_ran(self):
        self.start('--autonomy', 'watch', '--every', '7', '5')
        before = self.w.state()
        self.kill_watcher()
        self.w.set_windows({})   # the reboot: no tmux server, no session
        typed = len(self.w.typed())
        p = self.resume()
        self.assertTrue(wait_for(lambda: self.w.state().get('pid') == p.pid), self.w.state())
        self.assertTrue(wait_for(lambda: self.w.state().get('last_check')))
        self.assertIn('mate', self.w.windows()['work'])
        self.assertIn(f"Read {os.path.join(self.w.home, 'brief.md')} and run it.", self.w.typed()[typed:])
        st = self.w.state()
        self.assertEqual((st['issues'], st['autonomy'], st['every'], st['since']),
                         (['5'], 'watch', 7, before['since']))
        r = self.w.run('status')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('running since', r.stdout)
        p.send_signal(signal.SIGTERM)   # the unit stopped, as at a shutdown: the watch stays on for the next boot
        p.communicate(timeout=20)
        self.assertEqual(p.returncode, 143)
        self.assertTrue(self.w.state()['on'])

    def test_resume_where_the_window_is_there_only_watches(self):
        self.start('5')
        self.kill_watcher()
        typed, calls = len(self.w.typed()), len(self.w.tmux_calls())
        p = self.resume()
        self.assertTrue(wait_for(lambda: self.w.state().get('pid') == p.pid))
        self.assertTrue(wait_for(lambda: self.w.state().get('last_check')))
        self.assertEqual(self.w.windows()['work'].count('mate'), 1)
        self.assertFalse(any(x.startswith('Read ') for x in self.w.typed()[typed:]), self.w.typed()[typed:])
        self.assertFalse(any(c[0] in ('new-window', 'new-session') for c in self.w.tmux_calls()[calls:]))

    def test_resume_while_another_watcher_runs_does_nothing_and_is_no_failure(self):
        # review 1: a watcher of mate start -d runs; the unit started beside it must not fail into "stopped"
        self.start()
        pid, calls = self.w.state()['pid'], len(self.w.tmux_calls())
        r = self.w.run('start', '--resume')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('already on', r.stdout)
        self.assertEqual(self.w.state()['pid'], pid)
        self.assertEqual(len(self.w.tmux_calls()), calls)

    def test_resume_where_the_agent_was_started_but_not_briefed_briefs_it(self):
        # review 3: the unit killed during start_wait; the next run finds the window, but no brief was typed
        self.w.put_state({'on': True, 'since': time.time() - 60, 'started': time.time() - 60, 'issues': [],
                          'autonomy': 'recommend', 'pid': None, 'briefed': False})
        self.w.set_windows({'work': ['bash', 'mate']})
        p = self.resume()
        self.assertTrue(wait_for(lambda: self.w.state().get('last_check')))
        self.assertIn(f"Read {os.path.join(self.w.home, 'brief.md')} and run it.", self.w.typed())
        self.assertFalse(any('claude' in x for c in self.w.tmux_calls() for x in c), 'the agent started twice')
        self.assertTrue(self.w.state()['briefed'])
        p.send_signal(signal.SIGTERM)
        p.communicate(timeout=20)

    def test_resume_takes_no_other_arguments(self):
        self.assertEqual(self.w.run('start', '--resume', '5').returncode, 2)
        self.assertEqual(self.w.run('start', '--resume', '-d').returncode, 2)

    # ---- it says when it stops ----
    def test_stopped_pushes_the_host_since_when_and_the_last_lines_of_the_log(self):
        self.start()
        self.assertTrue(wait_for(lambda: self.w.state().get('last_check')))
        self.kill_watcher()
        r = self.w.run('stopped')
        self.assertEqual(r.returncode, 0, r.stderr)
        (call,) = self.w.curl_calls()
        self.assertIn(HOST, title(call))
        self.assertIn('stopped', title(call))
        m = message(call)
        self.assertIn(HOST, m)
        self.assertRegex(m, r'since \d{4}-\d\d-\d\d \d\d:\d\d')
        self.assertIn('no change', m)   # the last check, from the log
        self.assertEqual(posted(call)['url'], f'https://github.com/{REPO}/pulls')

    def write_log(self, *lines):
        os.makedirs(os.path.dirname(self.w.state_path()), exist_ok=True)
        with open(os.path.join(os.path.dirname(self.w.state_path()), 'log'), 'w') as f:
            f.writelines(x + '\n' for x in lines)

    def test_stopped_is_one_line_the_reason_first_and_the_newest_of_the_log_kept(self):
        self.w.put_state({'on': True, 'since': time.time() - 7200, 'pid': None})
        self.write_log(*(f'line {i}' for i in range(9)))
        self.assertEqual(self.w.run('stopped').returncode, 0)
        m = message(self.w.curl_calls()[0])
        self.assertEqual(m, ' '.join(m.split()))
        self.assertTrue(m.startswith(f'The First Mate stopped, and its restarts are spent. On {HOST}, on since '), m)
        self.assertLess(m.index('the unit failed'), m.index('line 8'))   # stopped writes a line itself
        self.assertLess(m.index('line 8'), m.index('line 5'))
        self.assertNotIn('line 4', m)

    def test_a_long_log_is_cut_to_what_bosun_takes(self):
        self.w.put_state({'on': True, 'since': time.time() - 7200, 'pid': None})
        self.write_log(*['\U0001f6a2"\\\x1b' * 200] * 5)
        self.assertEqual(self.w.run('stopped').returncode, 0)
        m = message(self.w.curl_calls()[0])
        self.assertIn(len(m), (499, 500))   # a space before the … is dropped
        self.assertTrue(m.endswith('…'))
        self.assertTrue(m.startswith('The First Mate stopped'), m)
        self.assertNotIn('\x1b', m)

    def test_stopped_says_since_when_the_watch_is_on_and_since_when_this_run(self):
        now = time.time()
        self.w.put_state({'on': True, 'since': now - 7200, 'started': now - 600, 'issues': [], 'pid': None})
        self.assertEqual(self.w.run('stopped').returncode, 0)
        m = message(self.w.curl_calls()[0])
        self.assertIn(f"on since {time.strftime('%Y-%m-%d %H:%M', time.localtime(now - 7200))}", m)
        self.assertIn(f"this run since {time.strftime('%Y-%m-%d %H:%M', time.localtime(now - 600))}", m)

    def test_stopped_sends_once_until_a_check_is_made_again(self):
        # review 2: a unit that fails again and again sends one message, not one per failure
        now = time.time()
        self.w.put_state({'on': True, 'since': now - 7200, 'started': now - 600, 'tried': now - 900, 'pid': None})
        self.w.run('stopped')
        st = self.w.state()
        st['started'] = now - 60   # restarted by the timer, failed again, no check made
        self.w.put_state(st)
        self.w.run('stopped')
        self.assertEqual(len(self.w.curl_calls()), 1)
        st['tried'] = now - 30     # a check was made since: a new stop is a new message
        self.w.put_state(st)
        self.w.run('stopped')
        self.assertEqual(len(self.w.curl_calls()), 2)

    def test_stopped_sends_again_where_the_push_failed(self):
        # review 5
        self.w.put_state({'on': True, 'since': time.time() - 7200, 'pid': None})
        self.assertEqual(self.w.run('stopped', FAKE_CURL_FAIL='1').returncode, 1)
        self.assertEqual(self.w.run('stopped').returncode, 0)
        self.assertEqual(len(self.w.curl_calls()), 2)

    def test_stopped_after_mate_stop_sends_nothing(self):
        self.start()
        self.w.run('stop')
        r = self.w.run('stopped')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.w.curl_calls(), [])

    def test_the_window_gone_push_names_the_host_and_since_when(self):
        self.start()
        self.assertTrue(wait_for(lambda: self.w.state().get('last_check')))
        self.w.set_windows({'work': ['bash']})
        self.w.run('check')
        calls = [c for c in self.w.curl_calls() if 'window' in title(c)]
        self.assertEqual(len(calls), 1, self.w.curl_calls())
        self.assertIn(HOST, message(calls[0]))
        self.assertNotIn('\n', message(calls[0]))
        self.assertEqual(posted(calls[0])['url'], f'https://github.com/{REPO}/pulls')
        self.assertRegex(message(calls[0]), r'since \d{4}-\d\d-\d\d \d\d:\d\d')

    def test_the_log_holds_the_start_the_checks_and_the_stop(self):
        self.start()
        self.assertTrue(wait_for(lambda: self.w.state().get('last_check')))
        self.w.run('stop')
        log = self.w.log()
        self.assertIn('start', log)
        self.assertIn('no change', log)
        self.assertIn('stop', log.splitlines()[-1])

    # ---- it says when it misses its checks ----
    def overdue_state(self, ago, started_ago=None, on=True):
        now = time.time()
        self.w.put_state({'on': on, 'since': now - 7200, 'started': now - (started_ago or ago), 'issues': [],
                          'autonomy': 'recommend', 'pid': None, 'last_check': now - ago, 'tried': now - ago,
                          'result': 'no change', 'seen': None, 'last': None})

    def test_overdue_sends_one_message_and_restarts_the_service(self):
        self.overdue_state(13 * 60)   # more than three intervals of 4 minutes
        for _ in range(3):
            r = self.w.run('overdue', 'first-mate.service')
            self.assertEqual(r.returncode, 0, r.stderr)
        (call,) = self.w.curl_calls()
        self.assertIn(HOST, title(call))
        self.assertIn('missed', title(call))
        self.assertNotIn('\n', message(call))
        self.assertEqual(posted(call)['url'], f'https://github.com/{REPO}/pulls')
        self.assertIn(['--user', 'restart', 'first-mate.service'], self.w.systemd_calls())

    def test_overdue_sends_one_message_across_restarts_that_make_no_check(self):
        # review 2: each restart is a new run, but the checks missed are the same
        self.overdue_state(20 * 60)
        self.w.run('overdue', 'first-mate.service')
        st = self.w.state()
        st['started'] = time.time() - 14 * 60
        self.w.put_state(st)
        self.w.run('overdue', 'first-mate.service')
        self.assertEqual(len(self.w.curl_calls()), 1)
        self.assertEqual(self.w.systemd_calls().count(['--user', 'restart', 'first-mate.service']), 2)

    def test_overdue_sends_again_where_the_push_failed(self):
        # review 5
        self.overdue_state(13 * 60)
        self.assertEqual(self.w.run('overdue', 'first-mate.service', FAKE_CURL_FAIL='1').returncode, 1)
        self.assertEqual(self.w.run('overdue', 'first-mate.service').returncode, 0)
        self.assertEqual(len(self.w.curl_calls()), 2)

    def test_overdue_ends_a_held_watcher_the_unit_did_not_start(self):
        # review 1: a watcher of mate start -d held with kill -STOP: the restart alone would leave it holding the watch
        self.start()
        self.assertTrue(wait_for(lambda: self.w.state().get('last_check')))
        st = self.w.state()
        pid = st['pid']
        os.kill(pid, signal.SIGSTOP)
        ago = time.time() - 13 * 60
        st.update(last_check=ago, tried=ago, started=ago)
        self.w.put_state(st)
        r = self.w.run('overdue', 'first-mate.service')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(wait_for(lambda: not alive(pid)), 'the held watcher is still there')
        self.assertTrue(self.w.state()['on'])
        self.assertEqual(len(self.w.curl_calls()), 1)
        self.assertIn(['--user', 'restart', 'first-mate.service'], self.w.systemd_calls())

    def other_process(self):
        p = subprocess.Popen(['sleep', '60'])
        self.procs.append(p)
        return p

    def test_overdue_never_kills_a_process_that_is_not_mate(self):
        # second review A: the watcher died uncleanly and its pid went to another process
        p = self.other_process()
        self.overdue_state(13 * 60)
        st = self.w.state()
        st.update(pid=p.pid, boot=None)
        self.w.put_state(st)
        self.w.run('overdue', 'first-mate.service')
        time.sleep(0.5)
        self.assertIsNone(p.poll(), 'overdue killed a process that is not mate')

    def test_stop_never_signals_a_process_that_is_not_mate(self):
        p = self.other_process()
        self.w.put_state({'on': True, 'since': time.time() - 60, 'issues': [], 'pid': p.pid})
        self.assertEqual(self.w.run('stop').returncode, 0)
        time.sleep(0.5)
        self.assertIsNone(p.poll(), 'mate stop signalled a process that is not mate')

    def test_resume_takes_over_where_the_pid_is_another_process(self):
        p = self.other_process()
        self.w.put_state({'on': True, 'since': time.time() - 60, 'issues': [], 'autonomy': 'recommend',
                          'pid': p.pid, 'briefed': True})
        self.w.set_windows({'work': ['bash', 'mate']})
        r = self.resume()
        self.assertTrue(wait_for(lambda: self.w.state().get('pid') == r.pid), self.w.state())
        r.send_signal(signal.SIGTERM)
        r.communicate(timeout=20)

    def test_overdue_is_quiet_while_the_checks_are_on_time(self):
        self.overdue_state(5 * 60)
        r = self.w.run('overdue', 'first-mate.service')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.w.curl_calls(), [])
        self.assertEqual(self.w.systemd_calls(), [])

    def test_overdue_is_quiet_just_after_a_start(self):
        self.overdue_state(3 * 3600, started_ago=60)   # the last check before the reboot, the start a minute ago
        self.w.run('overdue', 'first-mate.service')
        self.assertEqual(self.w.curl_calls(), [])
        self.assertEqual(self.w.systemd_calls(), [])

    def test_overdue_after_mate_stop_sends_nothing(self):
        self.overdue_state(3600, on=False)
        r = self.w.run('overdue', 'first-mate.service')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.w.curl_calls(), [])
        self.assertEqual(self.w.systemd_calls(), [])

    def test_overdue_needs_the_unit(self):
        self.assertEqual(self.w.run('overdue').returncode, 2)


class OwnServer(unittest.TestCase):
    """mate acts on its own tmux server alone, the one of its socket, as at boot: never the one that $TMUX names when
    it is run inside another server's window, and never a whole server or session."""
    OTHER = {'watchbill': ['home', 'first-mate-4'], 'work': ['bash', 'mate']}

    def setUp(self):
        self.w = World()
        self.other = os.path.join(self.w.home, 'other')
        os.makedirs(self.other)
        with open(os.path.join(self.other, 'windows.json'), 'w') as f:
            json.dump(self.OTHER, f)
        self.inside = {'TMUX': f'{self.other}/default,4242,0'}   # run from a window of the other server

    def tearDown(self):
        self.w.close()

    def other_windows(self):
        with open(os.path.join(self.other, 'windows.json')) as f:
            return json.load(f)

    def test_start_inside_another_server_opens_the_window_in_its_own(self):
        r = self.w.run('start', '-d', '5', **self.inside)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('mate', self.w.windows()['work'])
        self.assertEqual(self.other_windows(), self.OTHER)

    def test_stop_inside_another_server_leaves_its_sessions_alone(self):
        self.assertEqual(self.w.run('start', '-d', '5').returncode, 0)
        r = self.w.run('stop', **self.inside)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn('mate', self.w.windows()['work'])
        self.assertEqual(self.other_windows(), self.OTHER)

    def test_it_never_kills_a_server_or_a_session(self):
        self.assertEqual(self.w.run('start', '-d', '5', **self.inside).returncode, 0)
        self.w.run('check', **self.inside)
        self.w.run('stop', **self.inside)
        self.assertEqual(self.w.run('start', '-d', **self.inside).returncode, 0)
        # a watcher killed, as at a reboot; then resumed, and ended by a signal as at a shutdown
        os.kill(self.w.state()['pid'], signal.SIGKILL)
        p = subprocess.Popen([sys.executable, MATE, 'start', '--resume'], env=dict(self.w.env, **self.inside),
                             cwd=self.w.home, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertTrue(wait_for(lambda: self.w.state().get('pid') == p.pid))
        p.send_signal(signal.SIGTERM)
        p.communicate(timeout=20)
        self.w.run('stop', **self.inside)
        kills = [c for c in self.w.tmux_calls() if c[0].startswith('kill-') and c[0] != 'kill-window']
        self.assertEqual(kills, [])
        self.assertTrue(all(c[c.index('-t') + 1] == 'work:mate' for c in self.w.tmux_calls() if c[0] == 'kill-window'))
        self.assertEqual(self.other_windows(), self.OTHER)


if __name__ == '__main__':
    unittest.main()
