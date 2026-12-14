"""install.sh into a temporary HOME: it links mate into ~/.local/bin and the skill into the agent's skills, again and
again with the same result, and never over a file that is not its own link."""
import os
import shutil
import subprocess
import tempfile
import unittest

from helpers import ROOT

INSTALL = os.path.join(ROOT, 'install.sh')


class Install(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix='mate-install-')
        self.bin = os.path.join(self.home, '.local', 'bin', 'mate')
        self.skill = os.path.join(self.home, '.claude', 'skills', 'first-mate')

    def tearDown(self):
        shutil.rmtree(self.home)

    def install(self, *args):
        env = dict(os.environ, HOME=self.home)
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


if __name__ == '__main__':
    unittest.main()
