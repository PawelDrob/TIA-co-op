"""The window changes what setup.ps1 changes for the same answers: its buttons call the steps of setup.py, in a temp clone
with a temp home, app data and Claude config, fake claude and whoami, as the setup tests run the command. Every AI client
is found there, so the window offers each one's change, as the command makes it with --client for each."""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import unittest
from unittest import mock

from tools.setup.tests.test_setup import GIT_ENV, HERE, SCRIPT_ARGS, SetupCase, git
from tools.setup.window import model
from tools.setup.window.dashboards import Status, dashboards

ANSWER = r'C:\Work\Repos'
EVERY_CLIENT = ('--client', 'vscode', '--client', 'cursor', '--client', 'claude-code', '--client', 'codex')


class TheWindowsChanges(SetupCase):
    def setUp(self):
        super().setUp()
        for path in (self.vscode(), self.cursor(), self.codex()):    # each client found by its settings folder
            path.parent.mkdir(parents=True)

    def setup_module(self):
        """setup.py of the temp clone, in this process, with the environment the command gets."""
        env = {**self.env(), 'SystemRoot': str(self.system_root)}
        self.patch = mock.patch.dict(os.environ, env, clear=True)
        self.patch.start()
        self.addCleanup(self.leave)
        spec = importlib.util.spec_from_file_location('first_setup_of_the_clone', self.clone / 'tools' / 'setup' / 'setup.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def leave(self):
        """Back to this process's own environment, once."""
        if self.patch:
            self.patch.stop()
            self.patch = None

    def read(self, setup):
        return model.read(setup, lambda: {}, lambda: [(d, Status('stopped')) for d in dashboards()])

    def page(self, setup, page, folder=''):
        """The rows of a page as the window draws them: the bridge page plans for the folder in its field."""
        look = self.read(setup)
        return model.page_rows(model.with_folder(look, setup, folder) if page == 'bridge' else look, page)

    def press_every_change(self, setup, folder, pages=('installed', 'bridge', 'clients')):
        """Each button that changes something, page by page, as a person presses them, the page read again after each as
        the window does (a button can come only then: Add rules once Register is done); the outcomes."""
        outcomes, pressed = [], set()
        for page in pages:
            while button := next(((row.key, action) for row in self.page(setup, page, folder) for action in row.actions
                                  if action.kind == 'make' and (row.key, action.label) not in pressed), None):
                key, action = button
                pressed.add((key, action.label))
                outcomes.append(model.outcome(action.finding.make()))
        return outcomes

    def state(self):
        """What setup leaves on the temp home and clone, the order of the claude calls aside."""
        hooks = subprocess.run(['git', '-C', str(self.clone), 'config', '--local', '--get-all', 'core.hooksPath'], env=GIT_ENV,
                               capture_output=True, text=True).stdout.strip()     # exit code 1 while there is none
        claude_state = self.config / '.claude.json'
        clients = {str(p): p.read_text(encoding='utf-8') if p.exists() else None for p in (self.vscode(), self.cursor(), self.codex())}
        return {'bridge': self.stored(), 'user': self.user(), 'hooks': hooks, 'clients': clients,
                'claude': json.loads(claude_state.read_text()) if claude_state.exists() else {},
                'changes': sorted(json.dumps(c) for c in self.changes())}

    def undo(self):
        """Back to the fresh clone of setUp."""
        for f in (self.user_settings, self.config / '.claude.json', self.config / 'fake-plugins.json', self.config / 'claude-calls.log',
                  self.vscode(), self.cursor(), self.codex()):
            f.unlink(missing_ok=True)
        self.bridge_settings.write_text(json.dumps({'tiaRoot': str(self.tia), 'archivesKept': 3}))

    def test_every_button_changes_what_the_command_changes_for_the_same_answer(self):
        setup = self.setup_module()
        self.assertEqual([failed for failed, _ in self.press_every_change(setup, ANSWER)], [False] * 6)
        by_window = self.state()
        self.assertTrue(all(by_window['clients'].values()), by_window['clients'])
        self.undo()
        self.leave()
        code, out = self.answered(*EVERY_CLIENT)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.state(), by_window)

    def rows_read_as_written_for_the_window(self, setup, folder):
        """Every row of every page reads as a sentence for a person: it starts with a capital, names no key or option of the
        command, and keeps commands and rules out of its running text."""
        for page, _, _ in model.PAGES:
            for row in self.page(setup, page, folder):
                for line in [row.about, *row.text.split('\n')]:
                    if line:
                        self.assertTrue(line[0].isupper() or line[0].isdigit(), (page, row.title, line))
                        for word in ('projectsRoot', '--projects-root', '--client', 'core.hooksPath', 'run this again', 'Allow(', 'Read(/',
                                     'claude --continue', 'claude mcp', 'claude plugin', 'git config', 'git restore', 'pythonw.exe'):
                            self.assertNotIn(word, line, (page, row.title))
                for line in row.commands:
                    self.assertNotIn('\n', line)

    def test_every_row_reads_as_written_for_the_window_before_and_after_the_buttons(self):
        setup = self.setup_module()
        self.rows_read_as_written_for_the_window(setup, ANSWER)
        self.press_every_change(setup, ANSWER)
        self.rows_read_as_written_for_the_window(setup, ANSWER)

    def test_without_claude_the_rows_read_as_written_for_the_window_too(self):
        (self.fakes / 'claude.cmd').unlink()
        self.system_root = self.temp / 'no-group'
        (self.system_root / 'System32').mkdir(parents=True)
        setup = self.setup_module()
        self.rows_read_as_written_for_the_window(setup, 'Repos')

    def test_files_that_cannot_be_read_are_named_in_the_windows_words_too(self):
        self.bridge_settings.write_text('{not json')
        (self.config / '.claude.json').write_text('{not json')
        setup = self.setup_module()
        self.rows_read_as_written_for_the_window(setup, ANSWER)
        rows = {r.key: r for r in self.page(setup, 'bridge', ANSWER)}
        self.assertEqual(rows['projectsRoot'].text, 'TiaBridge\\settings.json cannot be read: fix it, then press Refresh.')
        self.assertEqual(rows['bridge settings'].text, 'TiaBridge\\settings.json cannot be read: fix it, then press Refresh.')
        self.assertIn('cannot be read', rows['bridge settings'].details[0])
        clients = {r.key: r for r in self.page(setup, 'clients')}
        self.assertTrue(clients['Claude Code'].text.endswith('.claude.json cannot be read: fix it, then press Refresh.'))

    def test_a_missing_tia_or_group_says_how_to_get_it_in_its_own_row(self):
        (self.tia / 'PublicAPI' / 'V20' / 'Siemens.Engineering.dll').unlink()
        self.group = r'MACHINE\Users'
        setup = self.setup_module()
        rows = {r.key: r for r in self.page(setup, 'installed')}
        self.assertEqual(rows['TIA Portal'].state, 'missing')
        self.assertIn('Install TIA Portal V20 with the TIA Openness option', rows['TIA Portal'].text)
        self.assertIn('TiaBridge\\settings.json', rows['TIA Portal'].text)
        self.assertNotIn(str(self.clone), rows['TIA Portal'].text)
        self.assertIn('An administrator or IT adds you', rows['Openness group'].text)

    def test_the_folders_row_says_one_thing_a_line_and_the_rules_are_claude_codes(self):
        setup = self.setup_module()
        folder = next(r for r in self.page(setup, 'bridge', ANSWER) if r.key == 'projectsRoot')
        self.assertEqual(folder.text.split('\n'), ['Not saved. Save writes:', f'Folder: {ANSWER}', 'Saved in: TiaBridge\\settings.json'])
        self.assertEqual(folder.details, [f'{self.bridge_settings}: projectsRoot = {ANSWER}'])

    def test_a_stored_folder_with_a_rule_gone_stays_saved_and_claude_code_counts_one_rule(self):
        setup = self.setup_module()
        self.press_every_change(setup, ANSWER)
        user = self.user()
        user['permissions']['allow'] = user['permissions']['allow'][1:]
        self.user_settings.write_text(json.dumps(user), encoding='utf-8')
        folder = next(r for r in self.page(setup, 'bridge', ANSWER) if r.key == 'projectsRoot')
        self.assertEqual(folder.state, 'ok')
        claude = next(r for r in self.page(setup, 'clients') if r.key == 'Claude Code')
        self.assertEqual(claude.state, 'todo')
        self.assertIn(f'Add rules writes 1 allow rule in {self.user_settings}.', claude.text)
        self.assertEqual([a.label for a in claude.actions if a.kind == 'make'], ['Add rules'])

    def server_of(self, setup, script):
        """Claude Code's row, with the user's tia running script and none in this folder."""
        (self.config / '.claude.json').write_text(json.dumps({'mcpServers': {'tia': {'type': 'stdio', 'command': 'powershell.exe', 'args': [*SCRIPT_ARGS, script]}}}))
        return next(r for r in self.page(setup, 'clients') if r.key == 'Claude Code')

    def test_a_server_of_another_is_named_with_what_it_runs(self):
        # another clone's or another command: setup reads the path as text, so it tells neither from a link of this clone
        setup = self.setup_module()
        for script, said in ((str(self.temp / 'other' / 'TiaBridge' / 'TiaBridge.ps1'), "a server setup cannot tell is this clone's"),
                             (str(self.temp / 'tool.ps1'), "a server that is not this clone's")):
            with self.subTest(script):
                server = self.server_of(setup, script)
                self.assertIn("Not registered for this folder. Register adds it for this folder only, beside your Windows user's,", server.text)
                self.assertIn(f"For your Windows user, tia is {said}.", server.text)
                self.assertNotIn('another clone', server.text)
                self.assertEqual(server.details, [f'For your Windows user, tia runs powershell.exe -NoProfile -STA -ExecutionPolicy Bypass -File {script}.'])

    def test_after_the_buttons_the_command_finds_nothing_to_do(self):
        setup = self.setup_module()
        self.press_every_change(setup, ANSWER)
        self.leave()
        code, out = self.answered(*EVERY_CLIENT)
        self.assertEqual(code, 0, out)
        self.assertNotIn('done ', out)

    def test_a_step_skipped_stays_not_done_and_its_button_still_does_it(self):
        setup = self.setup_module()
        look = self.read(setup)
        vscode = next(r for r in model.page_rows(look, 'clients') if r.key == 'VS Code')
        self.assertEqual(vscode.state, 'todo')
        self.assertFalse(self.vscode().exists())
        self.assertEqual(next(r for r in self.page(setup, 'clients') if r.key == 'VS Code').state, 'todo')
        failed, text = model.outcome(vscode.actions[0].finding.make())
        self.assertFalse(failed, text)
        self.assertTrue(self.vscode().exists())
        self.assertEqual(next(r for r in self.page(setup, 'clients') if r.key == 'VS Code').state, 'ok')

    def with_vs_code(self):
        """A stand-in for VS Code's code on the PATH, keeping what it installs in the temp folder, and a .vsix to install."""
        self.extra_env['FAKE_CODE_DIR'] = str(self.temp / 'vscode-state')
        shutil.copy(HERE / 'fake_code.py', self.fakes)
        self.fake('code', f'@"{sys.executable}" "%~dp0fake_code.py" %*')
        (self.clone / 'TiaVsCode').mkdir()
        (self.clone / 'TiaVsCode' / 'tia-vscode-0.2.0.vsix').write_bytes(b'PK')

    def extension_state(self):
        settings = self.temp / 'appdata' / 'Code' / 'User' / 'settings.json'
        installed = self.temp / 'vscode-state' / 'extensions.json'
        return {str(f): f.read_text(encoding='utf-8') if f.exists() else None for f in (settings, installed)}

    def test_the_extensions_buttons_change_what_the_command_changes(self):
        self.with_vs_code()
        setup = self.setup_module()
        row = next(r for r in self.page(setup, 'vscode') if r.key == 'VS Code extension')
        self.assertEqual((row.state, [a.label for a in row.actions]), ('todo', ['Install']))
        outcomes = self.press_every_change(setup, ANSWER, pages=('vscode',))
        self.assertEqual([failed for failed, _ in outcomes], [False, False])
        self.assertEqual(next(r for r in self.page(setup, 'vscode') if r.key == 'VS Code extension').state, 'ok')
        by_window = self.extension_state()
        self.assertTrue(all(by_window.values()), by_window)
        for f in by_window:
            os.remove(f)
        self.leave()
        code, out = self.answered()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.extension_state(), by_window)

    def test_without_vs_code_its_row_says_so_and_offers_nothing(self):
        setup = self.setup_module()
        row = next(r for r in self.page(setup, 'vscode') if r.key == 'VS Code extension')
        self.assertEqual((row.state, row.text, row.actions), ('info', 'VS Code is not found on this PC. Once it is installed, press Refresh.', []))
        self.assertTrue(row.optional)

    def test_a_failed_change_shows_the_tools_own_message(self):
        self.extra_env = {'FAKE_CLAUDE_FAIL': 'mcp add'}
        setup = self.setup_module()
        server = next(r for r in self.page(setup, 'clients') if r.key == 'Claude Code')
        failed, text = model.outcome(server.actions[0].finding.make())
        self.assertTrue(failed)
        self.assertIn('Filename too long', text)

    def test_reading_changes_nothing(self):
        setup = self.setup_module()
        before = self.state()
        for page, _, _ in model.PAGES:
            self.page(setup, page, ANSWER)
        self.assertEqual(self.state(), before)

    def test_a_worktree_shows_what_setup_says_and_nothing_else(self):
        tree = self.temp / 'tree'
        git(self.clone, 'worktree', 'add', '-q', str(tree))
        self.clone = tree
        setup = self.setup_module()
        look = self.read(setup)
        self.assertEqual(look.findings, {})
        self.assertIn('worktree of', setup.worktree_refusal(look.worktree_of))
        self.assertTrue(setup.same_path(look.worktree_of, self.temp / 'clone'))


if __name__ == '__main__':
    unittest.main()
