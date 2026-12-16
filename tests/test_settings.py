"""The settings: one file of the person's, read by a small reader of a flat YAML subset (scalars, flow lists and block
lists); what it does not understand is refused, with the line and never the value."""
import os
import tempfile
import unittest

from helpers import CONFIG, TOPIC, World, load_mate

mate = load_mate()


class Reader(unittest.TestCase):
    def test_scalars_flow_lists_and_block_lists(self):
        got = mate.parse_yaml("a: one\nb: [x, 'y z', \"w\"]\n# a comment\nc:\n  - p\n  - q  # trailing\n\nd: 'it''s'\n")
        self.assertEqual(got, {'a': 'one', 'b': ['x', 'y z', 'w'], 'c': ['p', 'q'], 'd': "it's"})

    def test_an_empty_flow_list(self):
        self.assertEqual(mate.parse_yaml('a: []\n'), {'a': []})

    def test_what_it_does_not_understand_is_refused_with_its_line(self):
        for text in ('a: &x 1\n', 'a: *x\n', 'a: !!str 1\n', 'a: {b: 1}\n', 'a: |\n  text\n', 'a: >\n  text\n',
                     '<<: x\n', 'a: 1\na: 2\n', '---\na: 1\n', 'a:\n  b: 1\n', '  a: 1\n', 'a: [x, [y]]\n',
                     'a: [x\n', 'a\n', 'a:\n', 'a: b: c\n', '\ta: 1\n', "a: 'open\n", 'a: [x, {y: 1}]\n'):
            with self.assertRaises(mate.SettingsError, msg=repr(text)) as e:
                mate.parse_yaml(text)
            self.assertRegex(str(e.exception), r'line \d+', repr(text))


class Settings(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, 'config.yml')

    def write(self, text):
        with open(self.path, 'w') as f:
            f.write(text)

    def test_a_good_file_with_its_defaults(self):
        self.write('repositories: [example/repo]\nowner: example-owner\nbot: example-bot\nagent: [claude]\n'
                   'brief: /tmp/brief.md\n')
        s = mate.read_settings(self.path)
        self.assertEqual(s['repositories'], ['example/repo'])
        self.assertEqual(s['interval'], 4)
        self.assertEqual(s['autonomy'], 'recommend')
        self.assertEqual(s['tmux_session'], 'mate')
        self.assertEqual(s['ntfy_server'], 'https://ntfy.sh')
        self.assertIsNone(s['ntfy_topic'])
        self.assertEqual(s['agent'], ['claude'])
        self.assertEqual(s['start_wait'], 15)
        self.assertIsNone(s['workdir'])

    def test_the_test_settings_are_read_and_the_brief_path_expanded(self):
        self.write(CONFIG)
        s = mate.read_settings(self.path)
        self.assertEqual(s['agent'], ['claude', '--model', 'opus'])
        self.assertEqual(s['brief'], os.path.expanduser('~/brief.md'))
        self.assertEqual(s['ntfy_topic'], TOPIC)
        self.assertEqual(s['tmux_session'], 'work')

    def test_the_workdir_is_expanded(self):
        self.write(CONFIG + 'workdir: ~/projects/one\n')
        self.assertEqual(mate.read_settings(self.path)['workdir'], os.path.expanduser('~/projects/one'))

    def test_a_missing_file_is_refused(self):
        with self.assertRaises(mate.SettingsError) as e:
            mate.read_settings(self.path)
        self.assertIn('no settings', str(e.exception))

    def test_bad_values_are_refused(self):
        base = {'repositories': '[example/repo]', 'owner': 'example-owner', 'bot': 'example-bot',
                'agent': '[claude]', 'brief': '/tmp/b.md'}
        bad = [('interval', '1'), ('interval', '31'), ('interval', 'four'), ('autonomy', 'all'),
               ('repositories', 'example/repo'), ('repositories', '[not-a-repo]'), ('repositories', '[]'),
               ('agent', '[]'), ('agent', 'claude'), ('owner', '[a, b]'), ('ntfy_server', 'ftp://x'),
               ('colour', 'blue'), ('start_wait', '-1'),
               ('workdir', 'projects/one'), ('workdir', '[/a, /b]')]
        for key, value in bad:
            d = dict(base, **{key: value})
            self.write(''.join(f'{k}: {v}\n' for k, v in d.items()))
            with self.assertRaises(mate.SettingsError, msg=f'{key}: {value}'):
                mate.read_settings(self.path)
        for key in base:
            self.write(''.join(f'{k}: {v}\n' for k, v in base.items() if k != key))
            with self.assertRaises(mate.SettingsError, msg=f'without {key}'):
                mate.read_settings(self.path)

    def test_a_refusal_never_says_the_value(self):
        self.write(f'repositories: [example/repo]\nowner: o\nbot: b\nagent: [c]\nbrief: /b\nntfy_topic: [{TOPIC}]\n')
        with self.assertRaises(mate.SettingsError) as e:
            mate.read_settings(self.path)
        self.assertNotIn(TOPIC, str(e.exception))
        self.write(f'ntfy_topic: &{TOPIC}\n')
        with self.assertRaises(mate.SettingsError) as e:
            mate.read_settings(self.path)
        self.assertNotIn(TOPIC, str(e.exception))


class Where(unittest.TestCase):
    def test_xdg_config_home_and_xdg_state_home_are_honoured(self):
        w = World(config=None)
        try:
            os.makedirs(os.path.join(w.home, 'cfg', 'first-mate'))
            with open(os.path.join(w.home, 'cfg', 'first-mate', 'config.yml'), 'w') as f:
                f.write(CONFIG)
            r = w.run('status', XDG_CONFIG_HOME=os.path.join(w.home, 'cfg'), XDG_STATE_HOME=os.path.join(w.home, 'st'))
            self.assertEqual(r.returncode, 1, r.stderr)   # set up, not running
            self.assertIn('off', r.stdout)
        finally:
            w.close()

    def test_no_settings_is_exit_2_with_a_clear_error(self):
        w = World(config=None)
        try:
            for cmd in (['start'], ['status'], ['check'], ['stop']):
                r = w.run(*cmd)
                self.assertEqual(r.returncode, 2, cmd)
                self.assertIn('config.yml', r.stderr)
        finally:
            w.close()

    def test_refused_yaml_is_exit_2(self):
        w = World(config=CONFIG + 'extra: &anchor x\n')
        try:
            r = w.run('status')
            self.assertEqual(r.returncode, 2)
            self.assertIn('line 14', r.stderr)
        finally:
            w.close()


if __name__ == '__main__':
    unittest.main()
