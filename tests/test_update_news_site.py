import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts import update_news_site


class PublishGeneratedFilesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / '.git').mkdir()
        self.commands = []

    def tearDown(self):
        self.temp.cleanup()

    def run_commands(self, results):
        def run(command, cwd=None, timeout=180):
            self.commands.append(command)
            return results.pop(0)

        return run

    @staticmethod
    def result(returncode=0, stdout='', stderr=''):
        return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)

    def test_unchanged_output_does_not_commit_or_push(self):
        with patch.object(update_news_site, 'ROOT', self.root), patch.object(
            update_news_site, 'sh', self.run_commands([self.result(), self.result()])
        ):
            self.assertFalse(update_news_site.publish_generated_files())

        self.assertEqual(len(self.commands), 2)

    def test_changed_output_is_committed_and_pushed(self):
        results = [
            self.result(),
            self.result(returncode=1),
            self.result(stdout='[main abc1234] update'),
            self.result(stdout='abc1234 HEAD -> main'),
        ]
        with patch.object(update_news_site, 'ROOT', self.root), patch.object(
            update_news_site, 'sh', self.run_commands(results)
        ), patch.dict(update_news_site.os.environ, {}, clear=True):
            self.assertTrue(update_news_site.publish_generated_files())

        self.assertEqual(self.commands[-1], ['git', 'push', 'origin', 'HEAD:main'])
        self.assertIn('--only', self.commands[-2])
        self.assertNotIn('scripts/update_news_site.py', self.commands[0])

    def test_add_failure_stops_before_commit(self):
        with patch.object(update_news_site, 'ROOT', self.root), patch.object(
            update_news_site, 'sh', self.run_commands([
                self.result(returncode=128, stderr='cannot stage files')
            ])
        ):
            with self.assertRaisesRegex(SystemExit, 'git add failed: cannot stage files'):
                update_news_site.publish_generated_files()
        self.assertEqual(len(self.commands), 1)

    def test_diff_error_is_not_treated_as_a_change(self):
        results = [self.result(), self.result(returncode=128, stderr='invalid index')]
        with patch.object(update_news_site, 'ROOT', self.root), patch.object(
            update_news_site, 'sh', self.run_commands(results)
        ):
            with self.assertRaisesRegex(SystemExit, 'git diff failed: invalid index'):
                update_news_site.publish_generated_files()
        self.assertEqual(len(self.commands), 2)

    def test_commit_failure_stops_before_push(self):
        results = [self.result(), self.result(returncode=1),
                   self.result(returncode=128, stderr='identity is missing')]
        with patch.object(update_news_site, 'ROOT', self.root), patch.object(
            update_news_site, 'sh', self.run_commands(results)
        ):
            with self.assertRaisesRegex(SystemExit, 'git commit failed: identity is missing'):
                update_news_site.publish_generated_files()
        self.assertEqual(len(self.commands), 3)

    def test_push_failure_fails_the_workflow(self):
        results = [
            self.result(),
            self.result(returncode=1),
            self.result(stdout='[main abc1234] update'),
            self.result(returncode=1, stderr='authentication failed'),
        ]
        with patch.object(update_news_site, 'ROOT', self.root), patch.object(
            update_news_site, 'sh', self.run_commands(results)
        ), patch.dict(update_news_site.os.environ, {}, clear=True):
            with self.assertRaisesRegex(SystemExit, 'git push failed: authentication failed'):
                update_news_site.publish_generated_files()

    def test_direct_deploy_failure_fails_the_workflow(self):
        results = [self.result(), self.result(returncode=1), self.result(),
                   self.result(), self.result(returncode=1, stderr='upload failed')]
        with patch.object(update_news_site, 'ROOT', self.root), patch.object(
            update_news_site, 'sh', self.run_commands(results)
        ), patch.dict(update_news_site.os.environ, {
            'CLOUDFLARE_API_TOKEN': 'test-token', 'CLOUDFLARE_ACCOUNT_ID': 'test-account'
        }, clear=True):
            with self.assertRaisesRegex(SystemExit, 'Cloudflare Pages deploy failed: upload failed'):
                update_news_site.publish_generated_files()


class CommandExecutionTests(unittest.TestCase):
    def test_argument_boundaries_survive_execution(self):
        args = ['one argument with spaces', 'quote"inside', 'literal;value']
        result = update_news_site.sh([
            sys.executable, '-c', 'import json,sys;print(json.dumps(sys.argv[1:]))', *args
        ])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), args)


class RealGitPublishingTests(unittest.TestCase):
    def test_publishes_only_generated_files_to_main(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            remote = base / 'remote.git'
            root = base / 'source checkout'
            root.mkdir()
            environment = dict(os.environ, GIT_AUTHOR_NAME='Publishing Test',
                               GIT_AUTHOR_EMAIL='test@example.invalid',
                               GIT_COMMITTER_NAME='Publishing Test',
                               GIT_COMMITTER_EMAIL='test@example.invalid')

            def git(*args, cwd=root):
                return subprocess.run(['git', *args], cwd=cwd, env=environment,
                                      encoding='utf-8', errors='replace',
                                      capture_output=True, check=True).stdout.strip()

            git('init', '--bare', str(remote))
            git('init', '-b', 'main')
            for name in ['index.html', 'news.html', 'rss.xml', 'feed.xml', 'notes.txt']:
                (root / name).write_text('original', encoding='utf-8')
            (root / 'articles').mkdir()
            (root / 'articles' / 'original.html').write_text('original', encoding='utf-8')
            git('add', '.')
            git('commit', '-m', 'Initial site')
            git('remote', 'add', 'origin', str(remote))
            git('push', 'origin', 'main')

            (root / 'index.html').write_text('updated homepage', encoding='utf-8')
            (root / 'articles' / 'new.html').write_text('new article', encoding='utf-8')
            (root / 'notes.txt').write_text('unrelated staged edit', encoding='utf-8')
            git('add', 'notes.txt')
            with patch.object(update_news_site, 'ROOT', root), patch.dict(
                update_news_site.os.environ, environment, clear=True
            ):
                update_news_site.os.environ.pop('CLOUDFLARE_API_TOKEN', None)
                update_news_site.os.environ.pop('CLOUDFLARE_ACCOUNT_ID', None)
                self.assertTrue(update_news_site.publish_generated_files())
                self.assertFalse(update_news_site.publish_generated_files())

            self.assertEqual(git('--git-dir', str(remote), 'show', 'main:index.html'),
                             'updated homepage')
            self.assertEqual(git('--git-dir', str(remote), 'show', 'main:articles/new.html'),
                             'new article')
            self.assertEqual(git('--git-dir', str(remote), 'show', 'main:notes.txt'), 'original')
            self.assertEqual(git('diff', '--cached', '--name-only'), 'notes.txt')


if __name__ == '__main__':
    unittest.main()
