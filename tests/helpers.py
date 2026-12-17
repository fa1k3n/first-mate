"""What the tests share: mate loaded as a module, and a world of its own for each test: a temporary HOME with its
settings, fake tmux, gh and curl first on PATH, and a way to run mate as a process in it. Nothing real is asked."""
import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MATE = os.path.join(ROOT, 'mate')
FAKES = os.path.join(ROOT, 'tests', 'fakes')
BOSUN = 'http://bosun.example:8484'
TOKEN = 'example-token+/=.~'
REPO = 'example/repo'
OTHER = 'example/other'

CONFIG = f"""# the settings of a test
repositories: [{REPO}, {OTHER}]
interval: 4
owner: example-owner
bot: example-bot
agent:
  - claude
  - --model
  - opus
tmux_session: work
brief: ~/brief.md
start_wait: 0
bosun_url: {BOSUN}
bosun_token: {TOKEN}
"""


def load_mate():
    loader = importlib.machinery.SourceFileLoader('mate', MATE)
    spec = importlib.util.spec_from_loader('mate', loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def pr(n, mergeable='MERGEABLE', draft=True, checks=('SUCCESS',), approved=False, repo=REPO):
    return {'number': n, 'isDraft': draft, 'mergeable': mergeable, 'url': f'https://github.com/{repo}/pull/{n}',
            'statusCheckRollup': [{'__typename': 'CheckRun', 'status': 'COMPLETED', 'conclusion': c} for c in checks],
            'latestReviews': [{'author': {'login': 'example-bot'}, 'state': 'APPROVED'}] if approved else []}


def comment(i, login, body, at, repo=REPO, n=7):
    return {'id': i, 'login': login, 'body': body, 'url': f'https://github.com/{repo}/issues/{n}#c{i}', 'at': at}


def curl_config(text):
    r"""What curl reads in a config of lines `name = "value"`, by its manual: in quotes, \\, \", \t, \n, \r and \v are
    escapes, and a backslash before any other letter is dropped. A list of (name, value)."""
    out = []
    for line in text.rstrip('\n').split('\n'):
        m = re.fullmatch(r'([a-z-]+) = "((?:[^"\\]|\\.)*)"', line)
        if not m:
            raise AssertionError(f'not a line of a curl config: {line!r}')
        out.append((m.group(1), re.sub(r'\\(.)', lambda x: {'t': '\t', 'n': '\n', 'r': '\r', 'v': '\v'}.get(
            x.group(1), x.group(1)), m.group(2))))
    return out


def posted(call):
    """What a call of curl posts: its body, read as JSON."""
    (body,) = [v for k, v in curl_config(call['stdin']) if k == 'data-raw']
    return json.loads(body)


class World:
    """A temporary HOME with the settings, the fakes on PATH, and the tmux session `work` with no window `mate`."""

    def __init__(self, config=CONFIG, brief=True):
        self.home = tempfile.mkdtemp(prefix='mate-test-')
        self.tmux = os.path.join(self.home, 'tmux')
        os.makedirs(self.tmux)
        self.conf = os.path.join(self.home, '.config', 'first-mate', 'config.yml')
        if config is not None:
            os.makedirs(os.path.dirname(self.conf))
            with open(self.conf, 'w') as f:
                f.write(config)
        if brief:
            with open(os.path.join(self.home, 'brief.md'), 'w') as f:
                f.write('the brief\n')
        self.gh_table = os.path.join(self.home, 'gh.json')
        self.curl = os.path.join(self.home, 'curl.log')
        self.systemd = os.path.join(self.home, 'systemd-enabled')
        self.units = os.path.join(self.home, '.config', 'systemd', 'user')
        self.set_gh({})
        self.set_windows({'work': ['bash']})
        # never the tmux server these tests run in: TMUX would name it before any TMUX_TMPDIR
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(('XDG_', 'FAKE_')) and k != 'TMUX'}
        self.env.update(HOME=self.home, PATH=FAKES + os.pathsep + os.environ.get('PATH', ''), TMUX_TMPDIR=self.tmux,
                        FAKE_TMUX_DIR=self.tmux, FAKE_GH=self.gh_table, FAKE_CURL=self.curl,
                        FAKE_SYSTEMD=self.systemd)

    def close(self):
        st = self.state()
        pid = st.get('pid')
        if isinstance(pid, int) and pid > 1:
            try:
                os.kill(pid, 15)
                os.kill(pid, 18)   # SIGCONT: a watcher held with SIGSTOP ends too
            except OSError:
                pass
            # its stop writes into the home: removed before it ends, the home would come back
            end = time.time() + 10
            while time.time() < end and os.path.exists(f'/proc/{pid}'):
                try:
                    with open(f'/proc/{pid}/stat') as f:
                        if f.read().rsplit(')', 1)[-1].split()[0] == 'Z':
                            break
                except OSError:
                    break
                time.sleep(0.05)
        shutil.rmtree(self.home, ignore_errors=True)

    def set_conf(self, line):
        """One line more in the settings."""
        with open(self.conf, 'a') as f:
            f.write(line + '\n')

    def opened_in(self):
        """The folder of each window opened (-c), in order; None where none was named."""
        return [c[c.index('-c') + 1] if '-c' in c else None for c in self.tmux_calls()
                if c[0] in ('new-window', 'new-session')]

    def drop_conf(self, key):
        """The settings without this key."""
        with open(self.conf) as f:
            lines = f.readlines()
        with open(self.conf, 'w') as f:
            f.writelines(x for x in lines if not x.startswith(f'{key}:'))

    def posts(self):
        """What was posted to Bosun, in order: each its title, message and url."""
        return [posted(c) for c in self.curl_calls()]

    def set_gh(self, table):
        with open(self.gh_table, 'w') as f:
            json.dump(table, f)

    def set_windows(self, w):
        with open(os.path.join(self.tmux, 'windows.json'), 'w') as f:
            json.dump(w, f)

    def windows(self):
        with open(os.path.join(self.tmux, 'windows.json')) as f:
            return json.load(f)

    def tmux_calls(self):
        try:
            with open(os.path.join(self.tmux, 'calls.log')) as f:
                return [json.loads(x) for x in f]
        except OSError:
            return []

    def typed(self):
        """The lines typed into the window mate, in order (send-keys -l)."""
        return [c[-1] for c in self.tmux_calls() if c[0] == 'send-keys' and '-l' in c]

    def curl_calls(self):
        try:
            with open(self.curl) as f:
                return [json.loads(x) for x in f]
        except OSError:
            return []

    def systemd_calls(self):
        try:
            with open(self.systemd + '.log') as f:
                return [json.loads(x) for x in f]
        except OSError:
            return []

    def write_units(self):
        """The unit files, as install.sh writes them, but empty: mate enable looks only for their being there."""
        os.makedirs(self.units, exist_ok=True)
        for u in ('first-mate.service', 'first-mate-stopped.service', 'first-mate-check.service',
                  'first-mate-check.timer'):
            with open(os.path.join(self.units, u), 'w') as f:
                f.write('# Written by first-mate install.sh\n')

    def log(self):
        try:
            with open(os.path.join(self.home, '.local', 'state', 'first-mate', 'log')) as f:
                return f.read()
        except OSError:
            return ''

    def put_state(self, st):
        os.makedirs(os.path.dirname(self.state_path()), exist_ok=True)
        with open(self.state_path(), 'w') as f:
            json.dump(st, f)

    def state_path(self):
        return os.path.join(self.home, '.local', 'state', 'first-mate', 'state.json')

    def state(self):
        try:
            with open(self.state_path()) as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def run(self, *args, timeout=30, cwd=None, **extra):
        env = dict(self.env, **extra)
        return subprocess.run([sys.executable, MATE, *args], capture_output=True, text=True, env=env,
                              timeout=timeout, cwd=cwd or self.home)
