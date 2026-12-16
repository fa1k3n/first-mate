"""Where the window opens and whether the agent started (#3): the folder of the window (workdir:, or the one mate start
is run in), kept for mate start --resume; and no brief typed where the agent is not running."""
import contextlib
import io
import os
import pty
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock

from helpers import MATE, World, load_mate
from test_commands import alive, wait_for

mate = load_mate()
REFUSES = "Claude Code didn't start because this folder isn't trusted"


class Start(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.here = self.folder('here')

    def tearDown(self):
        self.w.close()

    def folder(self, name):
        p = os.path.join(os.path.realpath(self.w.home), name)
        os.makedirs(p, exist_ok=True)
        return p

    def start(self, **kw):
        r = self.w.run('start', '-d', **dict({'cwd': self.here}, **kw))
        self.assertEqual(r.returncode, 0, r.stderr)

    def kill_watcher(self):
        pid = self.w.state()['pid']
        os.kill(pid, signal.SIGKILL)
        self.assertTrue(wait_for(lambda: not alive(pid)))

    def resume(self):
        """mate start --resume from the home folder, as the unit runs it, until it watches; then a signal."""
        typed = len(self.w.typed())
        p = subprocess.Popen([sys.executable, MATE, 'start', '--resume'], env=self.w.env, cwd=self.w.home,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            self.assertTrue(wait_for(lambda: any(x.startswith('Read ') for x in self.w.typed()[typed:])
                                     or p.poll() is not None))
            p.send_signal(signal.SIGTERM)
            out, err = p.communicate(timeout=20)
        finally:
            if p.poll() is None:
                p.kill()
        self.assertEqual(p.returncode, 143, err)

    # ---- the folder of the window ----
    def test_the_window_opens_in_the_folder_of_mate_start(self):
        self.start()
        self.assertEqual(self.w.opened_in(), [self.here])

    def test_the_window_opens_in_the_workdir(self):
        there = self.folder('there')
        self.w.set_conf('workdir: ~/there')
        self.start(HOME=os.path.realpath(self.w.home))
        self.assertEqual(self.w.opened_in(), [there])

    def test_a_new_session_opens_in_the_folder_too(self):
        self.w.set_windows({})
        self.start()
        self.assertEqual(self.w.opened_in(), [self.here])

    def test_a_folder_with_a_hash_is_not_read_as_a_tmux_format(self):
        self.start(cwd=self.folder('c#{x}'))
        self.assertEqual(self.w.opened_in(), [os.path.join(os.path.realpath(self.w.home), 'c##{x}')])

    def test_a_hash_before_a_bracket_is_kept_as_tmux_keeps_it(self):
        # review f2: tmux reads ## as # but leaves a run of # before a [ as it is
        self.start(cwd=self.folder('a#[b#'))
        self.assertEqual(self.w.opened_in(), [os.path.join(os.path.realpath(self.w.home), 'a#[b##')])

    @unittest.skipIf(os.getuid() == 0, 'root enters any folder')
    def test_a_folder_that_cannot_be_entered_is_refused(self):
        # review f3
        shut = self.folder('shut')
        self.w.set_conf(f'workdir: {shut}')
        os.chmod(shut, 0o600)
        r = self.w.run('start', '-d')
        self.assertEqual(r.returncode, 2)
        self.assertEqual(self.w.tmux_calls(), [])
        self.w.put_state({'on': True, 'since': time.time() - 60, 'issues': [], 'autonomy': 'recommend', 'pid': None})
        r = self.w.run('start', '--resume', timeout=10)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.w.opened_in(), [])

    def test_a_workdir_that_is_not_a_folder_is_exit_2(self):
        # tmux would open the window in the home folder and say nothing
        self.w.set_conf('workdir: ~/nowhere')
        r = self.w.run('start', '-d')
        self.assertEqual(r.returncode, 2)
        self.assertIn('workdir', r.stderr)
        self.assertEqual(self.w.tmux_calls(), [])
        self.assertEqual(self.w.state(), {})

    def test_resume_opens_the_window_in_the_folder_of_mate_start(self):
        self.start()
        self.kill_watcher()
        self.w.set_windows({})
        self.resume()
        self.assertEqual(self.w.opened_in(), [self.here, self.here])

    def test_resume_opens_the_window_in_the_workdir_where_it_is_set(self):
        self.start()
        self.kill_watcher()
        self.w.set_windows({})
        self.w.set_conf(f"workdir: {self.folder('there')}")
        self.resume()
        self.assertEqual(self.w.opened_in(), [self.here, self.folder('there')])

    def test_resume_where_the_folder_is_gone_opens_nothing(self):
        self.start()
        self.kill_watcher()
        self.w.set_windows({})
        os.rmdir(self.here)
        r = self.w.run('start', '--resume')
        self.assertEqual(r.returncode, 1)
        self.assertIn(self.here, r.stderr)
        self.assertEqual(len(self.w.opened_in()), 1)
        self.assertTrue(self.w.state()['on'])

    # ---- the agent started, or not ----
    def test_where_the_agent_exits_at_once_nothing_is_typed_and_start_ends_with_1(self):
        for args in (['start', '-d'], ['start']):
            r = self.w.run(*args, FAKE_AGENT_EXITS=REFUSES)
            self.assertEqual(r.returncode, 1, args)
            self.assertIn('agent', r.stderr)
            self.assertIn(REFUSES, r.stderr)       # why, in the agent's own words
            self.assertEqual(self.w.typed(), [])
            self.assertEqual(self.w.windows(), {'work': ['bash']})   # so that the next mate start is not refused
            st = self.w.state()
            self.assertFalse(st['on'])
            self.assertIsNone(st['pid'])
            self.assertIn('agent', self.w.log())
        self.start()

    def test_where_the_brief_ends_the_agent_at_its_question_start_ends_with_1(self):
        # Claude Code in a folder not trusted waits at its question, "No, exit" chosen: the Enter of the brief ends it
        r = self.w.run('start', '-d', FAKE_AGENT_ASKS=REFUSES)
        self.assertEqual(r.returncode, 1)
        self.assertIn(REFUSES, r.stderr)
        self.assertEqual(len(self.w.typed()), 1)   # the brief, to the question; nothing to the shell after it
        self.assertEqual(self.w.windows(), {'work': ['bash']})
        self.assertFalse(self.w.state()['on'])

    def test_resume_where_the_brief_ends_the_agent_at_its_question_ends_with_1(self):
        self.w.put_state({'on': True, 'since': time.time() - 60, 'issues': [], 'autonomy': 'recommend', 'pid': None})
        r = self.w.run('start', '--resume', FAKE_AGENT_ASKS=REFUSES, timeout=10)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.w.windows(), {'work': ['bash']})
        self.assertTrue(self.w.state()['on'])

    def test_a_mate_stop_meanwhile_is_not_said_as_an_agent_that_did_not_start(self):
        # review f4
        with open(self.w.conf) as f:
            text = f.read()
        with open(self.w.conf, 'w') as f:
            f.write(text.replace('start_wait: 0', 'start_wait: 2'))
        p = subprocess.Popen([sys.executable, MATE, 'start', '-d'], env=self.w.env, cwd=self.here,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertTrue(wait_for(lambda: 'mate' in self.w.windows()['work']))
        self.assertEqual(self.w.run('stop').returncode, 0)
        out, err = p.communicate(timeout=20)
        self.assertEqual(p.returncode, 1)
        self.assertIn('mate stop', err)
        self.assertNotIn('not running', err + self.w.log())
        self.assertEqual(self.w.typed(), ['/exit'])

    def test_a_mate_stop_before_the_window_is_there_leaves_no_window(self):
        # second review f7: the stop found no window to close, and the start opened it after
        s = dict(mate.DEFAULTS, tmux_session='work')
        with unittest.mock.patch.dict(os.environ, self.w.env):
            self.w.put_state({'on': False})
            self.w.set_windows({'work': ['bash', 'mate']})
            with contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertFalse(mate.not_started(s, 'the agent is not running'))
        self.assertIn('mate stop', err.getvalue())
        self.assertEqual(self.w.windows(), {'work': ['bash']})

    def test_resume_where_the_agent_exits_at_once_types_nothing_and_ends_with_1(self):
        # the watch stays on and the window is closed: the unit's next restart tries again, then OnFailure= says it
        self.w.put_state({'on': True, 'since': time.time() - 60, 'issues': [], 'autonomy': 'recommend', 'pid': None})
        r = self.w.run('start', '--resume', FAKE_AGENT_EXITS=REFUSES)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.w.typed(), [])
        self.assertEqual(self.w.windows(), {'work': ['bash']})
        self.assertTrue(self.w.state()['on'])

    def test_resume_types_no_brief_into_a_window_left_with_its_shell(self):
        self.w.put_state({'on': True, 'since': time.time() - 60, 'issues': [], 'autonomy': 'recommend', 'pid': None,
                          'briefed': False})
        self.w.set_windows({'work': ['bash', 'mate']})
        r = self.w.run('start', '--resume', FAKE_AGENT_EXITS=REFUSES)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.w.typed(), [])
        self.assertEqual(self.w.windows(), {'work': ['bash']})


class InFront(unittest.TestCase):
    """Whether something runs in front of a window's shell: asked of a real shell on a terminal of its own."""

    def test_a_shell_alone_and_an_agent_that_is_a_shell_script(self):
        d = tempfile.mkdtemp()
        agent = os.path.join(d, 'agent')
        with open(agent, 'w') as f:
            f.write('#!/bin/bash\nsleep 30\necho\n')   # its name to tmux is bash, as the shell's
        os.chmod(agent, 0o755)
        pid, fd = pty.fork()
        if pid == 0:
            os.execvp('bash', ['bash', '--norc', '--noprofile', '-i'])
        try:
            self.assertTrue(wait_for(lambda: mate.in_front(pid) is False))
            os.write(fd, agent.encode() + b'\n')
            self.assertTrue(wait_for(lambda: mate.in_front(pid) is True))
            os.write(fd, b'\x03')
            self.assertTrue(wait_for(lambda: mate.in_front(pid) is False))
        finally:
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
            os.close(fd)
            shutil.rmtree(d)

    def test_a_shell_started_by_the_shell_is_not_the_agent(self):
        # review f1: a start-up file that starts another shell without exec
        pid, fd = pty.fork()
        if pid == 0:
            os.execvp('bash', ['bash', '--norc', '--noprofile', '-i'])
        inner = None
        try:
            self.assertTrue(wait_for(lambda: mate.in_front(pid) is False))
            os.write(fd, b'bash --norc\n')
            kids = f'/proc/{pid}/task/{pid}/children'

            def child():
                with open(kids) as f:
                    return f.read().split()
            self.assertTrue(wait_for(child))
            inner = int(child()[0])

            def shell():
                with open(f'/proc/{inner}/cmdline', 'rb') as f:
                    return f.read() == b'bash\0--norc\0'
            self.assertTrue(wait_for(shell))
            time.sleep(0.5)
            self.assertIs(mate.in_front(pid), False)
            os.write(fd, b'sleep 30\n')
            self.assertTrue(wait_for(lambda: mate.in_front(pid) is True))
        finally:
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
            os.close(fd)   # the terminal hangs up: what ran on it ends

    def in_a_shell(self, lines, want):
        """in_front of a real interactive shell, two seconds after the lines were typed to it."""
        pid, fd = pty.fork()
        if pid == 0:
            os.execvp('bash', ['bash', '--norc', '--noprofile', '-i'])
        try:
            self.assertTrue(wait_for(lambda: mate.in_front(pid) is False))
            os.write(fd, lines)
            time.sleep(2)
            self.assertIs(mate.in_front(pid), want)
        finally:
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
            os.close(fd)

    def test_an_agent_run_in_a_subshell_is_the_agent(self):
        # second review f5: the subshell has the command line of its shell, a bare one
        self.in_a_shell(b'myagent() { (cd / && sleep 30; echo bye); }; myagent\n', True)

    def test_a_shell_started_with_the_value_of_an_option_is_not_the_agent(self):
        # second review f6
        self.in_a_shell(b'bash --rcfile /dev/null -O extglob\n', False)

    def test_where_it_cannot_be_told(self):
        self.assertIsNone(mate.in_front(0))


if __name__ == '__main__':
    unittest.main()
