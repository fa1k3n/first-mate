"""The watcher's change lines: what a check reads with gh, and what it says. The first check says only what needs
acting on; a later one what changed. Where the window is not there, nothing is sent and the change is kept."""
import time
import unittest
from unittest import mock

from helpers import OTHER, REPO, World, comment, load_mate, pr

mate = load_mate()
NOW = 1_800_000_000
SINCE = NOW - 3600


def iso(t):
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(t))


class Watch(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.env = mock.patch.dict('os.environ', self.w.env, clear=True)
        self.env.start()
        self.settings = mate.read_settings(self.w.conf)

    def tearDown(self):
        self.env.stop()
        self.w.close()

    def begin(self, issues=('5',)):
        st = mate.begin({}, list(issues), SINCE, self.settings)
        mate.save(st)

    def check(self, table, window=True, t=NOW):
        self.w.set_gh(table)
        return mate.check(self.settings, window, t)

    def test_the_first_check_says_only_what_needs_acting_on(self):
        self.begin()
        lines = self.check({'prs': {REPO: [pr(1), pr(2, mergeable='CONFLICTING'), pr(3, checks=('FAILURE',))]}})
        self.assertEqual(lines, [f'{REPO}#2 CONFLICTING', f'{REPO}#3 checks red'])

    def test_a_later_check_says_what_changed(self):
        self.begin()
        self.check({'prs': {REPO: [pr(1)]}})
        lines = self.check({'prs': {REPO: [pr(1, draft=False, approved=True)], OTHER: [pr(4, repo=OTHER)]}})
        self.assertEqual(lines, [f'{REPO}#1 ready for review', f'{REPO}#1 approved by example-bot',
                                 f'new pull request {OTHER}#4'])
        self.assertEqual(self.check({'prs': {OTHER: [pr(4, repo=OTHER)]}}), [f'{REPO}#1 no longer open'])
        self.assertEqual(self.check({'prs': {OTHER: [pr(4, repo=OTHER)]}}), [])

    def test_a_pr_turning_conflicting_and_back(self):
        self.begin()
        self.check({'prs': {REPO: [pr(1)]}})
        self.assertEqual(self.check({'prs': {REPO: [pr(1, mergeable='CONFLICTING')]}}), [f'{REPO}#1 CONFLICTING'])
        self.assertEqual(self.check({'prs': {REPO: [pr(1)]}}), [f'{REPO}#1 merges again'])

    def test_red_checks_and_green_again(self):
        self.begin()
        self.check({'prs': {REPO: [pr(1, checks=('IN_PROGRESS',))]}})
        self.assertEqual(self.check({'prs': {REPO: [pr(1, checks=('SUCCESS', 'FAILURE'))]}}), [f'{REPO}#1 checks red'])
        self.assertEqual(self.check({'prs': {REPO: [pr(1)]}}), [f'{REPO}#1 checks green'])

    def test_an_awaited_issue_closed(self):
        self.begin(['5', f'{OTHER}#6'])
        self.assertEqual(self.check({}), [])
        lines = self.check({'issues': {f'{REPO}#5': 'CLOSED', f'{OTHER}#6': 'CLOSED'}})
        self.assertEqual(lines, [f'{REPO}#5 closed', f'{OTHER}#6 closed'])

    def test_a_new_issue(self):
        self.begin()
        old = {'number': 8, 'url': 'u8', 'createdAt': iso(SINCE - 10)}
        self.assertEqual(self.check({'new': {REPO: [old]}}), [])
        new = {'number': 9, 'url': 'u9', 'createdAt': iso(SINCE + 10)}
        self.assertEqual(self.check({'new': {REPO: [old, new]}}), [f'new issue {REPO}#9'])

    def test_a_decide_answered_by_the_owner_and_not_by_another_account(self):
        self.begin()
        ask = comment(1, 'example-bot', '[decide] q1: which way\nDecide …', iso(SINCE + 10))
        table = {'commented': [[REPO, 7]], 'comments': {f'{REPO}#7': [ask]}}
        self.assertEqual(self.check(table), [])
        other = comment(2, 'someone-else', 'b', iso(SINCE + 20))
        table['comments'][f'{REPO}#7'].append(other)
        self.assertEqual(self.check(table), [])
        answer = comment(3, 'example-owner', 'q1 b', iso(SINCE + 30))
        table['comments'][f'{REPO}#7'].append(answer)
        self.assertEqual(self.check(table), [f'answer by example-owner on {REPO}#7: {answer["url"]}'])
        st = mate.load()
        self.assertEqual([q['answered'] for q in st['seen']['questions']], [True])

    def test_the_search_asks_for_the_bots_comments_in_the_repositories(self):
        self.begin()
        self.check({})
        with open(self.w.gh_table + '.log') as f:
            calls = f.read()
        self.assertIn(f'repo:{REPO} repo:{OTHER} commenter:example-bot', calls)

    def test_with_the_window_gone_nothing_is_sent_and_the_change_is_kept(self):
        self.begin()
        self.check({'prs': {REPO: [pr(1)]}})
        table = {'prs': {REPO: [pr(1, mergeable='CONFLICTING')]}}
        self.assertEqual(self.check(table, window=False), [])
        self.assertIn('not there', mate.load()['result'])
        self.assertEqual(self.check(table, window=False), [])
        self.assertEqual(self.check(table, window=True), [f'{REPO}#1 CONFLICTING'])
        self.assertEqual(self.check(table, window=True), [])

    def test_a_failing_gh_sends_nothing_and_says_why(self):
        self.begin()
        self.assertEqual(self.check({'fail': 1}), [])
        self.assertIn('failed', mate.load()['result'])

    def test_a_check_is_due_at_the_interval(self):
        st = mate.begin({}, [], SINCE, self.settings)
        self.assertTrue(mate.due(st, NOW, self.settings))
        st['last_check'] = NOW - 60
        self.assertFalse(mate.due(st, NOW, self.settings))
        st['last_check'] = NOW - 4 * 60
        self.assertTrue(mate.due(st, NOW, self.settings))
        st = mate.begin({}, [], SINCE, self.settings, every=10)
        st['last_check'] = NOW - 4 * 60
        self.assertFalse(mate.due(st, NOW, self.settings))

    # ---- review of PR #2 ----
    def titles(self):
        return [p['title'] for p in self.w.posts()]

    def test_f1_a_failed_check_is_not_tried_again_before_the_interval(self):
        self.begin()
        self.check({'fail': 1})
        st = mate.load()
        self.assertFalse(mate.due(st, NOW + 60, self.settings))
        self.assertTrue(mate.due(st, NOW + 4 * 60, self.settings))

    def test_f4_the_window_gone_push_is_sent_once_and_again_after_it_was_back(self):
        self.begin()
        self.check({}, window=False)
        self.check({'fail': 1}, window=False)
        self.check({}, window=False)
        self.assertEqual(self.titles(), ['First Mate: window gone'])
        self.check({}, window=True)
        self.check({}, window=False)
        self.assertEqual(self.titles(), ['First Mate: window gone'] * 2)

    def test_f5_a_ready_pr_is_pushed_while_the_window_is_gone_and_once(self):
        self.begin()
        self.check({'prs': {REPO: [pr(3)]}})
        table = {'prs': {REPO: [pr(3, draft=False, approved=True)]}}
        self.check(table, window=False)
        self.assertIn(f'Ready: {REPO}#3', self.titles())
        self.check(table, window=True)
        self.assertEqual(self.titles().count(f'Ready: {REPO}#3'), 1)

    # ---- Bosun (#8) ----
    def test_with_no_bosun_a_check_pushes_nothing_and_says_no_failure(self):
        self.begin()
        self.settings.update(bosun_url=None, bosun_token=None)
        self.check({}, window=False)
        self.assertEqual(self.w.curl_calls(), [])
        self.assertEqual(mate.load()['result'], 'the window mate is not there: nothing sent')

    def test_with_a_bosun_and_no_token_the_watch_goes_on_and_says_it(self):
        self.begin()
        self.settings.update(bosun_token=None)
        self.check({}, window=False)
        self.assertEqual(self.w.curl_calls(), [])
        self.assertIn('bosun_token', mate.load()['result'])


if __name__ == '__main__':
    unittest.main()
