"""The settings: one file of the person's, read by a small reader of a flat YAML subset (scalars, flow lists and block
lists); what it does not understand is refused, with the line and never the value."""
import os
import tempfile
import unittest

from helpers import BOSUN, CONFIG, TOKEN, World, load_mate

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
        self.assertIsNone(s['bosun_url'])
        self.assertIsNone(s['bosun_token'])
        self.assertEqual(s['agent'], ['claude'])
        self.assertEqual(s['start_wait'], 15)
        self.assertIsNone(s['workdir'])

    def test_the_test_settings_are_read_and_the_brief_path_expanded(self):
        self.write(CONFIG)
        s = mate.read_settings(self.path)
        self.assertEqual(s['agent'], ['claude', '--model', 'opus'])
        self.assertEqual(s['brief'], os.path.expanduser('~/brief.md'))
        self.assertEqual((s['bosun_url'], s['bosun_token']), (BOSUN, TOKEN))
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
               ('agent', '[]'), ('agent', 'claude'), ('owner', '[a, b]'),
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

    def bosun(self, *lines):
        """The settings of a file with these lines for Bosun."""
        self.write(CONFIG.split('bosun_url:')[0] + ''.join(x + '\n' for x in lines))
        return mate.read_settings(self.path)

    def test_the_address_of_bosun_loses_its_trailing_slash(self):
        for given, read in (('http://192.0.2.7:8484/', 'http://192.0.2.7:8484'),
                            ('https://b.example', 'https://b.example'),
                            ('https://b.example/bosun//', 'https://b.example/bosun'),
                            ('http://[2001:db8::1]:8484', 'http://[2001:db8::1]:8484')):
            self.assertEqual(self.bosun(f'bosun_url: {given}')['bosun_url'], read)

    def test_a_wrong_address_of_bosun_is_refused_and_not_said(self):
        for url in ('ftp://b.example', 'b.example', 'https://', 'https://secret@b.example',
                    'https://u:secret@b.example',
                    "'https://b.example/a\"b'", "'https://b.example/a\\b'", "'https://b.example/a b'",
                    'https://b.example/?secret', "'https://b.example/#secret'", 'https://b.example:port',
                    'https://b.example/å', '[https://b.example]', 'https://b.example/{a,b}'):
            with self.assertRaises(mate.SettingsError, msg=url) as e:
                self.bosun(f'bosun_url: {url}')
            self.assertIn('bosun_url: an http or https address', str(e.exception))
            self.assertNotIn('b.example', str(e.exception))
            self.assertNotIn('secret', str(e.exception))

    def test_a_token_that_a_header_or_curl_would_misread_is_refused_and_not_said(self):
        for token in ("'secret one'", "'secret\"one'", "'secret\\one'", 'secreté', '[secret]', "'secret\tone'", "''"):
            with self.assertRaises(mate.SettingsError, msg=token) as e:
                self.bosun(f'bosun_url: {BOSUN}', f'bosun_token: {token}')
            self.assertIn('bosun_token: ', str(e.exception))
            self.assertNotIn('secret', str(e.exception))
        with self.assertRaises(mate.SettingsError) as e:
            self.bosun(f'bosun_url: {BOSUN}', 'bosun_token: &secret')
        self.assertNotIn('secret', str(e.exception))

    def test_an_address_without_a_token_is_still_read(self):
        s = self.bosun(f'bosun_url: {BOSUN}')
        self.assertEqual((s['bosun_url'], s['bosun_token']), (BOSUN, None))

    def test_the_old_keys_are_read_over_whatever_their_values(self):
        self.assertEqual(len(mate.OLD_KEYS), 2)
        for old in mate.OLD_KEYS:
            for value in ('one', ' one', ' [a, b]', ' &x y', ' {a: b}', " 'open", '', ' # nothing', '\n  - a\n- b: c',
                          '\n  a: b\n\tc: d', ' |\n  text', f' a\n{old}: b'):
                s = self.bosun(f'{old}:{value}', f'bosun_url: {BOSUN}')
                self.assertNotIn(old, s)
                self.assertEqual(s['bosun_url'], BOSUN, repr(value))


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
            self.assertIn('line 15', r.stderr)
        finally:
            w.close()


if __name__ == '__main__':
    unittest.main()
