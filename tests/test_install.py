"""install.sh into a temporary HOME: it links mate into ~/.local/bin and the skill into the agent's skills, again and
again with the same result, and never over a file that is not its own link."""
import os
import shutil
import subprocess
import tempfile
import unittest

from helpers import FAKES, ROOT

INSTALL = os.path.join(ROOT, 'install.sh')


class Install(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix='mate-install-')
        self.bin = os.path.join(self.home, '.local', 'bin', 'mate')
        self.skill = os.path.join(self.home, '.claude', 'skills', 'first-mate')
        self.units = os.path.join(self.home, '.config', 'systemd', 'user')
        self.systemd = os.path.join(self.home, 'systemd-enabled')

    def tearDown(self):
        shutil.rmtree(self.home)

    def install(self, *args, **extra):
        env = {k: v for k, v in os.environ.items() if not k.startswith('XDG_') and k != 'TMUX'}
        env.update(HOME=self.home, PATH=FAKES + os.pathsep + os.environ.get('PATH', ''), FAKE_SYSTEMD=self.systemd)
        env.update(extra)
        return subprocess.run(['bash', INSTALL, *args], capture_output=True, text=True, env=env, timeout=30)

    def test_installs_mate_and_links_the_skill(self):
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(os.readlink(self.bin), os.path.join(ROOT, 'mate'))
        self.assertEqual(os.readlink(self.skill), os.path.join(ROOT, 'skill'))
        self.assertTrue(os.path.isfile(os.path.join(self.skill, 'SKILL.md')))

    def test_it_is_idempotent(self):
        self.assertEqual(self.install().returncode, 0)
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(os.readlink(self.bin), os.path.join(ROOT, 'mate'))
        self.assertEqual(os.readlink(self.skill), os.path.join(ROOT, 'skill'))

    def test_another_skills_folder(self):
        other = os.path.join(self.home, 'agent', 'skills')
        r = self.install('--skills', other)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(os.readlink(os.path.join(other, 'first-mate')), os.path.join(ROOT, 'skill'))
        self.assertFalse(os.path.lexists(self.skill))

    def test_it_never_overwrites_a_foreign_file_or_link(self):
        os.makedirs(os.path.dirname(self.bin))
        with open(self.bin, 'w') as f:
            f.write('mine\n')
        os.makedirs(os.path.dirname(self.skill))
        os.symlink('/elsewhere', self.skill)
        r = self.install()
        self.assertEqual(r.returncode, 1)
        self.assertIn(self.bin, r.stderr)
        with open(self.bin) as f:
            self.assertEqual(f.read(), 'mine\n')
        self.assertEqual(os.readlink(self.skill), '/elsewhere')

    def test_used_wrongly_is_exit_2(self):
        self.assertEqual(self.install('--colour').returncode, 2)
        self.assertEqual(self.install('--skills').returncode, 2)

    # ---- the units of #4 ----
    def unit(self, name, base=None):
        with open(os.path.join(base or self.units, name)) as f:
            return f.read()

    def test_it_writes_the_units_and_enables_none(self):
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stderr)
        mate = os.path.join(self.home, '.local', 'bin', 'mate')
        s = self.unit('first-mate.service')
        self.assertIn(f'ExecStart={mate} start --resume', s)
        for line in ('Restart=on-failure', 'OnFailure=first-mate-stopped.service', 'KillMode=process',
                     'RestartForceExitStatus=143', 'SuccessExitStatus=143', 'WantedBy=default.target',
                     'StartLimitIntervalSec=600', 'StartLimitBurst=5', 'WorkingDirectory=%h',
                     f'Environment="PATH={FAKES}'):
            self.assertIn(line, s)
        self.assertIn(f'ExecStart={mate} stopped', self.unit('first-mate-stopped.service'))
        self.assertIn(f'ExecStart={mate} overdue first-mate.service', self.unit('first-mate-check.service'))
        t = self.unit('first-mate-check.timer')
        self.assertIn('OnUnitActiveSec=2min', t)
        self.assertIn('OnBootSec=5min', t)
        self.assertIn('WantedBy=timers.target', t)
        self.assertFalse(os.path.exists(self.systemd + '.log'), 'install.sh called systemctl')
        self.assertFalse(os.path.exists(os.path.join(self.units, 'default.target.wants')))

    def test_the_units_go_under_xdg_config_home(self):
        conf = os.path.join(self.home, 'conf')
        r = self.install(XDG_CONFIG_HOME=conf)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('start --resume', self.unit('first-mate.service', os.path.join(conf, 'systemd', 'user')))
        self.assertFalse(os.path.exists(self.units))

    def test_it_rewrites_its_own_units_and_never_a_foreign_one(self):
        self.assertEqual(self.install().returncode, 0)
        own = os.path.join(self.units, 'first-mate.service')
        with open(own, 'a') as f:
            f.write('# an old line\n')
        foreign = os.path.join(self.units, 'first-mate-check.timer')
        with open(foreign, 'w') as f:
            f.write('[Timer]\nOnCalendar=daily\n')
        r = self.install()
        self.assertEqual(r.returncode, 1)
        self.assertIn(foreign, r.stderr)
        self.assertNotIn('an old line', self.unit('first-mate.service'))
        self.assertEqual(self.unit('first-mate-check.timer'), '[Timer]\nOnCalendar=daily\n')


    def test_no_units_where_mate_is_not_linked(self):
        # review 7: the units would run a foreign ~/.local/bin/mate at boot
        os.makedirs(os.path.dirname(self.bin))
        with open(self.bin, 'w') as f:
            f.write('#!/bin/sh\n')
        r = self.install()
        self.assertEqual(r.returncode, 1)
        self.assertFalse(os.path.exists(self.units))

    def test_no_units_where_the_home_folder_cannot_be_written_in_a_unit(self):
        # review 7: ExecStart would split a home folder with a space
        home = os.path.join(self.home, 'a home')
        os.makedirs(home)
        r = self.install(HOME=home)
        self.assertEqual(r.returncode, 1)
        self.assertIn('unit', r.stderr)
        self.assertFalse(os.path.exists(os.path.join(home, '.config', 'systemd')))

    def test_no_units_where_path_has_a_quote_or_a_backslash(self):
        r = self.install(PATH=FAKES + os.pathsep + '/usr/bin:/bin:/a"b')
        self.assertEqual(r.returncode, 1)
        self.assertFalse(os.path.exists(self.units))


if __name__ == '__main__':
    unittest.main()
