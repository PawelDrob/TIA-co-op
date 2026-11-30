"""The setup command, run as a person or an agent runs it: in a temp clone, with a temp Claude config and fake claude and whoami."""
import atexit
import base64
import datetime
import importlib.util
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from TiaAgentStatus.tests import fakes

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent
REPO = TOOL.parents[1]
GIT_ENV = dict(os.environ)    # without the names git reads a repo from: __init__.py of this package drops them
PLUGIN = 'mattpocock-skills@claude-plugins-official'
SYSTEM = os.path.join(os.environ['SystemRoot'], 'System32')
IN_GROUP = r'MACHINE\Siemens TIA Openness'
SCRIPT_ARGS = ['-NoProfile', '-STA', '-ExecutionPolicy', 'Bypass', '-File']    # setup's, before the script
SCRIPT_TOML = ', '.join(f'"{a}"' for a in SCRIPT_ARGS)


def git_bash():
    """Git's bash, which Claude Code runs a status line with on Windows; not WSL's."""
    return next(p / 'bin' / 'bash.exe' for p in Path(shutil.which('git')).parents if (p / 'bin' / 'bash.exe').exists())


def git(cwd, *args):
    return subprocess.run(['git', '-C', str(cwd), '-c', 'user.name=t', '-c', 'user.email=t@example.com', *args], env=GIT_ENV,
                          capture_output=True, text=True, check=True).stdout


_SETUP_CLONE_TEMPLATE = None


def _setup_clone_template():
    global _SETUP_CLONE_TEMPLATE
    if _SETUP_CLONE_TEMPLATE is None or not _SETUP_CLONE_TEMPLATE.is_dir():
        tpl = Path(tempfile.mkdtemp(prefix='setup-tpl-')).resolve()
        clone = tpl / 'clone'
        (clone / 'tools' / 'setup').mkdir(parents=True)
        (clone / 'TiaBridge').mkdir()
        shutil.copy(TOOL / 'setup.py', clone / 'tools' / 'setup')
        shutil.copy(TOOL / 'setup.ps1', clone / 'tools' / 'setup')
        (clone / 'TiaBridge' / 'TiaBridge.ps1').write_text('# bridge\n')
        (clone / '.claude').mkdir()
        (clone / '.claude' / 'settings.json').write_text(json.dumps({'env': {'LANG': 'C.UTF-8'}, 'enabledPlugins': {PLUGIN: True}}))
        git(tpl, 'init', '-q', str(clone))
        git(clone, 'add', '-A')
        git(clone, 'commit', '-qm', 'first')
        _SETUP_CLONE_TEMPLATE = clone
        atexit.register(shutil.rmtree, tpl, True)
    return _SETUP_CLONE_TEMPLATE


class SetupCase(unittest.TestCase):
    # what each run of the class gets on its command line after its own: the maintainer's flow is --client claude-code --dev
    flags = ()
    AS_BEFORE = ('--client', 'claude-code', '--dev')

    def setUp(self):
        self.temp_folder = tempfile.TemporaryDirectory(prefix='setup-')     # it deletes git's read-only files, rmtree does not
        self.addCleanup(self.temp_folder.cleanup)
        self.temp = Path(self.temp_folder.name).resolve()
        self.clone = self.temp / 'clone'
        shutil.copytree(_setup_clone_template(), self.clone)
        self.tracked_settings = self.clone / '.claude' / 'settings.json'
        self.config = self.temp / 'config'
        self.config.mkdir()
        self.home = self.temp / 'home'
        self.tia = self.temp / 'Portal V20'
        (self.tia / 'PublicAPI' / 'V20').mkdir(parents=True)
        (self.tia / 'PublicAPI' / 'V20' / 'Siemens.Engineering.dll').write_text('dll')
        self.bridge_settings = self.clone / 'TiaBridge' / 'settings.json'
        self.bridge_settings.write_text(json.dumps({'tiaRoot': str(self.tia), 'archivesKept': 3}))
        self.user_settings = self.config / 'settings.json'
        self.fakes = self.temp / 'fakes'
        self.fakes.mkdir()
        shutil.copy(HERE / 'fake_claude.py', self.fakes)
        self.put_claude_on_the_path()
        self.system_root = self.temp / 'windows'
        (self.system_root / 'System32').mkdir(parents=True)
        (self.system_root / 'System32' / 'whoami.cmd').write_text('@echo "%FAKE_GROUP%","Alias","S-1-5-32-1","Enabled group"\n')
        self.fake('uv', '@echo uv')
        self.group = IN_GROUP
        self.extra_env = {}
        self.path = [str(self.fakes), str(Path(shutil.which('git')).parent), SYSTEM]

    def put_vs_code_on_the_path(self):
        """A stand-in for VS Code's command line (fake_code.py), laid out as VS Code's: bin\\code.cmd with Code.exe in the
        folder above. It keeps what it installs in the temp folder: no test reaches the PC's VS Code."""
        vscode = self.temp / 'VS Code'
        (vscode / 'bin').mkdir(parents=True)
        (vscode / 'Code.exe').write_bytes(b'')
        shutil.copy(HERE / 'fake_code.py', vscode / 'bin')
        (vscode / 'bin' / 'code.cmd').write_text(f'@"{sys.executable}" "%~dp0fake_code.py" %*\n')
        self.extra_env['FAKE_CODE_DIR'] = str(self.temp / 'vscode-state')
        self.path.insert(0, str(vscode / 'bin'))
        return vscode

    def put_claude_on_the_path(self):
        self.fake('claude', f'@"{sys.executable}" "%~dp0fake_claude.py" %*')

    def fake(self, name, line):
        (self.fakes / f'{name}.cmd').write_text(line + '\n')

    def env(self):
        """Every folder an AI client keeps its settings in is the test's: the home (Cursor's, Codex's), app data (VS Code's),
        the Claude config. CODEX_HOME of this PC goes."""
        env = {k: v for k, v in GIT_ENV.items() if k not in ('FAKE_CLAUDE_FAIL', 'CODEX_HOME')}
        env.update(PATH=os.pathsep.join(self.path), CLAUDE_CONFIG_DIR=str(self.config), FAKE_GROUP=self.group, USERPROFILE=str(self.home),
                   HOME=str(self.home), APPDATA=str(self.temp / 'appdata'), LOCALAPPDATA=str(self.temp / 'local'))
        env.update(self.extra_env)
        return env

    def vscode(self):
        return self.temp / 'appdata' / 'Code' / 'User' / 'mcp.json'

    def cursor(self):
        return self.home / '.cursor' / 'mcp.json'

    def codex(self):
        return self.home / '.codex' / 'config.toml'

    def run_setup(self, *args, cwd=None):
        """Runs the tool in the clone; its exit code and what it printed."""
        done = subprocess.run([sys.executable, '-X', 'utf8', str(self.clone / 'tools' / 'setup' / 'setup.py'), *args, *self.flags], cwd=cwd or self.clone,
                              env={**self.env(), 'SystemRoot': str(self.system_root)}, capture_output=True, text=True, encoding='utf-8', stdin=subprocess.DEVNULL, timeout=120)
        self.assertEqual(done.stderr, '')
        return done.returncode, done.stdout

    def answered(self, *more):
        return self.run_setup('--projects-root', r'C:\Work\Repos', *more)

    def assert_only_the_line_is_pointed_to(self, out, topic):
        """The person's list points to the client's line, and says nothing of an entry setup did not read."""
        steps = out[out.index('A person does these'):]
        self.assertIn(f'- For {topic}, do what its line above says.', steps)
        self.assertNotRegex(steps, rf'[^\n]*{topic}[^\n]*\btia is\b')

    def calls(self):
        log = self.config / 'claude-calls.log'
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def changes(self):
        return [c for c in self.calls() if c[:2] != ['plugin', 'list']]

    def user(self):
        return json.loads(self.user_settings.read_text(encoding='utf-8')) if self.user_settings.exists() else {}

    def allow(self):
        return self.user()['permissions']['allow']

    def stored(self):
        return json.loads(self.bridge_settings.read_text(encoding='ascii'))


class Cleanup(SetupCase):
    def test_the_temp_clone_goes_with_the_test(self):
        self.doCleanups()
        self.assertFalse(self.temp.exists())


class CleanupThatFails(unittest.TestCase):
    def test_a_folder_that_cannot_go_fails_the_test(self):
        class Holding(SetupCase):
            def runTest(self):
                self.held = (self.temp / 'held').open('w')

        case = Holding()
        result = unittest.TestResult()
        case.run(result)
        case.held.close()
        self.addCleanup(case.temp_folder.cleanup)
        self.assertIn('held', ''.join(text for _, text in result.errors))


class FreshClone(SetupCase):
    def test_a_person_with_no_client_named_gets_the_core_and_the_question_and_nothing_of_a_client_or_of_this_repos_work(self):
        code, out = self.run_setup()

        self.assertEqual(code, 3, out)
        self.assertIn('--projects-root', out)
        self.assertIn(str(self.temp / 'home' / 'TIA-Projects'), out)
        self.assertNotIn('projectsRoot', self.stored())
        self.assertEqual(self.changes(), [])
        self.assertIn('found    Claude Code: no MCP server tia of this clone for your Windows user. --client claude-code adds it', out)
        self.assertEqual(subprocess.run(['git', '-C', str(self.clone), 'config', '--local', 'core.hooksPath'], env=GIT_ENV,
                                        capture_output=True).returncode, 1)
        for word in ('commit hook', 'plugin', 'status line', 'tracked', '.claude/settings.json'):
            self.assertNotIn(word, out)
        self.assertFalse(self.user_settings.exists())

    def test_the_maintainers_flow_sets_up_what_it_did_before(self):
        code, out = self.run_setup(*self.AS_BEFORE)

        self.assertEqual(code, 3, out)
        self.assertEqual(git(self.clone, 'config', '--local', 'core.hooksPath').strip(), '.githooks')
        script = str(self.clone / 'TiaBridge' / 'TiaBridge.ps1')
        self.assertIn(['mcp', 'add', '--scope', 'user', 'tia', '--', 'powershell.exe', '-NoProfile', '-STA', '-ExecutionPolicy', 'Bypass', '-File', script], self.calls())
        self.assertIn(['plugin', 'marketplace', 'add', 'anthropics/claude-plugins-official'], self.calls())
        self.assertIn(['plugin', 'install', PLUGIN, '--scope', 'user'], self.calls())
        self.assertNotIn('permissions', self.user())
        self.assertIn('statusLine', self.user())

    def test_a_client_it_does_not_know_is_refused_with_the_names_it_takes(self):
        done = subprocess.run([sys.executable, '-X', 'utf8', str(self.clone / 'tools' / 'setup' / 'setup.py'), '--client', 'windsurf'],
                              cwd=self.clone, env={**self.env(), 'SystemRoot': str(self.system_root)}, capture_output=True, text=True, timeout=60)

        self.assertEqual(done.returncode, 2)
        self.assertIn("invalid choice: 'windsurf'", done.stderr)
        for name in ('vscode', 'cursor', 'claude-code', 'codex'):
            self.assertIn(name, done.stderr)


class WithoutClaudeCode(SetupCase):
    def setUp(self):
        super().setUp()
        (self.fakes / 'claude.cmd').unlink()

    def person_steps(self, out):
        return out.split('A person does these, once:')[1]

    def test_it_is_no_failure_and_the_rest_still_runs(self):
        code, out = self.answered()

        self.assertEqual(code, 0, out)
        self.assertNotIn('missing', out)
        self.assertNotIn('Claude Code:', out)
        self.assertEqual(self.stored()['projectsRoot'], r'C:\Work\Repos')
        self.assertIn('ok       TIA Portal V20', out)
        self.assertIn("ok       the Windows group 'Siemens TIA Openness'", out)

    def test_naming_it_says_how_to_get_it_and_is_missing(self):
        code, out = self.answered('--client', 'claude-code')

        self.assertEqual(code, 1, out)
        self.assertIn('missing  Claude Code: claude is not on the PATH. Install Claude Code (https://code.claude.com/docs), then open a new terminal, '
                      f'pushd "{self.clone}" and run this again', out)

    def test_with_no_client_a_person_reads_how_to_add_one_and_the_server_to_paste_once(self):
        code, out = self.answered()

        self.assertEqual(code, 0, out)
        steps = self.person_steps(out)
        self.assertIn('None of VS Code, Cursor, Claude Code and Codex starts the bridge yet. To add the server tia to yours, run this again '
                      'with --client and its name: vscode, cursor, claude-code or codex.', steps)
        self.assertNotIn('Found on this PC', steps)
        line = next(line for line in steps.splitlines() if 'mcpServers' in line)
        pasted = json.loads(line[line.index('{'):])
        self.assertEqual(pasted, {'mcpServers': {'tia': {'command': 'powershell.exe', 'args': [
            '-NoProfile', '-STA', '-ExecutionPolicy', 'Bypass', '-File', str(self.clone / 'TiaBridge' / 'TiaBridge.ps1')]}}})
        self.assertEqual(out.count('mcpServers'), 1, out)
        self.assertIn('first connect', steps)

    def test_the_server_to_paste_holds_a_clone_path_with_a_space_as_one_argument(self):
        spaced = self.temp / 'my clone'
        self.clone.rename(spaced)
        self.clone = spaced
        self.bridge_settings = spaced / 'TiaBridge' / 'settings.json'

        code, out = self.answered()

        self.assertEqual(code, 0, out)
        line = next(line for line in out.splitlines() if 'mcpServers' in line)
        self.assertEqual(json.loads(line[line.index('{'):])['mcpServers']['tia']['args'][-1], rf'{spaced}\TiaBridge\TiaBridge.ps1')

    def test_it_asks_no_person_for_a_claude_code_session(self):
        _, out = self.answered()

        self.assertNotIn('trust prompt', out)
        self.assertNotIn('claude --continue', out)

    def test_the_first_run_still_asks_for_the_projects_root(self):
        code, out = self.run_setup()

        self.assertEqual(code, 3, out)
        self.assertIn('Question:', out)

    def test_a_root_moved_while_claude_is_away_takes_the_old_rules_with_it(self):
        self.put_claude_on_the_path()
        self.run_setup('--projects-root', r'C:\Old\Repos', '--client', 'claude-code')
        (self.fakes / 'claude.cmd').unlink()

        code, out = self.run_setup('--projects-root', r'C:\New\Repos')

        self.assertEqual(code, 0, out)
        self.assertIn('Read(//c/New/Repos/**)', self.allow())
        self.assertFalse([r for r in self.allow() if 'Old' in r], self.allow())

    def test_a_root_moved_leaves_settings_without_its_rules_alone(self):
        self.answered()
        self.user_settings.write_text(json.dumps({'permissions': {'allow': ['Bash(ls:*)']}}))

        code, out = self.run_setup('--projects-root', r'C:\New\Repos')

        self.assertEqual(code, 0, out)
        self.assertEqual(self.user(), {'permissions': {'allow': ['Bash(ls:*)']}})
        self.assertNotIn('allow rules', out)

    def test_a_run_after_claude_code_came_does_what_it_left_out(self):
        self.answered()
        self.put_claude_on_the_path()

        code, out = self.run_setup('--client', 'claude-code')

        self.assertEqual(code, 0, out)
        script = str(self.clone / 'TiaBridge' / 'TiaBridge.ps1')
        self.assertIn(['mcp', 'add', '--scope', 'user', 'tia', '--', 'powershell.exe', '-NoProfile', '-STA', '-ExecutionPolicy', 'Bypass', '-File', script], self.calls())
        self.assertIn('Read(//c/Work/Repos/**)', self.allow())
        self.assertIn('claude --continue', out)


class ClaudeCode(SetupCase):
    def test_its_server_of_this_clone_keeps_its_allow_rules_with_no_client_named(self):
        self.answered('--client', 'claude-code')
        self.user_settings.write_text('{}')

        code, out = self.answered()

        self.assertEqual(code, 0, out)
        self.assertIn('Read(//c/Work/Repos/**)', self.allow())
        self.assertIn('done     Claude Code allow rules for read, edit and git in C:\\Work\\Repos', out)

    def test_not_named_and_without_its_server_it_writes_nothing_of_it(self):
        code, out = self.answered()

        self.assertEqual(code, 0, out)
        self.assertEqual(self.changes(), [])
        self.assertFalse(self.user_settings.exists())
        self.assertIn('Found on this PC: Claude Code.', out)


class JsonClients(SetupCase):
    """VS Code and Cursor: a JSON file of the user's, with the servers under a name of its own."""

    CASES = (('vscode', 'VS Code', 'vscode', 'servers'), ('cursor', 'Cursor', 'cursor', 'mcpServers'))

    def entry(self):
        return {'type': 'stdio', 'command': 'powershell.exe', 'args': [*SCRIPT_ARGS, str(self.clone / 'TiaBridge' / 'TiaBridge.ps1')]}

    def each(self):
        for name, topic, file, key in self.CASES:
            with self.subTest(name):
                path = getattr(self, file)()
                yield name, topic, path, key
                shutil.rmtree(path.parent, ignore_errors=True)

    def test_named_it_adds_the_server_and_keeps_what_else_the_file_holds(self):
        for name, topic, path, key in self.each():
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({key: {'other': {'command': 'x'}}, 'inputs': [1]}), encoding='utf-8')

            code, out = self.answered('--client', name)

            self.assertEqual(code, 0, out)
            self.assertIn(f'done     {topic}: MCP server tia added to {path}', out)
            data = json.loads(path.read_text(encoding='utf-8'))
            self.assertEqual(data, {key: {'other': {'command': 'x'}, 'tia': self.entry()}, 'inputs': [1]})
            self.assertIn(f'Restart {topic} if open', out)
            self.assertNotIn('starts the bridge yet', out)

            code, again = self.answered('--client', name)
            self.assertEqual(code, 0, again)
            self.assertIn(f"ok       {topic}: MCP server tia\n         {topic}: in {path}, tia is this clone's bridge\n", again)
            self.assertEqual(json.loads(path.read_text(encoding='utf-8')), data)

    def test_a_server_tia_of_null_is_none_and_named_it_is_added(self):
        for name, topic, path, key in self.each():
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({key: {'tia': None}}), encoding='utf-8')

            code, out = self.answered('--client', name)

            self.assertEqual(code, 0, out)
            self.assertIn(f'done     {topic}: MCP server tia added to {path}', out)
            self.assertEqual(json.loads(path.read_text(encoding='utf-8')), {key: {'tia': self.entry()}})

    def test_named_with_no_file_it_makes_one(self):
        for name, topic, path, key in self.each():
            code, out = self.answered('--client', name)

            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(path.read_text(encoding='utf-8')), {key: {'tia': self.entry()}})

    def test_found_and_not_named_it_is_offered_and_left_as_it_is(self):
        for name, topic, path, key in self.each():
            path.parent.mkdir(parents=True)

            code, out = self.answered()

            self.assertEqual(code, 0, out)
            self.assertIn(f'found    {topic}: no MCP server tia. --client {name} adds it to {path}', out)
            self.assertFalse(path.exists())
            self.assertIn(f'Found on this PC: {topic} and Claude Code.', out)

    def test_found_by_its_command_on_the_path(self):
        for name, topic, path, key in self.each():
            self.fake('code' if name == 'vscode' else 'cursor', '@echo x')
            _, out = self.answered()
            self.assertIn(f'found    {topic}:', out)
            (self.fakes / ('code.cmd' if name == 'vscode' else 'cursor.cmd')).unlink()

    def test_not_found_and_not_named_it_says_nothing_of_it(self):
        for name, topic, path, key in self.each():
            _, out = self.answered()
            self.assertNotIn(topic + ':', out)

    def test_a_server_tia_of_something_else_stays_and_says_how_to_make_it_this_clones(self):
        for name, topic, path, key in self.each():
            path.parent.mkdir(parents=True)
            other = {'command': 'powershell.exe', 'args': [*SCRIPT_ARGS, r'C:\Tools\tool.ps1']}
            path.write_text(json.dumps({key: {'tia': other}}), encoding='utf-8')

            code, out = self.answered('--client', name)

            self.assertEqual(code, 0, out)
            self.assertIn(f"warning  {topic}: MCP server tia stays as it is. To make it this clone's, take tia out of {key} in", out)
            self.assertIn(f'         {topic}: in {path}, tia runs powershell.exe -NoProfile -STA -ExecutionPolicy Bypass -File C:\\Tools\\tool.ps1\n', out)
            self.assertEqual(json.loads(path.read_text(encoding='utf-8')), {key: {'tia': other}})

    def test_a_file_with_comments_is_read_and_not_written(self):
        for name, topic, path, key in self.each():
            path.parent.mkdir(parents=True)
            text = '{\n  // mine\n  "%s": { /* none yet */ "x": {"command": "a//b"}, },\n}\n' % key
            path.write_text(text, encoding='utf-8')

            code, out = self.answered('--client', name)

            self.assertEqual(code, 1, out)
            self.assertIn(f'missing  {topic}: {path} holds comments or extra commas, which setup would lose: add the server tia under {key} yourself: ', out)
            self.assertEqual(path.read_text(encoding='utf-8'), text)
            self.assertIn(f'- Add the server tia under {key} in {path}: ', out)

            path.write_text(text.replace('"x"', '"tia": %s, "x"' % json.dumps(self.entry())), encoding='utf-8')
            code, out = self.answered('--client', name)
            self.assertEqual(code, 0, out)
            self.assertIn(f'ok       {topic}: MCP server tia\n', out)

    def test_a_file_with_only_a_comma_before_a_bracket_is_said_so_and_not_written(self):
        for name, topic, path, key in self.each():
            path.parent.mkdir(parents=True)
            text = '{"%s": {"x": {"command": "a"},},}' % key
            path.write_text(text, encoding='utf-8')

            code, out = self.answered('--client', name)

            self.assertEqual(code, 1, out)
            self.assertIn(f'missing  {topic}: {path} holds comments or extra commas, which setup would lose', out)
            self.assertEqual(path.read_text(encoding='utf-8'), text)

    def test_a_file_it_cannot_read_stays_and_is_named(self):
        for name, topic, path, key in self.each():
            path.parent.mkdir(parents=True)
            for text, why in (('{ not json', 'cannot be read'), ('[1]', 'is not a JSON object'), (json.dumps({key: [1]}), f'holds no object at {key}')):
                path.write_text(text, encoding='utf-8')

                code, out = self.answered('--client', name)
                self.assertEqual(code, 1, out)
                self.assertIn(f'missing  {topic}: {path} {why}', out)
                self.assertEqual(path.read_text(encoding='utf-8'), text)
                self.assert_only_the_line_is_pointed_to(out, topic)

                code, out = self.answered()
                self.assertEqual(code, 0, out)
                self.assertIn(f'warning  {topic}: {path} {why}', out)
                self.assert_only_the_line_is_pointed_to(out, topic)

    def test_an_empty_file_or_one_with_a_byte_order_mark_is_read(self):
        for name, topic, path, key in self.each():
            path.parent.mkdir(parents=True)
            for raw in (b'', b' \n', b'\xef\xbb\xbf{}'):
                path.write_bytes(raw)
                code, out = self.answered('--client', name)
                self.assertEqual(code, 0, out)
                self.assertEqual(json.loads(path.read_text(encoding='utf-8')), {key: {'tia': self.entry()}})


class Codex(SetupCase):
    def table(self, path=None):
        import tomllib
        return tomllib.loads((path or self.codex()).read_text(encoding='utf-8'))['mcp_servers']['tia']

    def test_named_it_adds_the_table_at_the_end_with_the_times_a_call_takes(self):
        self.codex().parent.mkdir(parents=True)
        mine = 'model = "o3"\n# mine\n[mcp_servers.other]\ncommand = "x"'
        self.codex().write_text(mine, encoding='utf-8')

        code, out = self.answered('--client', 'codex')

        self.assertEqual(code, 0, out)
        self.assertIn(f'done     Codex: MCP server tia added to {self.codex()}, calls up to 3600 s', out)
        text = self.codex().read_text(encoding='utf-8')
        self.assertTrue(text.startswith(mine + '\n\n[mcp_servers.tia]\n'), text)
        self.assertEqual(self.table(), {'command': 'powershell.exe', 'args': [*SCRIPT_ARGS, str(self.clone / 'TiaBridge' / 'TiaBridge.ps1')],
                                         'startup_timeout_sec': 60, 'tool_timeout_sec': 3600})
        self.assertIn('Restart Codex if open', out)

        code, again = self.answered('--client', 'codex')
        self.assertEqual(code, 0, again)
        self.assertIn(f"ok       Codex: MCP server tia\n         Codex: in {self.codex()}, tia is this clone's bridge\n", again)
        self.assertEqual(self.codex().read_text(encoding='utf-8'), text)

    def test_codex_home_moves_it(self):
        home = self.temp / 'codex home'
        self.extra_env['CODEX_HOME'] = str(home)

        code, out = self.answered('--client', 'codex')

        self.assertEqual(code, 0, out)
        self.assertEqual(self.table(home / 'config.toml')['tool_timeout_sec'], 3600)
        self.assertFalse(self.codex().exists())

    def test_a_path_outside_ascii_and_with_a_quote_reads_back_as_written(self):
        odd = self.temp / "Zoë's clone"
        self.clone.rename(odd)
        self.clone = odd
        self.bridge_settings = odd / 'TiaBridge' / 'settings.json'

        code, out = self.answered('--client', 'codex')

        self.assertEqual(code, 0, out)
        self.assertEqual(self.table()['args'][-1], str(odd / 'TiaBridge' / 'TiaBridge.ps1'))

    def test_its_own_table_with_less_time_than_setup_gives_says_how_to_raise_each(self):
        self.codex().parent.mkdir(parents=True)
        script = json.dumps(str(self.clone / 'TiaBridge' / 'TiaBridge.ps1'))
        start = ('warning  Codex: it ends the start of tia {}, and the bridge loads its scripts before it answers: '
                 f'set startup_timeout_sec = 60 under [mcp_servers.tia] in {self.codex()}')
        call = f'warning  Codex: it ends a call of tia {{}}, and a full export takes minutes: set tool_timeout_sec = 3600 under [mcp_servers.tia] in {self.codex()}'
        for startup, tool, warned in ((None, None, [start.format('after 10 s, its default'), call.format('after 60 s, its default')]),
                                      (20, 3600, [start.format('after 20 s')]),
                                      (60, 120, [call.format('after 120 s')]),
                                      (60, 3600, [])):
            with self.subTest(startup=startup, tool=tool):
                times = ''.join(f'{k} = {v}\n' for k, v in (('startup_timeout_sec', startup), ('tool_timeout_sec', tool)) if v is not None)
                self.codex().write_text(f'[mcp_servers.tia]\ncommand = "powershell.exe"\nargs = [{SCRIPT_TOML}, {script}]\n{times}', encoding='utf-8')
                text = self.codex().read_text(encoding='utf-8')
                for named in ((), ('--client', 'codex')):
                    code, out = self.answered(*named)

                    self.assertEqual(code, 0, out)
                    self.assertIn('ok       Codex: MCP server tia\n', out)
                    self.assertEqual([line for line in out.splitlines() if line.startswith('warning  Codex')], warned)
                    self.assertEqual(self.codex().read_text(encoding='utf-8'), text)

    def test_a_table_that_does_not_fit_at_the_end_is_left_for_a_person(self):
        self.codex().parent.mkdir(parents=True)
        mine = 'mcp_servers = { other = { command = "x" } }\n'
        self.codex().write_text(mine, encoding='utf-8')

        code, out = self.answered('--client', 'codex')

        self.assertEqual(code, 1, out)
        self.assertIn(f'missing  Codex: the table [mcp_servers.tia] does not fit at the end of {self.codex()}, which stays as it is. Put it in yourself:', out)
        self.assertIn('         tool_timeout_sec = 3600', out)
        self.assertEqual(self.codex().read_text(encoding='utf-8'), mine)
        self.assertIn(f'- Put the table [mcp_servers.tia] shown above in {self.codex()}.', out)

    def test_a_file_it_cannot_read_stays_and_is_named(self):
        self.codex().parent.mkdir(parents=True)
        for text in ('not = = toml', 'mcp_servers = 1\n'):
            with self.subTest(text):
                self.codex().write_text(text, encoding='utf-8')

                code, out = self.answered('--client', 'codex')

                self.assertEqual(code, 1, out)
                self.assertIn(f'missing  Codex: {self.codex()} cannot be read', out)
                self.assertEqual(self.codex().read_text(encoding='utf-8'), text)
                self.assert_only_the_line_is_pointed_to(out, 'Codex')
        with self.subTest('a table Codex refuses'):
            self.codex().write_text('[mcp_servers.tia]\n', encoding='utf-8')
            code, out = self.answered('--client', 'codex')
            self.assertEqual(code, 1, out)
            self.assertIn(f'missing  Codex: Codex cannot load {self.codex()}', out)
            self.assert_only_the_line_is_pointed_to(out, 'Codex')

    def test_found_by_its_folder_or_command_and_not_named_it_is_offered(self):
        self.fake('codex', '@echo x')
        _, out = self.answered()
        self.assertIn(f'found    Codex: no MCP server tia. --client codex adds it to {self.codex()}', out)
        self.assertFalse(self.codex().exists())

    def write_table(self, extra):
        self.codex().parent.mkdir(parents=True, exist_ok=True)
        self.codex().write_text(f'[mcp_servers.tia]\ncommand = "powershell.exe"\nargs = [{SCRIPT_TOML}, {json.dumps(str(self.clone / "TiaBridge" / "TiaBridge.ps1"))}]\n{extra}', encoding='utf-8')
        return self.codex().read_text(encoding='utf-8')

    def test_the_start_limit_in_milliseconds_counts_where_the_seconds_are_missing(self):
        start = ('warning  Codex: it ends the start of tia after {} s, and the bridge loads its scripts before it answers: '
                 f'set {{}} under [mcp_servers.tia] in {self.codex()}')
        for extra, warned in (('startup_timeout_ms = 120000\n', []),
                              ('startup_timeout_ms = 30000\n', [start.format(30, 'startup_timeout_ms = 60000')]),
                              ('startup_timeout_ms = 30500\n', [start.format(30.5, 'startup_timeout_ms = 60000')]),
                              ('startup_timeout_sec = 60\nstartup_timeout_ms = 1000\n', []),
                              ('startup_timeout_sec = 20\nstartup_timeout_ms = 120000\n', [start.format(20, 'startup_timeout_sec = 60')]),
                              ('startup_timeout_sec = 60.5\n', [])):
            with self.subTest(extra):
                text = self.write_table(extra + 'tool_timeout_sec = 3600.5\n')

                code, out = self.answered()

                self.assertEqual(code, 0, out)
                self.assertEqual([line for line in out.splitlines() if line.startswith('warning  Codex')], warned)
                self.assertEqual(self.codex().read_text(encoding='utf-8'), text)

    def test_tool_timeout_ms_is_not_a_key_of_codex(self):
        self.write_table('startup_timeout_sec = 60\ntool_timeout_ms = 3600000\n')

        _, out = self.answered()

        self.assertIn('warning  Codex: it ends a call of tia after 60 s, its default', out)

    def test_a_table_codex_refuses_is_named_and_stays(self):
        # Codex 0.167 loads none of config.toml then: `codex mcp get tia --json` with CODEX_HOME in a temp folder said each
        for extra, why in (('startup_timeout_sec = "60"\n', 'startup_timeout_sec = "60" is no number of seconds from 0'),
                           ('startup_timeout_sec = true\n', 'startup_timeout_sec = true is no number of seconds from 0'),
                           ('startup_timeout_sec = -5\n', 'startup_timeout_sec = -5 is no number of seconds from 0'),
                           ('tool_timeout_sec = 1e300\n', 'tool_timeout_sec = 1e+300 is no number of seconds from 0'),
                           ('tool_timeout_sec = nan\n', 'tool_timeout_sec = NaN is no number of seconds from 0'),
                           ('startup_timeout_ms = 1500.5\n', 'startup_timeout_ms = 1500.5 is no whole number of milliseconds from 0'),
                           ('startup_timeout_ms = -5\n', 'startup_timeout_ms = -5 is no whole number of milliseconds from 0'),
                           ('enabled = "yes"\n', 'enabled is neither true nor false'),
                           ('cwd = 1\n', 'cwd is no text'),
                           ('startup_timeout_sec = 1979-05-27\n', 'startup_timeout_sec = 1979-05-27 is no number of seconds from 0'),
                           ('startup_timeout_ms = 07:32:00\n', 'startup_timeout_ms = 07:32:00 is no whole number of milliseconds from 0'),
                           ('tool_timeout_sec = { a = 1979-05-27 }\n', 'tool_timeout_sec = {"a": "1979-05-27"} is no number of seconds from 0')):
            with self.subTest(extra):
                text = self.write_table(extra)
                for named, kind, code_wanted in (((), 'warning', 0), (('--client', 'codex'), 'missing', 1)):
                    code, out = self.answered(*named)

                    self.assertEqual(code, code_wanted, out)
                    self.assertIn(f'{kind:9}Codex: Codex cannot load {self.codex()}: {why}. Fix it, then run this again; or take [mcp_servers.tia] out of', out)
                    self.assertEqual(self.codex().read_text(encoding='utf-8'), text)

    def test_a_table_turned_off_says_so_and_starts_no_bridge(self):
        text = self.write_table('enabled = false\nstartup_timeout_sec = 60\ntool_timeout_sec = 3600\n')

        code, out = self.answered()

        self.assertEqual(code, 0, out)
        self.assertIn(f'warning  Codex: MCP server tia: to turn it on: enabled = true under [mcp_servers.tia] in {self.codex()}\n', out)
        self.assertIn(f"         Codex: in {self.codex()}, tia is this clone's bridge, turned off\n", out)
        self.assertNotIn('ok       Codex', out)
        self.assertIn('- Turn on tia in Codex, as its line above says', out)
        self.assertNotIn('starts the bridge yet', out)
        self.assertEqual(self.codex().read_text(encoding='utf-8'), text)


class WhatAnEntryStarts(SetupCase):
    """Each client's entry tia. Setup reads one form, the one it writes and its texts give a person to paste, with this
    clone's script as text, case and the kind of slash aside: nothing is read from the disk. Any other entry that names
    TiaBridge.ps1 is one setup cannot tell, which stays; one that names it nowhere runs another command."""

    TOPICS = {'vscode': 'VS Code', 'cursor': 'Cursor', 'codex': 'Codex', 'claude': 'Claude Code'}

    def script(self, clone=None):
        return str((clone or self.clone) / 'TiaBridge' / 'TiaBridge.ps1')

    def form(self, script=None):
        return {'command': 'powershell.exe', 'args': [*SCRIPT_ARGS, script or self.script()]}

    def put(self, client, entry):
        """The entry as tia in the client's file, for Claude Code your Windows user's; the file's text."""
        if client == 'codex':
            path = self.codex()
            text = '[mcp_servers.tia]\n' + ''.join(f'{k} = {json.dumps(v)}\n' for k, v in entry.items())
        elif client == 'claude':
            path, text = self.config / '.claude.json', json.dumps({'mcpServers': {'tia': entry}})
        else:
            path = self.vscode() if client == 'vscode' else self.cursor()
            text = json.dumps({'servers' if client == 'vscode' else 'mcpServers': {'tia': entry}})
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        return path, text

    def read(self, client, entry, *named):
        """What setup says of the entry: its lines of the client, with their kind, but Codex's of its time limits, and the
        steps a person does. The file stays."""
        path, text = self.put(client, entry)
        code, out = self.answered(*named)
        self.assertEqual(path.read_text(encoding='utf-8'), text)
        path.unlink()
        topic = self.TOPICS[client]
        return [line for line in out.splitlines() if line[9:].startswith(topic + ':') and 'it ends' not in line], out[out.index('A person does these'):]

    def assert_this_clone(self, read, client):
        """ok, in fixed words, and one fact line: the entry is this clone's bridge."""
        lines, _ = read
        topic = self.TOPICS[client]
        self.assertEqual(len(lines), 2, lines)
        self.assertEqual(lines[0], f'ok       {topic}: MCP server tia')
        self.assertTrue(lines[1].startswith(f'         {topic}: ') and lines[1].endswith(", tia is this clone's bridge"), lines)

    def assert_cannot_tell(self, read, client):
        lines, steps = read
        topic = self.TOPICS[client]
        self.assertEqual(len(lines), 2, lines)
        self.assertTrue(lines[0].startswith(f"warning  {topic}: MCP server tia stays as it is. For setup to tell it is this clone's, put it in the form setup writes, "
                                            f'powershell.exe -NoProfile -STA -ExecutionPolicy Bypass -File {subprocess.list2cmdline([self.script()])}, then run this again; or '), lines)
        self.assertRegex(lines[1], rf'^         {topic}: in .+, tia runs ')
        self.assertIn(f'- For {self.TOPICS[client]}, do what its line above says.', steps)
        self.assertNotIn('starts the bridge yet', steps)

    def assert_beside_yours(self, entry):
        """Claude Code: your Windows user's tia that is not this clone's stays as it is; --client claude-code adds this
        clone's for this folder."""
        path, text = self.put('claude', entry)
        _, out = self.answered()
        self.assertIn("found    Claude Code: no MCP server tia of this clone for this folder only, beside your Windows user's. --client claude-code adds it", out)
        self.assertIn('- For Claude Code, do what its line above says.', out)
        self.assertEqual(path.read_text(encoding='utf-8'), text)
        self.assertFalse(self.user_settings.exists())
        _, out = self.answered('--client', 'claude-code')
        state = json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual(state['mcpServers'], {'tia': entry})
        self.assertEqual(state['projects'][self.clone.as_posix()]['mcpServers']['tia'], {'type': 'stdio', **self.form()})
        self.assertIn("done     Claude Code: MCP server tia registered for this folder. To have this clone's for all folders, in place of the tia of your "
                      'Windows user: in a terminal, claude mcp remove --scope user tia, then claude mcp add --scope user tia -- powershell.exe', out)
        self.assertIn('         Claude Code: for your Windows user, tia runs ', out)
        self.assertIn('Read(//c/Work/Repos/**)', self.allow())
        path.unlink()
        self.user_settings.unlink()

    def junction(self, name, target):
        link = self.temp / name
        subprocess.run(['cmd', '/c', 'mklink', '/J', str(link), str(target)], check=True, capture_output=True)
        self.addCleanup(os.rmdir, link)
        return link

    def short_name(self, path):
        """The 8.3 name of a path, '' where the volume keeps none."""
        import ctypes
        buffer = ctypes.create_unicode_buffer(1024)
        ctypes.windll.kernel32.GetShortPathNameW(path, buffer, len(buffer))
        return buffer.value if buffer.value and buffer.value.lower() != path.lower() else ''

    def the_forms_of_the_texts(self):
        """The entry of each command and JSON that docs/user/setup.md gives a person to paste, and the README, which gives
        none now: on main and in the older README, a command line, -File "<clone>\\TiaBridge\\TiaBridge.ps1"."""
        forms = []
        for name in ('docs/user/setup.md', 'README.md'):
            text = (REPO / name).read_text(encoding='utf-8')
            for line in text.splitlines():
                if 'TiaBridge.ps1' in line and line.lstrip().startswith('{'):
                    forms.append(json.loads(line.replace('<clone>', str(self.clone).replace('\\', '\\\\')))['mcpServers']['tia'])
        self.assertTrue(forms)
        line = r'powershell.exe -NoProfile -STA -ExecutionPolicy Bypass -File "<clone>\TiaBridge\TiaBridge.ps1"'   # main's and the older README's
        words = re.findall(r'"[^"]*"|\S+', line.replace('<clone>', str(self.clone)))
        forms.append({'command': words[0], 'args': [w.strip('"') for w in words[1:]]})   # as a client's shell or claude mcp add -- splits it
        return forms

    def test_setup_says_ok_or_adds_rules_only_for_an_entry_in_a_known_form_of_this_clone(self):
        # what setup writes (BRIDGE_COMMAND), with a type, the parameters in another case, the script in another case or
        # with /; and what the texts give
        forms = [self.form(), {'type': 'stdio', **self.form()}, {'command': 'PowerShell.EXE', 'args': [a.upper() for a in SCRIPT_ARGS] + [self.script()]},
                 self.form(self.script().lower()), self.form(self.script().replace('\\', '/')), *self.the_forms_of_the_texts()]
        for entry in forms:
            for client in self.TOPICS:
                with self.subTest(entry=entry, client=client):
                    self.assert_this_clone(self.read(client, entry), client)
                    if client == 'claude':
                        self.assertIn('Read(//c/Work/Repos/**)', self.allow())
                        self.user_settings.unlink()

    def test_any_other_entry_that_names_the_bridge_is_one_setup_cannot_tell(self):
        script = self.script()
        other = [  # another script before -File, which PowerShell runs; a program that is not PowerShell
                 {'command': 'powershell.exe', 'args': ['-NoProfile', r'C:\Other\x.ps1', '-File', script]},
                 {'command': 'cmd', 'args': ['/c', r'C:\Other\w.bat', '-File', script]},
                 # another spelling of -File, a command, a variable, a relative script with a working folder, a full path
                 # of powershell.exe; a parameter more, one after the script, quotes
                 {'command': 'powershell.exe', 'args': ['-NoProfile', '-STA', '-ExecutionPolicy', 'Bypass', '-f', script]},
                 {'command': 'powershell.exe', 'args': ['-Command', f"& '{script}'"]},
                 {'command': 'powershell.exe', 'args': ['-EncodedCommand', 'ZQBjAGgAbwA=', '-File', script]},
                 self.form(r'${userHome}\clone\TiaBridge\TiaBridge.ps1'),
                 {**self.form(r'TiaBridge\TiaBridge.ps1'), 'cwd': str(self.clone)},
                 {'command': r'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe', 'args': [*SCRIPT_ARGS, script]},
                 {'command': 'pwsh', 'args': [*SCRIPT_ARGS, script]},
                 {'command': 'powershell.exe', 'args': ['-NoProfile', '-STA', '-WindowStyle', 'Hidden', '-ExecutionPolicy', 'Bypass', '-File', script]},
                 {'command': 'powershell.exe', 'args': [*SCRIPT_ARGS, script, '-NoTools']},
                 self.form(f'"{script}"'),
                 {'type': 'http', 'url': 'http://localhost:1', **self.form()},
                 {'command': f'powershell.exe -NoProfile -STA -ExecutionPolicy Bypass -File "{script}"'},
                 # the form, with another path than this clone's script as text: a stream, a dot or a space after the name,
                 # \\?\ before it; another clone; and this clone's own file by a link, which setup does not follow: a
                 # junction of the clone, a junction of TiaBridge alone, a hard link of the script, a short name
                 self.form(script + '::$DATA'), self.form(script + '.'), self.form(script + ' '), self.form('\\\\?\\' + script),
                 self.form(r'C:\Work\other\TiaBridge\TiaBridge.ps1'),
                 self.form(str(self.junction('link', self.clone) / 'TiaBridge' / 'TiaBridge.ps1')),
                 self.form(str(self.junction('bridge', self.clone / 'TiaBridge') / 'TiaBridge.ps1'))]
        hard = self.temp / 'elsewhere' / 'TiaBridge' / 'TiaBridge.ps1'
        hard.parent.mkdir(parents=True)
        os.link(script, hard)
        other.append(self.form(str(hard)))
        # the clone by its short name, where the volume keeps one (a runner of GitHub's: its temp folder): the script's
        # own name stays, which setup reads
        short_clone = self.short_name(str(self.clone))
        if short_clone:
            other.append(self.form(self.script(Path(short_clone))))
        for entry in other:
            for client in self.TOPICS:
                with self.subTest(entry=entry, client=client):
                    if client == 'claude':
                        self.assert_beside_yours(entry)
                        continue
                    for flags in ((), ('--client', client)):
                        self.assert_cannot_tell(self.read(client, entry, *flags), client)

    def test_an_entry_that_names_the_bridge_nowhere_runs_another_command(self):
        entries = [{'command': 'node', 'args': ['server.js']}]
        # this clone's script by its short name, where the volume keeps one of the file itself (a runner of GitHub's):
        # TIABRI~1.PS1 names no TiaBridge.ps1, and setup reads the text alone
        short = self.short_name(self.script())
        if short and Path(short).name.lower() != 'tiabridge.ps1':
            entries.append(self.form(short))
        for entry in entries:
            for client in self.TOPICS:
                with self.subTest(entry=entry, client=client):
                    lines, _ = self.read(client, entry)
                    self.assertNotIn('cannot tell', lines[0])
                    self.assertNotIn('in the form setup writes', lines[0])
                    runs = subprocess.list2cmdline([entry['command'], *entry['args']])
                    self.assertTrue(lines[-1].endswith(f', tia runs {runs}'), lines)
                    if client != 'claude':
                        self.assertIn("stays as it is. To make it this clone's", lines[0])


class FollowedWordForWord(SetupCase):
    """Every state of each client's entry tia, an empty one of each JSON type too, with --client and without, held by four
    rules whatever the words are (test_every_state_holds_the_four_rules), rule 1 but for another tia in this clone's
    .mcp.json, which setup cannot see approved (entries). Each step setup gives a person is done as its words say, in a
    terminal that stands on another drive than the clone (a subst drive), and setup is run again from there as the step
    says."""

    TOPICS = WhatAnEntryStarts.TOPICS
    NAMES = {'vscode': 'vscode', 'cursor': 'cursor', 'codex': 'codex', 'claude': 'claude-code'}
    # an entry there of each JSON type, empty: Codex refuses each; claude 2.1.332 refuses mcp add over {} and [] and writes
    # over the rest, as over null, on a temp CLAUDE_CONFIG_DIR
    EMPTY = {'{}': {}, '""': '', '0': 0, 'false': False, '[]': []}
    # entries there that are no server setup reads, an object with no command that is a text and not empty among them
    NO_SERVER = (*EMPTY.values(), {'args': ['a']}, {'command': ''}, {'type': 'stdio'})
    # of an entry: none, this clone's, another clone's, another command, cannot tell, and each empty one
    STATES = ('none', 'this', 'clone', 'command', 'unsure', *EMPTY)
    # Codex's tables that Codex loads and that are no server setup reads: an empty command, a url
    CODEX_NO_SERVER = {'no command': {'command': ''}, 'url': {'url': 'http://localhost:1'}}
    LIMITS = {'startup_timeout_sec': 60, 'tool_timeout_sec': 3600}

    def setUp(self):
        super().setUp()
        self.elsewhere = self.temp / 'elsewhere'
        self.elsewhere.mkdir()
        self.stand = self.another_drive(self.elsewhere)

    def another_drive(self, folder):
        """A drive letter of the test's own for folder, taken back after it: a person may stand on another drive than the clone."""
        subst = os.path.join(SYSTEM, 'subst.exe')
        for letter in 'QRSTUVWXYZ':
            if not os.path.exists(f'{letter}:\\') and subprocess.run([subst, f'{letter}:', str(folder)], capture_output=True).returncode == 0:
                self.addCleanup(subprocess.run, [subst, f'{letter}:', '/D'], capture_output=True)
                return Path(f'{letter}:\\')
        self.skipTest('no drive letter free for subst')

    def script(self, clone=None):
        return str((clone or self.clone) / 'TiaBridge' / 'TiaBridge.ps1')

    def form(self, script=None):
        return {'command': 'powershell.exe', 'args': [*SCRIPT_ARGS, script or self.script()]}

    def entry(self, state):
        return {'none': None, 'this': self.form(), 'clone': self.form(self.script(self.temp / 'other')), 'command': {'command': 'node', 'args': ['x.js']},
                'unsure': {'command': 'powershell.exe', 'args': ['-NoProfile', '-File', self.script()]}, **self.EMPTY, **self.CODEX_NO_SERVER}[state]

    def setup_here(self, *flags):
        return self.run_setup('--projects-root', r'C:\Work\Repos', *flags, cwd=self.stand)[1]

    def claude_state(self, state=None):
        path = self.config / '.claude.json'
        if state is not None:
            path.write_text(json.dumps(state), encoding='utf-8')
        return json.loads(path.read_text()) if path.exists() else {}

    def in_a_terminal(self, commands):
        """Commands as a person types them, one after the other, in cmd standing on the other drive."""
        # one string, as typed: a list would have its quotes escaped, which cmd does not read
        done = subprocess.run(f'"{os.path.join(SYSTEM, "cmd.exe")}" /d /s /c "{" && ".join(commands)}"', cwd=self.stand, env=self.env(),
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, (commands, done.stdout, done.stderr))

    def path_said(self, said):
        return Path(str(self.home) + said[1:]) if said.startswith('~') else Path(said)

    def step(self, line):
        """The step a line of setup gives: (doing it as its words say, the options its words say to run setup again with:
        of the alternative done, where a line gives two). None for a line with no step this knows, which leads nowhere.
        Nothing is done yet."""
        def again(m):
            """The options of the "then run this again" right after the step's words."""
            named = re.match(r', then run this again(?: with (--client \S+|--dev))?', line[m.end():])
            return tuple(named.group(1).split()) if named and named.group(1) else ()
        flags = ()      # of a step with no "run this again" of its own

        def edit(path, change):
            path.write_text(change(path.read_text(encoding='utf-8')), encoding='utf-8')

        def without_tia(key):
            def change(text):
                data = json.loads(text)
                del data[key]['tia']
                return json.dumps(data)
            return change

        def turn_on(folder):
            # what /mcp does in a session started in that folder: Claude Code takes tia out of the folder's disabledMcpServers
            state = self.claude_state()
            state['projects'][Path(folder).as_posix()]['disabledMcpServers'].remove('tia')
            self.claude_state(state)

        if m := re.search(r'in a terminal, (.+?)(?=, then run this again|$)', line):
            return lambda: self.in_a_terminal(m.group(1).split(', then ')), again(m)
        if m := re.search(r'take tia out of (\w+) in (.+?)(?=, then run this again)', line):
            return lambda: edit(self.path_said(m.group(2)), without_tia(m.group(1))), again(m)
        if m := re.search(r'take \[mcp_servers\.tia\] out of (.+?)(?=, then run this again)', line):
            return lambda: edit(self.path_said(m.group(1)), lambda text: re.sub(r'(?ms)^\[mcp_servers\.tia\]\n.*?(?=^\[|\Z)|^tia = [^\n]*\n', '', text)), again(m)
        if m := re.search(r'remove statusLine from (.+?)(?=, then run this again)', line):
            return lambda: edit(Path(m.group(1)), lambda text: json.dumps({k: v for k, v in json.loads(text).items() if k != 'statusLine'})), again(m)
        if m := re.search(r'Install Claude Code \(\S+\) for it(?=, then run this again)', line):
            return self.put_claude_on_the_path, again(m)
        if m := re.search(r'(--client \S+) adds it', line):
            return lambda: None, tuple(m.group(1).split())
        if m := re.search(r'to turn it on in this folder: /mcp in a session started in (.+)$', line):
            return lambda: turn_on(m.group(1)), flags
        if m := re.search(r'to turn it on: (enabled = true) under \[mcp_servers\.tia\] in (.+)$', line):
            return lambda: edit(Path(m.group(2)), lambda text: text.replace('enabled = false', m.group(1))), flags
        if m := re.search(r'set (\w+) = (\d+) under \[mcp_servers\.tia\] in (.+)$', line):
            key, value = m.group(1), m.group(2)
            return lambda: edit(Path(m.group(3)), lambda text: re.sub(rf'(?m)^{key} = .*\n', '', text).replace('[mcp_servers.tia]\n', f'[mcp_servers.tia]\n{key} = {value}\n')), flags
        if m := re.search(r'(?:To bring it back|They run after): (git .+)$', line):
            return lambda: self.in_a_terminal([m.group(1)]), flags
        return None

    def end(self, line):
        """What a line's step names as there once it is done as written and setup run again, as a check, read before the
        step is done; None for a step that names only that a session here starts this clone's bridge, which follow holds."""
        def claude_user():
            return self.claude_state().get('mcpServers', {}).get('tia')

        user = claude_user()
        if re.search(r"for all folders|for your Windows user too|to start this clone here too|tia of this clone for your Windows user\.", line, re.I):
            return lambda: self.known(claude_user())       # your Windows user's tia is this clone's
        if 'for this folder only, beside your Windows user' in line:
            return lambda: self.known(self.entries('claude')[0][0]) and claude_user() == user     # this folder's, and yours as it was
        if m := re.search(r'set (\w+) = (\d+) under \[mcp_servers\.tia\]', line):
            import tomllib
            return lambda: tomllib.loads(self.codex().read_text(encoding='utf-8'))['mcp_servers']['tia'].get(m.group(1)) == int(m.group(2))
        return None

    def assert_ends(self, ends):
        for line, end in ends:
            if end is not None:
                self.assertTrue(end(), f'followed, and what its words name is not there: {line}')

    def do(self, line):
        """Does the step a line gives, as its words say; the options to run setup again with, None for no step."""
        given = self.step(line)
        if given is None:
            return None
        given[0]()
        return given[1]

    def lines_of(self, out, client):
        topic = self.TOPICS[client]
        return [line for line in out[:out.index('A person does these')].splitlines() if line[9:].startswith(topic + ':')]

    def client_lines(self, out):
        return [line for client in self.TOPICS for line in self.lines_of(out, client)]

    def known(self, entry):
        """The form setup writes for this clone, as the test writes it."""
        return isinstance(entry, dict) and entry.get('type', 'stdio') == 'stdio' and entry.get('command') == 'powershell.exe' and entry.get('args') == [*SCRIPT_ARGS, self.script()]

    def entries(self, client):
        """[(the entry tia, whether it starts here)] as the client's file holds them now, None for none; for Claude Code
        your Windows user's and this folder's, the folder's first, which a session here starts. Claude Code reads "", 0 and
        false as null (EMPTY). This clone's .mcp.json is left out: a session here may take its tia once a person has
        approved it there, which no file shows, so setup cannot hold rule 1 for it, and its ok says what taking it out
        does (the internals page)."""
        if client == 'claude':
            state = self.claude_state()
            folder = state.get('projects', {}).get(self.clone.as_posix(), {})
            local, user = (None if entry in ('', 0) else entry for entry in (folder.get('mcpServers', {}).get('tia'), state.get('mcpServers', {}).get('tia')))
            on = 'tia' not in folder.get('disabledMcpServers', [])
            return [(local, on), (user, on and local is None)]
        if client == 'codex':
            import tomllib
            entry = tomllib.loads(self.codex().read_text(encoding='utf-8')).get('mcp_servers', {}).get('tia') if self.codex().exists() else None
            return [(entry, not isinstance(entry, dict) or entry.get('enabled', True) is not False)]
        path = self.vscode() if client == 'vscode' else self.cursor()
        data = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
        return [(data.get('servers' if client == 'vscode' else 'mcpServers', {}).get('tia'), True)]

    def starts_here(self, client):
        """A session started in this folder starts this clone's bridge, by an entry in the form setup writes."""
        return any(self.known(entry) and on for entry, on in self.entries(client))

    def others(self, client):
        return sum(1 for entry, _ in self.entries(client) if entry is not None and not self.known(entry))

    def claims_ok(self, out, client):
        """Setup says the client starts this clone's bridge: an ok line, its step in the person's list, or Claude Code's allow rules."""
        steps = out[out.index('A person does these'):]
        listed = 'claude --continue' in steps if client == 'claude' else bool(re.search(rf'- Restart [^\n]*{self.TOPICS[client]}', steps))
        return any(line.startswith('ok ') for line in self.lines_of(out, client)) or listed or (client == 'claude' and self.user_settings.exists())

    # the prefix of a fact line: a note under its client's verdict
    FACT = ' ' * 9
    # what only a client's verdict says: what starts, and what in place of what
    WHAT_STARTS = r'\bstarts?\b|\bin place of\b'
    # the items of the person's list that say what follows from the verdicts: Claude Code's session, a restart, no client yet
    LIST_VERDICTS = r'- (Claude Code: if a session|Restart |None of )'

    def steps_given(self, out, client):
        """The verdict lines of the client that give a person a step, and of those the warnings and the missing."""
        lines = [line for line in self.lines_of(out, client) if not line.startswith(('ok ', 'done ', self.FACT))]
        return lines, [line for line in lines if line.startswith(('warning ', 'missing '))]

    def assert_no_word_of_what_it_runs(self, line):
        """The fact line of an entry that is no server setup reads: it says so, and nothing of what the entry runs or
        starts, or of a person's approval."""
        self.assertTrue(line.startswith(self.FACT), line)
        self.assertIn('which setup cannot read as a server', line)
        self.assertNotRegex(line, r'\b(runs|starts|approves?)\b')

    def assert_only_verdicts_say_what_starts(self, out):
        """No line but a client's verdict says what starts or what comes in place of what: no fact line, no line of
        another topic, no line that says what an entry is, and in the person's list no item but those that follow from
        the verdicts (LIST_VERDICTS)."""
        at = out.index('A person does these')
        for line in out[:at].splitlines():
            verdict = not line.startswith(self.FACT) and any(line[9:].startswith(topic + ':') for topic in self.TOPICS.values())
            if not verdict or re.search(r'\btia (is|runs)\b', line):
                self.assertNotRegex(line, self.WHAT_STARTS, f'a line that is no verdict:\n{out}')
        for item in re.findall(r'(?m)^- .*', out[at:]):
            if not re.match(self.LIST_VERDICTS, item):
                self.assertNotRegex(item, self.WHAT_STARTS, f'an item of the list:\n{out}')

    def assert_the_rules_of_one_output(self, out, client):
        """Rule 1, the person's list against the lines (rules 3 and 4), and that only the verdicts say what starts."""
        steps = out[out.index('A person does these'):]
        topic = self.TOPICS[client]
        self.assert_only_verdicts_say_what_starts(out)
        if self.claims_ok(out, client):
            self.assertTrue(self.starts_here(client), f'rule 1: ok said, and no session here starts this clone\'s bridge:\n{out}')
        if self.starts_here(client):     # the other way: ok, or done where this run wrote it
            self.assertTrue(any(line.startswith(('ok ', 'done ')) for line in self.lines_of(out, client)),
                            f'rule 1: a session here starts this clone\'s bridge, and no ok:\n{out}')
        if 'starts the bridge yet' in steps:     # how to name a client: only where no line of a client warns or gives a step
            self.assertEqual([line for line in self.client_lines(out) if line.startswith(('warning ', 'missing '))], [], f'rule 4:\n{out}')
        todo, flagged = self.steps_given(out, client)
        if flagged and not self.starts_here(client):
            self.assertRegex(steps, rf'- (For|Turn on tia in) [^\n]*{topic}[^\n]*(its line above says|their lines above say)', f'the list does not point to the line:\n{out}')

    def follow(self, client, flags, rounds=3):
        """Runs setup with flags, does every step it gives of the client, in its lines and in the person's list, and runs it
        again as they say, until a session here starts this clone's bridge, setup says so and gives no step that is needed:
        at most rounds runs; there, what each step's words name is there (end). Both ways: where the steps of a run name an
        option, the run without it does not say ok; where they name none, the plain run after them ends in ok. The lines it
        followed."""
        seen, ends, plain = [], [], False      # plain: the steps done named no option
        for _ in range(rounds):
            out = self.setup_here(*flags)
            self.assert_the_rules_of_one_output(out, client)
            todo, flagged = self.steps_given(out, client)
            needed = [line for line in flagged if self.step(line)]
            if self.starts_here(client) and self.claims_ok(out, client) and not needed:
                self.assert_ends(ends)
                return out, seen
            self.assertFalse(plain, f'steps that name no option, and the plain run after them does not end in ok: {seen}\n{out}')
            steps = out[out.index('A person does these'):]
            ways = set()
            for line in todo:
                ends.append((line, self.end(line)))
                given = self.do(line)
                self.assertIsNotNone(given, f'a step that leads nowhere: {line}')
                ways.add(given)
            if 'starts the bridge yet' in steps:
                ways.add(('--client', self.NAMES[client]))
            ways.discard(())
            self.assertLessEqual(len(ways), 1, f'two ways in one output: {ways}\n{out}')
            self.assertTrue(todo or ways, f'not ok, and no step:\n{out}')
            flags = next(iter(ways), ())
            if flags:
                self.assertFalse(self.starts_here(client) and self.claims_ok(self.setup_here(), client), f'{flags} named, and the run without it says ok: {todo}')
            plain = not flags
            seen += todo
        self.fail(f'no ok after {rounds} runs: {seen}')

    def put(self, client, entry):
        if client == 'codex':
            self.codex().parent.mkdir(parents=True, exist_ok=True)
            table = ('[mcp_servers.tia]\n' + ''.join(f'{k} = {json.dumps(v)}\n' for k, v in entry.items()) if isinstance(entry, dict)
                     else f'[mcp_servers]\ntia = {json.dumps(entry)}\n')
            self.codex().write_text(table, encoding='utf-8')
        elif client == 'claude':
            self.claude_state({'mcpServers': {'tia': entry}})
        else:
            path = self.vscode() if client == 'vscode' else self.cursor()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({'servers' if client == 'vscode' else 'mcpServers': {'tia': entry}}), encoding='utf-8')

    def clean(self):
        for path in (self.vscode(), self.cursor(), self.codex(), self.config / '.claude.json', self.clone / '.mcp.json', self.user_settings):
            path.unlink(missing_ok=True)
        for path in (self.vscode(), self.cursor(), self.codex()):      # each client found
            path.parent.mkdir(parents=True, exist_ok=True)

    # this folder's tia turned off: with none of its own, with this clone's, another clone's, another command, cannot tell
    OFF = ('off', 'this off', 'clone off', 'command off', 'unsure off')
    # beside Claude Code's: another spelling of this folder with another command, turned off; another command in this clone's .mcp.json
    BESIDE = ('spelling off', 'mcp.json')

    def cells(self):
        """(client, its state, Claude Code's state of this folder, what is beside it) for every state: of Claude Code your
        Windows user's against this folder's, which may also be turned off (OFF), and a few of those with an entry
        beside them (BESIDE)."""
        for client in ('vscode', 'cursor', 'codex'):
            for state in self.STATES + (('off', *self.CODEX_NO_SERVER) if client == 'codex' else ()):
                yield client, state, None, None
        for user in self.STATES:
            for local in (*self.STATES, *self.OFF):
                yield 'claude', user, local, None
        for user, local, beside in itertools.product(('none', 'this', 'command', '{}'), ('none', 'off', 'this off', 'command off'), self.BESIDE):
            yield 'claude', user, local, beside

    def put_cell(self, client, state, local, beside=None):
        self.clean()
        if client == 'claude':
            data = {'mcpServers': {'tia': self.entry(state)}} if state != 'none' else {}
            data['projects'] = {}
            if local != 'none':
                folder = {'disabledMcpServers': ['tia']} if local.endswith('off') else {}
                if local != 'off':
                    folder['mcpServers'] = {'tia': self.entry(local.removesuffix(' off'))}
                data['projects'][self.clone.as_posix()] = folder
            if beside == 'spelling off':
                data['projects'][self.clone.as_posix().upper()] = {'mcpServers': {'tia': self.entry('command')}, 'disabledMcpServers': ['tia']}
            if beside == 'mcp.json':
                (self.clone / '.mcp.json').write_text(json.dumps({'mcpServers': {'tia': self.entry('command')}}), encoding='utf-8')
            self.claude_state(data)
        elif state != 'none':
            entry = self.entry('this' if state == 'off' else state)
            full = client == 'codex' and state not in self.EMPTY
            self.put(client, {**entry, **self.LIMITS, **({'enabled': False} if state == 'off' else {})} if full else entry)

    def test_every_state_holds_the_four_rules(self):
        """1. ok, Claude Code's allow rules and the list's step of a client only where a session here starts this clone's
        bridge by the form setup writes; but for another tia in this clone's .mcp.json, which setup cannot see approved
        (entries). 2. Where it does, no line gives a step that is needed, and a choice followed keeps it so, reaches what
        its words name (end), and takes out an entry of another only where its words say so. 3. Where it does not, every
        step given, in the lines and in the list, done as written from another drive, ends in ok within three runs, with
        one way in each output, and reaches what its words name. 4. The list says to name a client only where no line of a
        client warns."""
        for client, state, local, beside in self.cells():
            for flags in ((), ('--client', self.NAMES[client])):
                with self.subTest(client=client, state=state, local=local, beside=beside, flags=flags):
                    self.put_cell(client, state, local, beside)
                    out = self.setup_here(*flags)
                    self.assert_the_rules_of_one_output(out, client)
                    for empty in {state, local} & set(self.EMPTY):     # no line says that an empty entry runs or starts something
                        self.assertNotRegex(out, rf'\b(runs|starts) {re.escape(empty)}\W')
                    if state in self.CODEX_NO_SERVER:
                        self.assert_no_word_of_what_it_runs(next(line for line in self.lines_of(out, client) if line.startswith(self.FACT)))
                    if not self.starts_here(client):
                        self.put_cell(client, state, local, beside)
                        self.follow(client, flags)
                        continue
                    todo, flagged = self.steps_given(out, client)
                    self.assertEqual([line for line in flagged if self.step(line)], [], f'rule 2: a step that is needed:\n{out}')
                    self.assertNotRegex(out[out.index('A person does these'):], r'starts the bridge yet|its line above says')
                    for line in self.lines_of(out, client):     # a choice: an offer, or how to make this clone the one for all folders
                        before, end = self.others(client), self.end(line)
                        given = self.do(line)
                        if given is None:
                            continue
                        if given and end:      # an option named: the run without it does not reach what the words name
                            self.setup_here()
                            self.assertFalse(end(), f'{given} named, and the run without it reaches it: {line}')
                        self.follow(client, given, rounds=2 if given else 1)
                        self.assert_ends([(line, end)])
                        if self.others(client) < before:
                            self.assertIn('in place of the tia of your Windows user', line)

    def test_the_rest_ends_in_ok_when_followed_word_for_word(self):
        """The states beside the grid: Codex's time limits, a cannot tell put in the form its line shows, the other
        spellings of this folder, and --dev."""
        here, tool = self.clone.as_posix(), self.form(r'C:\Tools\tool.ps1')
        for limits in ({'startup_timeout_sec': 5}, {}):
            with self.subTest('codex', limits=limits):
                self.clean()
                self.put('codex', {**self.form(), **limits})
                self.follow('codex', ())
        for client in ('vscode', 'cursor', 'codex'):
            with self.subTest('in the form', client=client):
                self.clean()
                self.put(client, self.entry('unsure'))
                self.assertIn('put it in the form setup writes', self.lines_of(self.setup_here(), client)[0])
                self.put(client, {**self.form(), **(self.LIMITS if client == 'codex' else {})})
                self.follow(client, (), rounds=1)
        spelling = here.upper()      # a session reads a key with the drive in capitals; the clone in another case
        for folder, said in (({'mcpServers': {'tia': tool}}, 'tia runs powershell.exe'), ({'mcpServers': {'tia': self.entry('unsure')}}, 'tia runs powershell.exe -NoProfile -File'),
                             ({'disabledMcpServers': ['tia']}, 'tia is turned off'), ({'mcpServers': {'tia': tool}, 'disabledMcpServers': ['tia']}, 'tool.ps1, turned off'),
                             *(({'mcpServers': {'tia': value}}, 'which setup cannot read as a server') for value in ({}, [], {'args': ['a']}, {'command': ''}))):
            with self.subTest('another spelling', folder=folder):
                self.clean()
                self.claude_state({'mcpServers': {'tia': self.form()}, 'projects': {spelling: folder}})
                out, _ = self.follow('claude', (), rounds=1)
                line = next(line for line in self.lines_of(out, 'claude') if spelling in line)
                self.assertIn(said, line)
                if 'cannot read' in said:
                    self.assert_no_word_of_what_it_runs(line)
                self.assertTrue(line.startswith(self.FACT), line)      # a fact, with no step
        with self.subTest('--dev'):
            self.clean()
            self.tracked_settings.write_text('{}')
            git(self.clone, 'config', '--local', 'core.hooksPath', 'elsewhere')
            todo = [line for line in self.setup_here('--dev').splitlines() if line.startswith(('missing  .claude', 'missing  commit hook'))]
            self.assertEqual(len(todo), 3, todo)
            for line in todo:
                self.assertIsNotNone(self.do(line), line)
            out = self.setup_here('--dev')
            self.assertNotIn('missing  .claude', out)
            self.assertIn('ok       commit hook', out)
        theirs = '"D:/Other clone/.venv/Scripts/python.exe" -X utf8 "D:/Other clone/TiaAgentStatus" statusline'
        for what, put, start, done in (
                ('the status line of another clone', lambda: self.user_settings.write_text(json.dumps({'statusLine': {'type': 'command', 'command': theirs}})),
                 'ok       status line: the TIA row of', lambda: self.clone.as_posix() in self.user().get('statusLine', {}).get('command', '')),
                ('no claude', lambda: ((self.fakes / 'claude.cmd').unlink(), (self.config / 'claude-calls.log').unlink(missing_ok=True), (self.config / 'fake-plugins.json').unlink(missing_ok=True)), 'warning  plugin ',
                 lambda: any(call[:2] == ['plugin', 'install'] for call in self.calls()))):
            with self.subTest('--dev', step=what):      # both ways: the step names --dev, the plain run after it does not do it, a run with it does
                self.clean()
                put()
                line = next(line for line in self.setup_here('--dev').splitlines() if line.startswith(start))
                self.assertEqual(self.do(line), ('--dev',), line)
                self.setup_here()
                self.assertFalse(done(), f'--dev named, and the run without it does it: {line}')
                self.setup_here('--dev')
                self.assertTrue(done(), f'followed, and not done: {line}')

    def test_a_tia_of_this_clones_mcp_json_is_named_as_setup_reads_it(self):
        """A fact line of what it is, with yours this clone's and with none of yours, then followed word for word: at ok,
        the one sentence of what taking it out does."""
        mcp = self.clone / '.mcp.json'
        keeps = f"ok       Claude Code: MCP server tia. Taking tia out of {mcp} keeps this clone's bridge the one that starts here"
        for project in (self.form(r'C:\Tools\tool.ps1'), self.entry('unsure'), *self.NO_SERVER):
            for user, flags in itertools.product(('none', 'this'), ((), ('--client', 'claude-code'))):
                with self.subTest(project=project, user=user, flags=flags):
                    def put():
                        self.put_cell('claude', user, 'none')
                        mcp.write_text(json.dumps({'mcpServers': {'tia': project}}), encoding='utf-8')
                    put()
                    line = next(line for line in self.lines_of(self.setup_here(*flags), 'claude') if line.startswith(self.FACT) and '.mcp.json' in line)
                    self.assertTrue(line.startswith(f'{self.FACT}Claude Code: in {mcp}, tia '), line)
                    if project in self.NO_SERVER:
                        self.assert_no_word_of_what_it_runs(line)
                    else:
                        self.assertIn(', tia runs powershell.exe ', line)
                    put()
                    self.follow('claude', flags)
                    self.assertIn(keeps, self.lines_of(self.setup_here(*flags), 'claude'))      # the run after, where nothing changes

    def test_a_json_clients_tia_that_is_no_server_is_said_so_and_followed_word_for_word(self):
        for client, entry in itertools.product(('vscode', 'cursor'), self.NO_SERVER):
            for flags in ((), ('--client', client)):
                with self.subTest(client=client, entry=entry, flags=flags):
                    self.clean()
                    self.put(client, entry)
                    self.assert_no_word_of_what_it_runs(self.lines_of(self.setup_here(*flags), client)[1])
                    self.put(client, entry)
                    self.follow(client, flags)

    def test_the_way_to_the_clone_works_from_another_drive_in_cmd_powershell_and_git_bash(self):
        """pushd "<clone>", as setup's steps give it, reaches the clone from a terminal on another drive in each shell."""
        self.claude_state({'projects': {self.clone.as_posix(): {'mcpServers': {'tia': self.entry('command')}}}})
        pushd = re.search(r'pushd "[^"]+"', next(line for line in self.lines_of(self.setup_here(), 'claude') if 'pushd' in line))[0]
        self.assertEqual(pushd, f'pushd "{self.clone}"')
        script = self.temp / 'to the clone.sh'
        script.write_text(f'{pushd} >/dev/null && pwd -W\n', encoding='utf-8')
        encoded = base64.b64encode(f'{pushd}; (Get-Location).Path'.encode('utf-16-le')).decode()
        for shell, command in (('cmd', f'"{os.path.join(SYSTEM, "cmd.exe")}" /d /s /c "{pushd} && cd"'),
                               ('powershell', [os.path.join(SYSTEM, 'WindowsPowerShell', 'v1.0', 'powershell.exe'), '-NoProfile', '-EncodedCommand', encoded]),
                               ('git bash', [str(git_bash()), str(script)])):
            with self.subTest(shell):
                done = subprocess.run(command, cwd=self.stand, capture_output=True, text=True)
                self.assertEqual(Path(done.stdout.strip()), self.clone, (done.stdout, done.stderr))

    def test_the_window_gives_each_command_a_person_runs_with_the_folder_it_needs(self):
        """The window's commands for Claude Code, run in a terminal on another drive, then Refresh: its row is ok."""
        patch = mock.patch.dict(os.environ, {**self.env(), 'SystemRoot': str(self.system_root)}, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        spec = importlib.util.spec_from_file_location('first_setup_steps', self.clone / 'tools' / 'setup' / 'setup.py')
        setup = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(setup)
        claude, here, mine = shutil.which('claude'), self.clone.as_posix(), self.form()
        for user, local in itertools.product(self.STATES, ('clone', 'command', 'unsure')):
            with self.subTest(user=user, local=local):
                self.put_cell('claude', user, local)
                for _ in range(3):
                    shown = [f for f in setup.server_step(claude) if f.kind not in ('ok', 'change', 'note')]
                    if not shown:
                        break
                    self.in_a_terminal(shown[0].commands)
                    refreshed = setup.server_step(claude)      # the row has Register after Refresh where the words name it, and only there
                    self.assertEqual(any(f.kind == 'change' for f in refreshed), shown[0].shown.endswith('then press Refresh and Register:'), shown[0].shown)
                for finding in setup.server_step(claude):
                    if finding.kind == 'change':      # Register, as the window's button does
                        finding.make()
                self.assertEqual([f.kind for f in setup.server_step(claude) if f.kind != 'note'], ['ok'])
                self.assertTrue(setup.claude_starts_this_clone())
                for finding in setup.server_step(claude):
                    if finding.kind == 'ok' and finding.commands:      # a choice: its words name no button, and none is needed after Refresh
                        self.assertTrue(finding.shown.endswith('then press Refresh:'), finding.shown)
                        self.in_a_terminal(finding.commands)
                        self.assertEqual([f.kind for f in setup.server_step(claude) if f.kind != 'note'], ['ok'])

    def test_the_window_names_the_button_a_row_has_after_refresh(self):
        """VS Code's, Cursor's and Codex's entry that is not this clone's, each alternative of the window's words done as
        they say, then Refresh: the row has Add where the words name it, and is ok where they name none."""
        patch = mock.patch.dict(os.environ, {**self.env(), 'SystemRoot': str(self.system_root)}, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        spec = importlib.util.spec_from_file_location('first_setup_buttons', self.clone / 'tools' / 'setup' / 'setup.py')
        setup = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(setup)
        row = {'vscode': lambda: setup.json_client_step('vscode', True), 'cursor': lambda: setup.json_client_step('cursor', True), 'codex': lambda: setup.codex_step(True)}
        for client, state in itertools.product(row, ('clone', 'command', 'unsure', 'none')):
            state = {'none': 'no command' if client == 'codex' else '{}'}.get(state, state)
            self.put_cell(client, state, None)
            alternatives = row[client]()[0].shown.split('; or ')
            self.assertEqual(len(alternatives), 1 if state == 'command' else 2, alternatives)     # another clone's names TiaBridge.ps1: cannot tell
            for words in alternatives:
                with self.subTest(client=client, state=state, words=words):
                    self.put_cell(client, state, None)
                    if 'put it in the form below' in words:
                        self.put(client, {**self.form(), **(self.LIMITS if client == 'codex' else {})})
                    elif client == 'codex':
                        self.assertIn('take [mcp_servers.tia] out of', words)
                        self.codex().write_text('', encoding='utf-8')
                    else:
                        self.assertRegex(words, r'take tia out of \w+ in ')
                        path = self.vscode() if client == 'vscode' else self.cursor()
                        path.write_text(json.dumps({'servers' if client == 'vscode' else 'mcpServers': {}}), encoding='utf-8')
                    refreshed = row[client]()
                    adds = words.endswith('then press Refresh and Add.')
                    self.assertTrue(adds or words.endswith('then press Refresh'), words)
                    self.assertEqual([f.kind for f in refreshed if f.kind != 'note'], ['change'] if adds else ['ok'], words)


class EveryType(SetupCase):
    """Each field setup reads of a client's file, with a value of each type its format allows: no step raises, and each
    text it makes from the value is made."""

    JSON = (None, 0, -1, 1.5, '', 'x', True, False, [], [1, 'a'], {}, {'a': None})
    TOML = ('"x"', '1', '-1', '1.5', 'nan', 'inf', 'true', '1979-05-27', '07:32:00', '1979-05-27T07:32:00Z', '1979-05-27T07:32:00', '[]', '[1, "a"]', '{ a = 1 }')
    FIELDS = ('command', 'args', 'type', 'url', 'cwd', 'enabled', 'startup_timeout_sec', 'startup_timeout_ms', 'tool_timeout_sec')

    def setup_module(self):
        patch = mock.patch.dict(os.environ, {**self.env(), 'SystemRoot': str(self.system_root)}, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        spec = importlib.util.spec_from_file_location('first_setup_types', self.clone / 'tools' / 'setup' / 'setup.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def every_step(self, setup):
        for client in setup.CLIENTS.values():
            for chosen in (True, False):
                for step in client.steps('claude', chosen):
                    for finding in step():
                        str(finding.text), str(finding.shown), list(finding.details)
        for step in (setup.projects_root_step, setup.tracked_settings_step, setup.status_line_step):
            for finding in step():
                str(finding.text), str(finding.shown), list(finding.details)
        setup.last_steps(setup.registered(), setup.clients_found(), True, setup.turned_off())
        setup.window_last_steps(setup.registered())

    def entry(self):
        return {'command': 'powershell.exe', 'args': [*SCRIPT_ARGS, str(self.clone / 'TiaBridge' / 'TiaBridge.ps1')]}

    def test_no_value_of_a_json_client_file_raises(self):
        setup = self.setup_module()
        self.answered('--client', 'claude-code')
        here = self.clone.as_posix()
        for value in self.JSON:
            cases = [(path, {key: {'tia': {**self.entry(), field: value}}}) for path, key in ((self.vscode(), 'servers'), (self.cursor(), 'mcpServers'))
                     for field in self.FIELDS]
            cases += [(self.vscode(), {'servers': {'tia': value}}), (self.cursor(), {'mcpServers': value}), (self.clone / '.mcp.json', {'mcpServers': {'tia': value}}),
                      (self.clone / '.mcp.json', {'mcpServers': value})]
            cases += [(self.config / '.claude.json', state) for state in (
                {'mcpServers': value}, {'mcpServers': {'tia': value}}, {'projects': value}, {'projects': {here: value}}, {'projects': {here: {'mcpServers': value}}},
                {'projects': {here: {'mcpServers': {'tia': value}}}}, {'projects': {here: {'disabledMcpServers': value}}},
                {'projects': {here.upper(): {'mcpServers': {'tia': value}, 'disabledMcpServers': value}}},
                *({'mcpServers': {'tia': {'type': 'stdio', **self.entry(), field: value}}} for field in self.FIELDS))]
            cases += [(self.user_settings, {'permissions': value}), (self.user_settings, {'permissions': {'allow': value}}), (self.user_settings, {'statusLine': value}),
                      (self.tracked_settings, {'enabledPlugins': value, 'env': value}), (self.tracked_settings, {'env': {'LANG': value}})]
            for path, data in cases:
                with self.subTest(path=path.name, data=data):
                    before = path.read_bytes() if path.exists() else None
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(json.dumps(data), encoding='utf-8')
                    try:
                        self.every_step(setup)
                    finally:
                        path.write_bytes(before) if before is not None else path.unlink()

    def test_no_value_of_codex_table_raises(self):
        setup = self.setup_module()
        script = json.dumps(str(self.clone / 'TiaBridge' / 'TiaBridge.ps1'))
        self.codex().parent.mkdir(parents=True)
        for value in self.TOML:
            tables = [f'[mcp_servers]\ntia = {value}\n', f'mcp_servers = {value}\n']
            tables += [f'[mcp_servers.tia]\ncommand = "powershell.exe"\nargs = [{SCRIPT_TOML}, {script}]\n' + (f'{field} = {value}\n' if field not in ('command', 'args') else '')
                       for field in self.FIELDS]
            tables += [f'[mcp_servers.tia]\ncommand = {value}\nargs = [{SCRIPT_TOML}, {script}]\n', f'[mcp_servers.tia]\ncommand = "powershell.exe"\nargs = {value}\n']
            for text in tables:
                with self.subTest(text):
                    self.codex().write_text(text, encoding='utf-8')
                    self.every_step(setup)

    def test_the_words_for_an_entry_say_what_it_is_and_runs_only_of_a_server(self):
        """said_of, over each value a JSON or TOML file can hold, as the entry and as each field of a server entry, on and
        turned off: it says what the entry is, runs only where it is an object with a command that is a text and not
        empty, and never what a session or a client starts."""
        import tomllib
        setup = self.setup_module()
        values = [*self.JSON, *(tomllib.loads(f'v = {value}')['v'] for value in self.TOML)]
        entries = [*values, *({**self.entry(), field: value} for field in self.FIELDS for value in values), {'command': 'node', 'args': ['x.js']},
                   {'url': 'http://localhost:1'}]
        for entry, off in itertools.product(entries, (False, True)):
            with self.subTest(entry=entry, off=off):
                said, then = setup.said_of(entry, off), ', turned off' if off else ''
                for text in said[1:]:
                    self.assertNotRegex(text.replace(setup.written(entry), ''), r'\b(starts?|session|place|approves?)\b')
                if isinstance(entry, dict) and isinstance(entry.get('command'), str) and entry['command'] != '':
                    self.assertIn(said.kind, ('this', 'unsure', 'other'))
                    self.assertIn(said.line, (f"is this clone's bridge{then}", f'runs {setup.written(entry)}{then}'))
                    continue
                self.assertEqual(said.kind, 'none')
                self.assertEqual(said.line, f'is {setup.written(entry)}, which setup cannot read as a server{then}')
                self.assertEqual((said.shown, said.detail), (f'{setup.written(entry)}, which setup cannot read as a server{then}', f'is {setup.written(entry)}'))
                self.assertNotRegex(said.line.replace(setup.written(entry), ''), r'\bruns\b')

    def test_a_path_is_the_same_with_case_slashes_dots_and_doubled_slashes_set_aside(self):
        """same_path, by which setup reads this clone's script in an entry and another spelling of this folder: as text,
        with case, the kind of slash, . and .. and doubled slashes set aside."""
        setup = self.setup_module()
        script, parent, name = str(self.clone / 'TiaBridge' / 'TiaBridge.ps1'), self.clone.parent.as_posix(), self.clone.name
        for same in (script.upper(), script.replace('\\', '/'), str(self.clone / 'x' / '..' / 'TiaBridge' / 'TiaBridge.ps1'),
                     rf'{self.clone}\.\TiaBridge\TiaBridge.ps1', script.replace('\\TiaBridge\\', '\\\\TiaBridge\\\\')):
            with self.subTest(same):
                self.assertTrue(setup.same_path(same, script))
                self.assertTrue(setup.is_this_clone({**self.entry(), 'args': [*SCRIPT_ARGS, same]}))
        for other in (str(self.temp / 'other' / 'TiaBridge' / 'TiaBridge.ps1'), script + 'x', str(self.clone / 'x' / 'TiaBridge' / 'TiaBridge.ps1')):
            with self.subTest(other):
                self.assertFalse(setup.same_path(other, script))
        for key in (f'{parent}/x/../{name}', f'{parent}/./{name}', f'{parent}//{name}', self.clone.as_posix().upper()):
            with self.subTest(key):
                tia = setup.claude_tia({'projects': {key: {'mcpServers': {'tia': self.entry()}}}})
                self.assertEqual([spelling for spelling, *_ in tia.spellings], [key])


class ClaudeCodeScopes(SetupCase):
    """Claude Code's entries tia as a session in the clone reads them: the folder by the key Claude Code writes for it and
    by its other spellings, a folder that has tia turned off, and this clone's .mcp.json."""

    def mine(self):
        return {'command': 'powershell.exe', 'args': [*SCRIPT_ARGS, str(self.clone / 'TiaBridge' / 'TiaBridge.ps1')]}

    def state(self, here=None, key=None, user=True):
        state = {'mcpServers': {'tia': self.mine()}} if user else {}
        if here is not None:
            state['projects'] = {key or self.clone.as_posix(): here}
        (self.config / '.claude.json').write_text(json.dumps(state), encoding='utf-8')

    def test_this_folder_is_the_key_claude_code_writes_for_a_session_started_here(self):
        # claude mcp get found a local entry under the folder's path with forward slashes, and none with backslashes or a slash at the end
        other = {'mcpServers': {'tia': {'command': 'powershell.exe', 'args': [*SCRIPT_ARGS, r'C:\Tools\tool.ps1']}}}
        posix = self.clone.as_posix()
        for key, read in ((posix, True), (str(self.clone), False), (posix + '/', False)):
            with self.subTest(key):
                self.state(other, key)

                _, out = self.answered()

                self.assertEqual('Claude Code: in this folder, tia runs powershell.exe -NoProfile -STA -ExecutionPolicy Bypass -File C:\\Tools\\tool.ps1\n' in out, read, out)
                self.assertNotIn('another spelling', out)

    def test_a_tia_under_another_spelling_of_this_folder_is_named_and_stays(self):
        # a session started in that spelling reads its key, the drive in capitals (claude mcp get, on a temp CLAUDE_CONFIG_DIR);
        # a spelling is this folder as text, case aside: a junction is not followed
        link = self.temp / 'link'
        subprocess.run(['cmd', '/c', 'mklink', '/J', str(link), str(self.clone)], check=True, capture_output=True)
        self.addCleanup(os.rmdir, link)
        other = {'mcpServers': {'tia': {'command': 'powershell.exe', 'args': [*SCRIPT_ARGS, r'C:\Tools\tool.ps1']}}}
        posix = self.clone.as_posix()
        for key, named in ((posix.upper(), True), (link.as_posix(), False), (posix[0].lower() + posix[1:].upper(), False)):
            with self.subTest(key):
                self.state(other, key)

                code, out = self.answered()

                self.assertEqual(code, 0, out)
                said = f'         Claude Code: in {key}, this folder in another spelling, tia runs powershell.exe -NoProfile -STA -ExecutionPolicy Bypass -File C:\\Tools\\tool.ps1\n'
                self.assertEqual(said in out, named, out)
                self.assertIn('ok       Claude Code: MCP server tia', out)
        self.state({'mcpServers': {'tia': self.mine()}}, posix.upper())
        self.assertIn(f"         Claude Code: in {posix.upper()}, this folder in another spelling, tia is this clone's bridge\n", self.answered()[1])
        self.state({'disabledMcpServers': ['tia']}, posix.upper())
        self.assertIn(f'         Claude Code: in {posix.upper()}, this folder in another spelling, tia is turned off\n', self.answered()[1])

    def test_a_folder_with_tia_turned_off_says_so_and_starts_no_bridge_as_codex_turned_off(self):
        self.state({'disabledMcpServers': ['tia']})

        code, out = self.answered()

        self.assertEqual(code, 0, out)
        self.assertIn(f'warning  Claude Code: MCP server tia: to turn it on in this folder: /mcp in a session started in {self.clone}\n', out)
        self.assertIn('         Claude Code: in this folder, tia is turned off\n', out)
        self.assertNotIn('claude --continue', out)
        self.assertIn('- Turn on tia in Claude Code, as its line above says', out)
        self.assertNotIn('starts the bridge yet', out)
        self.assertFalse(self.user_settings.exists())      # no allow rules for a bridge that does not start

    def test_the_allow_rules_come_only_where_a_session_here_starts_this_clones_bridge(self):
        other_clone = {'command': 'powershell.exe', 'args': [*SCRIPT_ARGS, r'C:\Work\other\TiaBridge\TiaBridge.ps1']}
        tool = {'command': 'powershell.exe', 'args': [*SCRIPT_ARGS, r'C:\Tools\tool.ps1']}
        here = self.clone.as_posix()
        # (Claude Code's state, rules without --client, rules with it)
        for state, without, named in (({'mcpServers': {'tia': other_clone}, 'projects': {here: {'mcpServers': {'tia': tool}}}}, False, False),   # both stay
                                      ({'mcpServers': {'tia': self.mine()}, 'projects': {here: {'disabledMcpServers': ['tia']}}}, False, False),
                                      ({'mcpServers': {'tia': self.mine()}}, True, True),
                                      ({'mcpServers': {'tia': other_clone}}, False, True)):     # --client adds this clone's for this folder
            for flags, rules in (((), without), (('--client', 'claude-code'), named)):
                with self.subTest(state=state, flags=flags):
                    self.user_settings.unlink(missing_ok=True)
                    (self.config / '.claude.json').write_text(json.dumps(state), encoding='utf-8')

                    _, out = self.answered(*flags)

                    self.assertEqual(self.user_settings.exists(), rules, out)

    def test_this_folders_tia_of_another_command_comes_before_yours(self):
        self.state({'mcpServers': {'tia': {'command': 'node', 'args': ['x.js']}}})

        _, out = self.answered()

        self.assertNotIn('claude --continue', out)
        self.assertFalse(self.user_settings.exists())

    def test_another_tia_in_this_clones_mcp_json_is_named(self):
        """A fact line for .mcp.json's tia wherever it is there; ok beside it, with yours this clone's and none of this
        folder's, says what taking it out does."""
        mcp = self.clone / '.mcp.json'
        mcp.write_text(json.dumps({'mcpServers': {'tia': {'command': 'powershell.exe', 'args': [*SCRIPT_ARGS, r'C:\Tools\tool.ps1']}}}), encoding='utf-8')
        said = f'         Claude Code: in {mcp}, tia runs powershell.exe -NoProfile -STA -ExecutionPolicy Bypass -File C:\\Tools\\tool.ps1\n'
        keeps = f"ok       Claude Code: MCP server tia. Taking tia out of {mcp} keeps this clone's bridge the one that starts here\n"
        for here, user, ok in ((None, True, keeps), (None, False, None), ({'mcpServers': {'tia': self.mine()}}, True, 'ok       Claude Code: MCP server tia\n')):
            with self.subTest(here=here, user=user):
                self.state(here, user=user)

                _, out = self.answered()

                self.assertIn(said, out)
                self.assertEqual([line + '\n' for line in out.splitlines() if line.startswith('ok       Claude Code:')], [ok] if ok else [], out)


class SeveralClients(SetupCase):
    def test_any_combination_in_one_run_and_one_restart_line_for_them(self):
        (self.fakes / 'claude.cmd').unlink()
        code, out = self.answered('--client', 'vscode', '--client', 'cursor', '--client', 'codex')

        self.assertEqual(code, 0, out)
        for path in (self.vscode(), self.cursor(), self.codex()):
            self.assertTrue(path.exists(), path)
        self.assertIn('- Restart VS Code, Cursor and Codex if open', out)
        self.assertEqual(out.count('Restart'), 1, out)


class NothingOfThisPc(SetupCase):
    """Every run of these tests writes into the temp folder only: the settings files of this PC's own clients stay as they are."""

    def own(self):
        """What setup could write in this PC's own files, read only: the bytes of each, and of ~\\.claude.json, which a live
        Claude Code session rewrites, only its entries tia, as JSON."""
        home, appdata = Path(os.environ['USERPROFILE']), Path(os.environ['APPDATA'])
        codex = Path(os.environ.get('CODEX_HOME') or home / '.codex')
        files = [appdata / 'Code' / 'User' / 'mcp.json', home / '.cursor' / 'mcp.json', codex / 'config.toml',
                 home / '.claude' / 'settings.json', Path(os.environ.get('CLAUDE_CONFIG_DIR') or home / '.claude') / 'settings.json']
        own = {str(f): f.read_bytes() if f.exists() else None for f in files}
        state = home / '.claude.json'
        data = json.loads(state.read_text(encoding='utf-8')) if state.exists() else {}
        own[str(state)] = (data.get('mcpServers', {}).get('tia'), {key: folder.get('mcpServers', {}).get('tia') for key, folder in data.get('projects', {}).items()})
        return own

    def test_every_client_named_and_this_repos_work_leave_this_pcs_files_alone(self):
        before = self.own()

        code, out = self.answered('--client', 'vscode', '--client', 'cursor', '--client', 'claude-code', '--client', 'codex', '--dev')

        self.assertEqual(code, 0, out)
        self.assertEqual(self.own(), before)
        for written in (self.vscode(), self.cursor(), self.codex(), self.user_settings, self.config / '.claude.json'):
            self.assertTrue(written.exists(), written)
            self.assertTrue(written.resolve().is_relative_to(self.temp), written)


class WhatIsMissing(SetupCase):
    flags = SetupCase.AS_BEFORE

    def test_all_there_says_what_a_person_does_next(self):
        code, out = self.answered()

        self.assertEqual(code, 0, out)
        self.assertNotIn('missing', out)
        self.assertIn('new session', out)
        self.assertIn('trust', out)
        self.assertIn('first connect', out)
        self.assertNotIn('did not register', out)

    def test_a_session_that_ran_setup_goes_on_with_its_task(self):
        _, out = self.answered()

        self.assertRegex(out, r'session in [^\n]* ran this setup[^\n]*claude --continue[^\n]*task[^\n]*Otherwise start a new session')

    def test_tia_v20_without_openness_is_named(self):
        (self.tia / 'PublicAPI' / 'V20' / 'Siemens.Engineering.dll').unlink()

        code, out = self.answered()

        self.assertEqual(code, 1, out)
        self.assertIn('missing  TIA Portal V20', out)
        self.assertIn(str(self.tia), out)
        self.assertIn('tiaRoot', out)

    def test_the_openness_group_is_named(self):
        self.group = r'BUILTIN\Users'

        code, out = self.answered()

        self.assertEqual(code, 1, out)
        self.assertIn("missing  the Windows group 'Siemens TIA Openness'", out)
        self.assertIn('log off', out)

    def test_the_group_is_read_from_the_windows_whoami_not_one_on_the_path(self):
        # Git Bash puts its own whoami first, which prints the user's name and no groups: seen in a real run.
        self.fake('whoami', '@echo someone')

        code, out = self.answered()

        self.assertEqual(code, 0, out)
        self.assertIn("ok       the Windows group 'Siemens TIA Openness'", out)

    def test_git_is_named(self):
        self.path.remove(str(Path(shutil.which('git')).parent))

        code, out = self.answered()

        self.assertEqual(code, 1, out)
        self.assertIn(f'missing  git: install it (https://git-scm.com/downloads/win), then open a new terminal, pushd "{self.clone}" and run this again', out)

    def test_a_missing_item_and_the_question_both_show(self):
        self.group = r'BUILTIN\Users'

        code, out = self.run_setup()

        self.assertEqual(code, 1, out)
        self.assertIn('missing', out)
        self.assertIn('Question', out)

    def test_another_hook_path_is_named_and_stays(self):
        git(self.clone, 'config', '--local', 'core.hooksPath', 'elsewhere')

        code, out = self.answered()

        self.assertEqual(code, 1, out)
        self.assertIn('missing  commit hook', out)
        self.assertIn('elsewhere', out)
        self.assertEqual(git(self.clone, 'config', '--local', 'core.hooksPath').strip(), 'elsewhere')

    def test_a_second_clone_gets_the_server_for_its_folder_and_the_first_keeps_its_own(self):
        other = r'C:\other\TiaBridge\TiaBridge.ps1'
        state = {'mcpServers': {'tia': {'type': 'stdio', 'command': 'powershell.exe', 'args': [*SCRIPT_ARGS, other]}}}
        (self.config / '.claude.json').write_text(json.dumps(state))

        code, out = self.answered()

        self.assertEqual(code, 0, out)
        script = str(self.clone / 'TiaBridge' / 'TiaBridge.ps1')
        self.assertIn(['mcp', 'add', '--scope', 'local', 'tia', '--', 'powershell.exe', '-NoProfile', '-STA', '-ExecutionPolicy', 'Bypass', '-File', script], self.calls())
        self.assertEqual(json.loads((self.config / '.claude.json').read_text())['mcpServers'], state['mcpServers'])
        self.assertIn(other, out)
        self.assertIn('claude mcp remove --scope user tia', out)

        adds = len([c for c in self.calls() if c[:2] == ['mcp', 'add']])
        code, out = self.answered()

        self.assertEqual(code, 0, out)
        self.assertEqual(len([c for c in self.calls() if c[:2] == ['mcp', 'add']]), adds)
        self.assertIn(other, out)

    def test_this_clone_is_ok_here_with_user_scope_a_choice_once_that_is_free(self):
        state = {'mcpServers': {'tia': {'type': 'stdio', 'command': 'powershell.exe', 'args': [*SCRIPT_ARGS, r'C:\other\TiaBridge\TiaBridge.ps1']}}}
        state_file = self.config / '.claude.json'
        state_file.write_text(json.dumps(state))
        self.answered()
        now = json.loads(state_file.read_text())
        del now['mcpServers']['tia']
        state_file.write_text(json.dumps(now))

        code, out = self.answered()

        self.assertEqual(code, 0, out)
        self.assertIn("ok       Claude Code: MCP server tia. To have this clone's for your Windows user too, for sessions in other folders: "
                      'in a terminal, claude mcp add --scope user tia -- powershell.exe', out)
        self.assertNotIn('tia', json.loads(state_file.read_text())['mcpServers'])

    def test_a_clone_whose_sessions_get_no_locale_is_named(self):
        # Without LANG, Git Bash's grep aborts on -i with fixed strings and leaves a grep.exe.stackdump.
        self.tracked_settings.write_text(json.dumps({'enabledPlugins': {PLUGIN: True}}))

        code, out = self.answered()

        self.assertEqual(code, 1, out)
        self.assertIn('missing  .claude/settings.json sets no LANG of UTF-8', out)
        self.assertIn(f'git -C "{self.clone}" restore .claude/settings.json', out)

    def test_a_locale_that_is_set_but_not_utf8_is_named(self):
        self.tracked_settings.write_text(json.dumps({'env': {'LANG': 'C'}, 'enabledPlugins': {PLUGIN: True}}))

        code, out = self.answered()

        self.assertEqual(code, 1, out)
        self.assertIn('missing  .claude/settings.json sets no LANG of UTF-8', out)

    def test_utf8_in_either_spelling_and_any_case_passes(self):
        for lang in ('C.utf8', 'en_US.utf8', 'en_US.UTF-8', 'C.UTF8'):
            with self.subTest(lang):
                self.tracked_settings.write_text(json.dumps({'env': {'LANG': lang}, 'enabledPlugins': {PLUGIN: True}}))

                code, out = self.answered()

                self.assertNotIn('sets no LANG', out)

    def test_a_tracked_file_that_no_longer_enables_the_plugin_is_named_and_stays(self):
        # What `claude plugin uninstall --scope project` leaves: seen on a real worktree.
        self.tracked_settings.write_text(json.dumps({'enabledPlugins': {}}))

        code, out = self.answered()

        self.assertEqual(code, 1, out)
        self.assertIn('missing  .claude', out)
        self.assertIn(f'git -C "{self.clone}" restore .claude/settings.json', out)
        self.assertEqual(json.loads(self.tracked_settings.read_text()), {'enabledPlugins': {}})

    def test_what_only_a_person_can_do_goes_in_one_list(self):
        (self.tia / 'PublicAPI' / 'V20' / 'Siemens.Engineering.dll').unlink()
        self.group = r'BUILTIN\Users'

        code, out = self.answered()

        self.assertEqual(code, 1, out)
        steps = out[out.index('A person does these'):]
        self.assertIn('Install TIA Portal V20', steps)
        self.assertIn('Siemens TIA Openness', steps)
        self.assertIn('trust prompt', steps)
        self.assertIn('approve the plugin', steps)

    def test_a_failed_plugin_install_is_named(self):
        self.extra_env['FAKE_CLAUDE_FAIL'] = 'plugin install'

        code, out = self.answered()

        self.assertEqual(code, 1, out)
        self.assertIn(f'missing  plugin {PLUGIN}', out)
        self.assertIn('Filename too long', out)

    def assert_failure_shows_its_cause(self, failing, step):
        self.extra_env['FAKE_CLAUDE_FAIL'] = failing

        code, out = self.answered()

        self.assertEqual(code, 1, out)
        self.assertIn(f'missing  {step}', out)
        self.assertIn('Filename too long', out)
        self.assertIn('and the repository exists.', out)

    def test_a_failed_marketplace_shows_its_cause_where_it_stands_in_the_output(self):
        self.assert_failure_shows_its_cause('plugin marketplace', 'plugin')

    def test_a_failed_registration_shows_its_cause_where_it_stands_in_the_output(self):
        self.assert_failure_shows_its_cause('mcp add', 'Claude Code: MCP server tia')

    def test_a_long_failure_keeps_its_head_and_tail_and_says_how_much_went(self):
        # A real marketplace clone under a long path printed some 900 lines of one error.
        self.extra_env.update(FAKE_CLAUDE_FAIL='plugin marketplace', FAKE_CLAUDE_NOISE='3000')

        code, out = self.answered()

        self.assertEqual(code, 1, out)
        self.assertIn('Filename too long', out)
        self.assertIn('and the repository exists.', out)
        self.assertIn('lines left out', out)
        self.assertLess(len(out.splitlines()), 70, out)

    def test_the_group_is_named_when_windows_has_no_whoami(self):
        # Never one from the PATH instead: that is the wrong answer the System32 lookup is there to stop.
        (self.system_root / 'System32' / 'whoami.cmd').unlink()

        code, out = self.answered()

        self.assertEqual(code, 1, out)
        self.assertIn("missing  the Windows group 'Siemens TIA Openness'", out)

    def test_an_entry_of_project_scope_does_not_count_as_installed(self):
        # What a session leaves for its clone, seen on a real machine.
        (self.config / 'fake-plugins.json').write_text(json.dumps([{'id': PLUGIN, 'scope': 'project', 'enabled': True, 'projectPath': str(self.clone)}]))

        self.answered()

        self.assertIn(['plugin', 'install', PLUGIN, '--scope', 'user'], self.calls())

    def test_a_failed_run_comes_right_on_the_next(self):
        self.extra_env['FAKE_CLAUDE_FAIL'] = 'plugin marketplace'
        self.answered()
        self.extra_env.clear()

        code, out = self.answered()

        self.assertEqual(code, 0, out)
        self.assertIn(f'done     plugin {PLUGIN}', out)

    def test_nothing_tracked_changes(self):
        self.answered()
        self.answered()

        self.assertEqual(git(self.clone, 'status', '--short', '--', '.', ':!TiaBridge/settings.json'), '')


class Worktree(SetupCase):
    def test_a_worktree_is_refused_and_named_for_its_main_tree(self):
        tree = self.temp / 'the tree'
        git(self.clone, 'worktree', 'add', '-q', '-b', 'side', str(tree))
        (tree / 'tools' / 'setup').mkdir(parents=True, exist_ok=True)
        shutil.copy(TOOL / 'setup.py', tree / 'tools' / 'setup')
        self.clone, main = tree, self.clone

        code, out = self.run_setup()

        self.assertEqual(code, 1, out)
        self.assertIn(str(main), out)
        self.assertIn('worktree', out)
        self.assertEqual(self.calls(), [])
        self.assertFalse(git(tree, 'config', '--local', '--default', '', 'core.hooksPath').strip())


class Starter(SetupCase):
    def start(self):
        return subprocess.run(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(self.clone / 'tools' / 'setup' / 'setup.ps1')],
                              env=self.env(), capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120)

    def test_no_uv_is_named_before_anything_else(self):
        (self.fakes / 'uv.cmd').unlink()

        done = self.start()

        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn('missing  uv', done.stdout)
        self.assertIn(f'https://docs.astral.sh/uv/), then open a new terminal, pushd "{self.clone}" and run this again.', done.stdout)

    def test_a_failed_uv_sync_is_named(self):
        self.fake('uv', '@exit /b 7')

        done = self.start()

        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn('uv sync failed', done.stdout)


class StatusLine(SetupCase):
    flags = SetupCase.AS_BEFORE

    def this_clone(self):
        forward = self.clone.as_posix()
        return f'"{forward}/.venv/Scripts/python.exe" -X utf8 "{forward}/TiaAgentStatus" statusline'

    def in_a_folder(self, name):
        moved = self.temp / name
        self.clone.rename(moved)
        self.clone = moved
        self.bridge_settings = moved / 'TiaBridge' / 'settings.json'
        return moved

    def test_a_fresh_home_gets_the_tia_row_of_this_clone(self):
        code, out = self.answered()

        self.assertEqual(code, 0, out)
        self.assertEqual(self.user()['statusLine'], {'type': 'command', 'command': self.this_clone(), 'refreshInterval': 5})
        self.assertIn('done     status line', out)

    def assert_git_bash_reads_its_two_paths(self, name):
        moved = self.in_a_folder(name)
        code, out = self.answered()
        self.assertEqual(code, 0, out)

        words = subprocess.run([str(git_bash()), '-c', 'printf "%s\\n" ' + self.user()['statusLine']['command']],
                               capture_output=True, text=True, check=True).stdout.splitlines()

        self.assertEqual(words, [f'{moved.as_posix()}/.venv/Scripts/python.exe', '-X', 'utf8', f'{moved.as_posix()}/TiaAgentStatus', 'statusline'])
        code, out = self.answered()
        self.assertIn('ok       status line: the TIA row', out)

    def test_git_bash_reads_the_command_of_a_folder_with_a_space_as_its_two_paths(self):
        self.assert_git_bash_reads_its_two_paths('my clone')

    def test_git_bash_reads_the_command_of_a_folder_with_a_dollar_as_its_two_paths(self):
        self.assert_git_bash_reads_its_two_paths('a$b')

    def test_git_bash_reads_the_command_of_a_folder_with_a_backtick_as_its_two_paths(self):
        self.assert_git_bash_reads_its_two_paths('a`b')

    def test_the_command_setup_wrote_prints_the_row_of_the_bridge_of_its_session(self):
        spaced = self.in_a_folder('my clone')
        shutil.copytree(REPO / 'TiaAgentStatus', spaced / 'TiaAgentStatus', ignore=shutil.ignore_patterns('tests', '__pycache__'))
        (spaced / '.venv' / 'Scripts').mkdir(parents=True)
        shutil.copy(REPO / '.venv' / 'pyvenv.cfg', spaced / '.venv')
        shutil.copy(REPO / '.venv' / 'Scripts' / 'python.exe', spaced / '.venv' / 'Scripts')
        projects = self.temp / 'projects'
        code, out = self.run_setup('--projects-root', str(projects))
        self.assertEqual(code, 0, out)
        # This test process stands in for the bridge of Claude process 4242 and for its TIA, as in TiaAgentStatus's tests. The row
        # reads the real process table, where a bridge process started over 5 s after its record's `started` is a reused pid:
        # a minute ahead puts `started` after this process's start.
        started = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=1)
        fakes.write(projects / '_bridge' / 'sessions', fakes.state(os.getpid(), 4242, project='Plant A', tia=os.getpid(), window=False, started=started))

        done = subprocess.run([str(git_bash()), '-c', self.user()['statusLine']['command']], input='{"session_id": "x"}',
                              env={**self.env(), 'CLAUDE_PID': '4242'}, capture_output=True, text=True, encoding='utf-8', timeout=60)

        self.assertEqual((done.returncode, done.stderr), (0, ''))
        self.assertRegex(done.stdout, r'^TIA: Plant A · no window · idle · \d+ MB$')

    def test_a_re_run_leaves_a_right_entry_alone(self):
        self.answered()
        before = self.user_settings.read_bytes()

        code, out = self.answered()

        self.assertEqual(code, 0, out)
        self.assertEqual(self.user_settings.read_bytes(), before)
        self.assertIn('ok       status line: the TIA row', out)

    def test_an_entry_written_by_hand_as_the_readme_had_it_is_right(self):
        forward = self.clone.as_posix()
        mine = {'type': 'command', 'command': f'{forward}/.venv/Scripts/python.exe -X utf8 {forward}/TiaAgentStatus statusline'}
        self.user_settings.write_text(json.dumps({'statusLine': mine}))

        code, out = self.answered()

        self.assertEqual(code, 0, out)
        self.assertEqual(self.user()['statusLine'], mine)
        self.assertIn('ok       status line: the TIA row', out)

    def test_the_readme_form_by_hand_in_a_folder_with_a_space_is_not_right(self):
        spaced = self.in_a_folder('my clone')
        forward = spaced.as_posix()
        split = {'type': 'command', 'command': f'{forward}/.venv/Scripts/python.exe -X utf8 {forward}/TiaAgentStatus statusline'}
        self.user_settings.write_text(json.dumps({'statusLine': split}))

        code, out = self.answered()

        self.assertEqual(code, 0, out)
        self.assertEqual(self.user()['statusLine'], split)
        self.assertNotIn('ok       status line: the TIA row', out)
        self.assertIn(self.this_clone(), out)

    def assert_not_the_row(self, command):
        broken = {'type': 'command', 'command': command}
        self.user_settings.write_text(json.dumps({'statusLine': broken}))

        code, out = self.answered()

        self.assertEqual(code, 0, out)
        self.assertEqual(self.user()['statusLine'], broken)
        self.assertNotIn('status line: the TIA row', out)
        self.assertIn(self.this_clone(), out)

    def test_an_unquoted_path_with_backslashes_is_not_the_row(self):
        # Git Bash reads C:\x\.venv as C:x.venv
        self.assert_not_the_row(f'{self.clone}\\.venv\\Scripts\\python.exe -X utf8 {self.clone}\\TiaAgentStatus statusline')

    def test_a_quote_without_its_pair_is_not_the_row(self):
        forward = self.clone.as_posix()
        self.assert_not_the_row(f'{forward}/.venv/Scripts/python.exe" -X utf8 "{forward}/TiaAgentStatus" statusline')

    def test_the_python_of_another_clone_is_not_the_row(self):
        forward = self.clone.as_posix()
        self.assert_not_the_row(f'"D:/Other clone/.venv/Scripts/python.exe" -X utf8 "{forward}/TiaAgentStatus" statusline')

    def test_a_quoted_path_may_have_backslashes(self):
        mine = {'type': 'command', 'command': f'"{self.clone}\\.venv\\Scripts\\python.exe" -X utf8 "{self.clone}\\TiaAgentStatus" statusline'}
        self.user_settings.write_text(json.dumps({'statusLine': mine}))

        code, out = self.answered()

        self.assertEqual(code, 0, out)
        self.assertEqual(self.user()['statusLine'], mine)
        self.assertIn('ok       status line: the TIA row', out)

    def assert_a_bare_path_is_not_the_row(self, name):
        forward = self.in_a_folder(name).as_posix()
        self.assert_not_the_row(f'{forward}/.venv/Scripts/python.exe -X utf8 {forward}/TiaAgentStatus statusline')

    def test_a_bare_path_with_a_single_quote_is_not_the_row(self):
        self.assert_a_bare_path_is_not_the_row("a'b")

    def test_a_bare_path_with_a_parenthesis_is_not_the_row(self):
        self.assert_a_bare_path_is_not_the_row('a(b')

    def test_a_bare_path_with_a_semicolon_is_not_the_row(self):
        self.assert_a_bare_path_is_not_the_row('a;b')

    def test_a_bare_path_with_braces_is_not_the_row(self):
        self.assert_a_bare_path_is_not_the_row('{b,c}')

    def test_the_row_of_another_clone_is_named_and_stays(self):
        theirs = {'type': 'command', 'command': '"D:/Other clone/.venv/Scripts/python.exe" -X utf8 "D:/Other clone/TiaAgentStatus" statusline'}
        self.user_settings.write_text(json.dumps({'statusLine': theirs}))

        code, out = self.answered()

        self.assertEqual(code, 0, out)
        self.assertEqual(self.user()['statusLine'], theirs)
        line = next(line for line in out.splitlines() if 'status line' in line)
        self.assertIn(r'D:\Other clone', line)
        self.assertIn('then run this again with --dev', line)

    def test_a_status_line_of_the_users_own_stays_and_one_line_says_how_to_add_the_row(self):
        own = {'type': 'command', 'command': '~/bin/my-line.sh', 'padding': 0}
        self.user_settings.write_text(json.dumps({'statusLine': own}))

        code, out = self.answered()

        self.assertEqual(code, 0, out)
        self.assertEqual(self.user()['statusLine'], own)
        before = self.user_settings.read_bytes()
        self.answered()
        self.assertEqual(self.user_settings.read_bytes(), before)
        lines = [line for line in out.splitlines() if 'status line' in line]
        self.assertEqual(len(lines), 1, out)
        self.assertIn(self.this_clone(), lines[0])
        self.assertIn(str(self.clone / 'TiaAgentStatus' / 'README.md'), lines[0])


def load_setup():
    """setup.py under a name of its own: the name setup is setuptools'."""
    spec = importlib.util.spec_from_file_location('first_setup', TOOL / 'setup.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class StatusLineAtADriveRoot(unittest.TestCase):
    """A temp clone cannot stand at a drive root, so this reads the command of one back without running setup."""

    def test_a_clone_at_a_drive_root_reads_back_as_itself(self):
        setup = load_setup()
        command = '"D:/.venv/Scripts/python.exe" -X utf8 "D:/TiaAgentStatus" statusline'

        self.assertEqual(setup.status_command(Path('D:\\')), command)
        self.assertTrue(setup.same_path(setup.clone_of({'type': 'command', 'command': command}), 'D:\\'))


class ProjectsRoot(SetupCase):
    flags = ('--client', 'claude-code')

    def test_an_answer_goes_in_the_bridge_settings_and_the_allow_rules(self):
        self.user_settings.write_text(json.dumps({'model': 'opus', 'permissions': {'allow': ['Bash(ls:*)'], 'deny': ['Read(x)']}}))

        code, out = self.run_setup('--projects-root', r'c:\Work\TIA Repos')

        self.assertEqual(code, 0, out)
        self.assertEqual(self.stored(), {'tiaRoot': str(self.tia), 'archivesKept': 3, 'projectsRoot': r'C:\Work\TIA Repos'})
        settings = json.loads(self.user_settings.read_text())
        self.assertEqual(settings['model'], 'opus')
        self.assertEqual(settings['permissions']['deny'], ['Read(x)'])
        # Forms seen to work on Claude Code 2.1.318; a backslash in a rule or a git command never matched.
        self.assertEqual(settings['permissions']['allow'], [
            'Bash(ls:*)',
            'Read(//c/Work/TIA Repos/**)', 'Edit(//c/Work/TIA Repos/**)',
            'Bash(git -C C:/Work/TIA Repos/*)', 'Bash(git -C "C:/Work/TIA Repos/*)',
            'PowerShell(git -C C:/Work/TIA Repos/*)', 'PowerShell(git -C "C:/Work/TIA Repos/*)',
        ])
        self.assertIn('git -C "C:/Work/TIA Repos/<repo>"', out)

    def test_setup_makes_no_folder_there_and_says_who_does(self):
        root = self.temp / 'repos'

        code, out = self.run_setup('--projects-root', str(root))

        self.assertEqual(code, 0, out)
        self.assertFalse(root.exists())
        self.assertIn(r'_bridge\sessions', out)

    def test_a_re_run_shows_the_stored_value_and_changes_nothing(self):
        self.run_setup('--projects-root', r'C:\Work\Repos')
        files = (self.bridge_settings.read_bytes(), self.user_settings.read_bytes(), git(self.clone, 'config', '--local', '--list'))
        calls = len(self.changes())

        code, out = self.run_setup()

        self.assertEqual(code, 0, out)
        self.assertIn(r'C:\Work\Repos', out)
        self.assertNotIn('Question', out)
        self.assertNotIn('done ', out)
        self.assertEqual(len(self.changes()), calls)
        self.assertEqual((self.bridge_settings.read_bytes(), self.user_settings.read_bytes(), git(self.clone, 'config', '--local', '--list')), files)

    def test_the_same_value_again_changes_nothing(self):
        self.run_setup('--projects-root', r'C:\Work\Repos')
        before = self.user_settings.read_bytes(), self.bridge_settings.read_bytes()

        code, out = self.run_setup('--projects-root', 'c:/work/repos/')

        self.assertEqual(code, 0, out)
        self.assertEqual((self.user_settings.read_bytes(), self.bridge_settings.read_bytes()), before)

    def test_a_changed_value_updates_setting_and_rules_and_moves_no_repo(self):
        old = self.temp / 'old'
        (old / 'ProjectA').mkdir(parents=True)
        (old / 'ProjectA' / 'file').write_text('x')
        self.user_settings.write_text(json.dumps({'permissions': {'allow': ['Bash(ls:*)']}}))
        self.run_setup('--projects-root', str(old))
        new = self.temp / 'new'

        code, out = self.run_setup('--projects-root', str(new))

        self.assertEqual(code, 0, out)
        self.assertEqual(self.stored()['projectsRoot'], str(new))
        allow = self.allow()
        self.assertIn('Bash(ls:*)', allow)
        self.assertEqual(len(allow), 7)
        self.assertFalse([r for r in allow if '/old' in r], allow)
        self.assertTrue((old / 'ProjectA' / 'file').exists())
        self.assertFalse(new.exists())
        self.assertIn(str(old), out)

    def test_a_changed_value_says_what_it_does_to_another_clone_on_the_old_folder(self):
        old = self.temp / 'old'
        self.run_setup('--projects-root', str(old))

        code, out = self.run_setup('--projects-root', str(self.temp / 'new'))

        self.assertEqual(code, 0, out)
        self.assertIn('Another clone on the old folder loses them', out)
        self.assertIn('run setup in it', out)

    def test_a_rule_gone_comes_back(self):
        self.run_setup('--projects-root', r'C:\Work\Repos')
        self.user_settings.write_text('{}')

        code, out = self.run_setup()

        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.allow()), 6)

    def test_a_long_path_warns_with_the_room_left(self):
        code, out = self.run_setup('--projects-root', 'C:\\' + 'a' * 60)

        self.assertEqual(code, 0, out)
        self.assertIn('143', out)
        # 143 - 63 for the folder - 39 for the repo folder and archive name around two project names
        self.assertIn('20 characters', out)

    def test_a_short_path_does_not_warn(self):
        code, out = self.run_setup('--projects-root', r'C:\Users\Someone\TIA-Projects')

        self.assertEqual(code, 0, out)
        self.assertNotIn('143', out)

    def test_a_relative_path_is_refused_and_changes_nothing(self):
        for path in ('Repos', r'\\server\share\Repos', 'C:\\My Repos"'):
            with self.subTest(path):
                code, out = self.run_setup('--projects-root', path)

                self.assertEqual(code, 1, out)
                self.assertIn('--projects-root', out)
                self.assertNotIn('projectsRoot', self.stored())
                self.assertNotIn('permissions', self.user())

    def test_claude_codes_settings_that_cannot_be_read_stay_and_are_named_and_the_folder_is_saved(self):
        self.user_settings.write_text('{ not json')

        code, out = self.run_setup('--projects-root', r'C:\Work\Repos')

        self.assertEqual(code, 1, out)
        self.assertIn(f'missing  Claude Code allow rules: {self.user_settings}', out)
        self.assertEqual(self.user_settings.read_text(), '{ not json')
        self.assertEqual(self.stored()['projectsRoot'], r'C:\Work\Repos')

    def test_bridge_settings_that_cannot_be_read_stay_and_are_named(self):
        for text in ('{ not json', ' \x1f '):       # the second is blank to Python only: the bridge refuses it
            with self.subTest(text):
                self.bridge_settings.write_text(text)

                code, out = self.run_setup('--projects-root', r'C:\Work\Repos')

                self.assertEqual(code, 1, out)
                self.assertIn(f'missing  projectsRoot: {self.bridge_settings} cannot be read', out)
                self.assertEqual(self.bridge_settings.read_text(), text)
                self.assertNotIn('permissions', self.user())

    def test_a_tia_root_that_names_no_folder_is_named_not_taken_for_the_default(self):
        # the bridge takes such a value over its default
        for value, shown in (('', '""'), (None, 'null'), (5, '5')):
            with self.subTest(shown):
                self.bridge_settings.write_text(json.dumps({'TiaRoot': value, 'projectsRoot': r'C:\Work\Repos'}))

                code, out = self.run_setup()

                self.assertEqual(code, 1, out)
                self.assertIn(f'missing  TIA Portal V20 with TIA Openness: {self.bridge_settings} holds {shown} as tiaRoot, which names no folder', out)
                self.assertIn(f'- Set tiaRoot in {self.bridge_settings} to the folder of TIA Portal V20, or take it out for the default', out)

    def test_settings_with_a_byte_order_mark_are_read(self):
        self.user_settings.write_bytes(b'\xef\xbb\xbf{"model": "opus"}')
        self.bridge_settings.write_bytes(b'\xef\xbb\xbf' + json.dumps({'tiaRoot': str(self.tia)}).encode())

        code, out = self.run_setup('--projects-root', r'C:\Work\Repos')

        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(self.user_settings.read_text())['model'], 'opus')

    def test_bridge_settings_are_read_as_the_bridge_reads_them(self):
        # Windows PowerShell 5.1 goes by the byte order mark, else ANSI: `>` writes UTF-16, Notepad's "ANSI" no mark
        text = json.dumps({'tiaRoot': str(self.tia), 'projectsRoot': 'C:\\Users\\Müller\\Repos'}, ensure_ascii=False)
        for written in ('utf-16', 'mbcs'):
            with self.subTest(written):
                self.bridge_settings.write_bytes(text.encode(written))

                code, out = self.run_setup()

                self.assertEqual(code, 0, out)
                self.assertIn('projectsRoot C:\\Users\\Müller\\Repos. To change it', out)
                self.assertIn(f'TIA Portal V20 with TIA Openness, {self.tia}', out)
                self.assertEqual(self.bridge_settings.read_bytes(), text.encode(written))

    def test_names_in_another_case_are_read_as_the_bridge_reads_them(self):
        text = json.dumps({'TIAROOT': str(self.tia), 'ProjectsRoot': r'C:\Work\Repos'})
        self.bridge_settings.write_text(text)

        code, out = self.run_setup()

        self.assertEqual(code, 0, out)
        self.assertNotIn('Question', out)
        self.assertIn(r'projectsRoot C:\Work\Repos. To change it', out)
        self.assertIn(f'TIA Portal V20 with TIA Openness, {self.tia}', out)
        self.assertEqual(self.bridge_settings.read_text(), text)

    def test_a_new_folder_goes_under_the_name_as_the_file_spells_it(self):
        # the bridge refuses two names that differ in case only
        self.bridge_settings.write_text(json.dumps({'tiaRoot': str(self.tia), 'ProjectsRoot': r'C:\Work\Old'}))

        code, out = self.run_setup('--projects-root', r'C:\Work\Repos')

        self.assertEqual(code, 0, out)
        self.assertEqual(self.stored(), {'tiaRoot': str(self.tia), 'ProjectsRoot': r'C:\Work\Repos'})
        self.assertIn(r'projectsRoot changed from C:\Work\Old to C:\Work\Repos', out)

    def test_two_names_that_differ_in_case_only_stay_and_are_named(self):
        text = json.dumps({'tiaRoot': str(self.tia), 'projectsRoot': r'C:\Work\Old', 'ProjectsRoot': r'C:\Work\Other'})
        self.bridge_settings.write_text(text)

        code, out = self.run_setup('--projects-root', r'C:\Work\Repos')

        self.assertEqual(code, 1, out)
        self.assertIn(f'{self.bridge_settings} holds two names that differ in case only, projectsRoot and ProjectsRoot, which the bridge refuses', out)
        self.assertEqual(self.bridge_settings.read_text(), text)
        self.assertNotIn('permissions', self.user())

    def test_a_value_that_names_no_folder_is_named_and_asked_for(self):
        # the bridge takes such a value over its default
        for value, shown in (('', '""'), (None, 'null'), (5, '5')):
            with self.subTest(shown):
                text = json.dumps({'tiaRoot': str(self.tia), 'ProjectsRoot': value})
                self.bridge_settings.write_text(text)

                code, out = self.run_setup()

                self.assertEqual(code, 3, out)
                self.assertIn(f'Question: {self.bridge_settings} holds {shown} as projectsRoot, which names no folder. Where should the project repos live?', out)
                self.assertEqual(self.bridge_settings.read_text(), text)
                self.assertNotIn('permissions', self.user())

    def test_an_answer_takes_the_place_of_a_value_that_names_no_folder(self):
        self.bridge_settings.write_text(json.dumps({'tiaRoot': str(self.tia), 'ProjectsRoot': 5}))

        code, out = self.run_setup('--projects-root', r'C:\Work\Repos')

        self.assertEqual(code, 0, out)
        self.assertEqual(self.stored(), {'tiaRoot': str(self.tia), 'ProjectsRoot': r'C:\Work\Repos'})
        self.assertIn(f'projectsRoot C:\\Work\\Repos, in {self.bridge_settings}, in place of 5, which named no folder', out)

    def test_what_the_bridge_refuses_in_strict_json_stays_and_is_named(self):
        for value, why in (('1e400', 'the number 1e400, too large for it'), ('-' + '9' * 400, 'the number -%s, too large for it' % ('9' * 400)),
                           ('[' * 101 + '1' + ']' * 101, 'nesting over 102 levels'), ('[' * 100000 + ']' * 100000, 'nesting over 102 levels')):
            with self.subTest(value[:8]):
                text = '{"tiaRoot": %s, "x": %s}' % (json.dumps(str(self.tia)), value)
                self.bridge_settings.write_text(text)

                code, out = self.run_setup('--projects-root', r'C:\Work\Repos')

                self.assertEqual(code, 1, out)
                self.assertIn(f'missing  projectsRoot: {self.bridge_settings} holds {why}, which the bridge refuses; fix the file', out)
                self.assertEqual(self.bridge_settings.read_text(), text)
                self.assertNotIn('permissions', self.user())

    def test_an_empty_file_or_no_object_holds_no_settings_as_for_the_bridge(self):
        for text in ('', ' \r\n', '[]', 'null', '5'):
            with self.subTest(text):
                self.bridge_settings.write_bytes(text.encode())

                code, out = self.run_setup()

                self.assertIn('Question: Where should the project repos live?', out)
                self.assertNotIn(str(self.bridge_settings), out.split('A person does these')[0])
                self.assertEqual(self.bridge_settings.read_bytes(), text.encode())

                self.run_setup('--projects-root', r'C:\Work\Repos')

                self.assertEqual(self.stored(), {'projectsRoot': r'C:\Work\Repos'})

    def test_a_name_outside_ascii_stays_readable_for_windows_powershell(self):
        # Windows PowerShell 5.1 reads a file with no byte order mark as ANSI, so the bridge's settings stay plain ASCII.
        code, out = self.run_setup('--projects-root', 'C:\\Users\\Zażółć\\Repos')

        self.assertEqual(code, 0, out)
        self.assertEqual(self.stored()['projectsRoot'], 'C:\\Users\\Zażółć\\Repos')
        self.assertIn('Read(//c/Users/Zażółć/Repos/**)', self.allow())


class VsCodeExtension(SetupCase):
    """The extension in VS Code: installed from the .vsix in TiaVsCode by code --install-extension, and tiaCoop.clonePath
    set in VS Code's settings. code is a stand-in (fake_code.py) that keeps what it installed in the temp folder, and the
    settings are the temp app data's: no test reaches this PC's VS Code."""
    VSIX = 'tia-vscode-0.2.0.vsix'

    def setUp(self):
        super().setUp()
        self.code_state = self.temp / 'vscode-state'
        self.vscode = self.put_vs_code_on_the_path()
        self.settings = self.temp / 'appdata' / 'Code' / 'User' / 'settings.json'

    def put_vsix(self, name=VSIX):
        (self.clone / 'TiaVsCode').mkdir(exist_ok=True)
        (self.clone / 'TiaVsCode' / name).write_bytes(b'PK')
        return self.clone / 'TiaVsCode' / name

    def installed(self, version):
        self.code_state.mkdir(exist_ok=True)
        (self.code_state / 'extensions.json').write_text(json.dumps({'tia-co-op.tia-vscode': version}))

    def code_calls(self):
        log = self.code_state / 'code-calls.log'
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def installs(self):
        return [c for c in self.code_calls() if c[:1] == ['--install-extension']]

    def clone_path(self):
        return json.loads(self.settings.read_text(encoding='utf-8'))['tiaCoop.clonePath']

    def test_without_vs_code_it_is_skipped_and_nothing_is_missing(self):
        self.path.remove(str(self.vscode / 'bin'))
        self.put_vsix()

        code, out = self.answered()

        self.assertEqual(code, 0, out)
        self.assertIn("skipped  VS Code extension: no VS Code command (code, with VS Code's Code.exe in the folder above) on the PATH, "
                      'so no extension is installed\n', out)
        self.assertFalse(self.settings.exists())
        self.assertEqual(self.code_calls(), [])

    def test_a_code_of_another_editor_is_not_vs_codes(self):
        # an editor may have a code of its own; the settings setup writes are VS Code's
        (self.vscode / 'Code.exe').unlink()
        (self.vscode / 'Editor.exe').write_bytes(b'')
        self.put_vsix()

        code, out = self.answered()

        self.assertEqual(code, 0, out)
        self.assertIn('skipped  VS Code extension: no VS Code command', out)
        self.assertEqual(self.code_calls(), [])
        self.assertFalse(self.settings.exists())

    def test_with_no_vsix_and_none_installed_it_is_skipped_and_says_how_to_build_one(self):
        code, out = self.answered()

        self.assertEqual(code, 0, out)
        self.assertIn(f'skipped  VS Code extension: no .vsix in {self.clone / "TiaVsCode"} to install. To build one: npm ci, then npm run package', out)
        self.assertEqual(self.installs(), [])
        self.assertFalse(self.settings.exists())

    def test_a_vsix_is_installed_and_the_clone_set_and_a_second_run_changes_nothing(self):
        vsix = self.put_vsix()

        code, out = self.answered()

        self.assertEqual(code, 0, out)
        self.assertEqual(self.installs(), [['--install-extension', str(vsix)]])
        self.assertIn(f'done     VS Code extension tia-co-op.tia-vscode 0.2.0 installed from {vsix}\n', out)
        self.assertEqual(self.clone_path(), str(self.clone))
        self.assertEqual(self.settings.read_text(encoding='utf-8'), '{\n    "tiaCoop.clonePath": ' + json.dumps(str(self.clone)) + '\n}\n')
        self.assertIn('- VS Code: a window open before setup takes the extension once reloaded (Developer: Reload Window).', out)

        written = self.settings.read_bytes()
        code, out = self.answered()

        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.installs()), 1)
        self.assertIn('ok       VS Code extension tia-co-op.tia-vscode 0.2.0\n', out)
        self.assertIn(f'ok       VS Code extension: tiaCoop.clonePath is this clone, in {self.settings}\n', out)
        self.assertEqual(self.settings.read_bytes(), written)

    def test_the_newest_vsix_is_the_one_installed(self):
        for name in ('tia-vscode-0.9.0.vsix', 'tia-vscode-0.10.0.vsix', 'other-1.0.0.vsix'):
            self.put_vsix(name)

        self.answered()

        self.assertEqual(self.installs(), [['--install-extension', str(self.clone / 'TiaVsCode' / 'tia-vscode-0.10.0.vsix')]])

    def test_an_older_version_installed_is_updated_and_a_newer_one_stays(self):
        self.put_vsix()
        self.installed('0.1.9')
        code, out = self.answered()
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.installs()), 1)

        self.code_state.joinpath('code-calls.log').unlink()
        self.installed('0.3.0')
        code, out = self.answered()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.installs(), [])
        self.assertIn(f'ok       VS Code extension tia-co-op.tia-vscode 0.3.0, newer than {self.VSIX}, left as it is\n', out)

    def test_an_extension_installed_by_hand_gets_the_clone_with_no_vsix_here(self):
        self.installed('0.2.0')

        code, out = self.answered()

        self.assertEqual(code, 0, out)
        self.assertEqual(self.installs(), [])
        self.assertEqual(self.clone_path(), str(self.clone))

    def test_settings_with_comments_keep_them_and_every_other_setting(self):
        self.installed('0.2.0')
        self.settings.parent.mkdir(parents=True)
        text = ('// the settings of a person\r\n{\r\n\t"editor.fontSize": 14, // big\r\n\t/* a block, with a { in it */\r\n'
                '\t"files.exclude": {"**/out": true,},\r\n}\r\n')
        self.settings.write_bytes(b'\xef\xbb\xbf' + text.encode())

        code, out = self.answered()

        self.assertEqual(code, 0, out)
        member = '"tiaCoop.clonePath": ' + json.dumps(str(self.clone)) + ','
        self.assertEqual(self.settings.read_bytes(), b'\xef\xbb\xbf' + text.replace('{\r\n', '{\r\n\t' + member + '\r\n', 1).encode())

    def test_an_empty_value_or_one_that_is_no_text_takes_this_clone(self):
        self.installed('0.2.0')
        self.settings.parent.mkdir(parents=True)
        for value in ('""', '"  "', 'null', '5'):
            with self.subTest(value):
                self.settings.write_text('{\n  "a": 1,\n  "tiaCoop.clonePath": ' + value + '\n}\n', encoding='utf-8')

                code, out = self.answered()

                self.assertEqual(code, 0, out)
                self.assertEqual(self.settings.read_text(encoding='utf-8'), '{\n  "a": 1,\n  "tiaCoop.clonePath": ' + json.dumps(str(self.clone)) + '\n}\n')

    def test_another_clone_stays(self):
        self.installed('0.2.0')
        self.settings.parent.mkdir(parents=True)
        self.settings.write_text(json.dumps({'tiaCoop.clonePath': r'C:\Other\Clone'}), encoding='utf-8')
        before = self.settings.read_bytes()

        code, out = self.answered()

        self.assertEqual(code, 0, out)
        self.assertIn(r'ok       VS Code extension: tiaCoop.clonePath is C:\Other\Clone, left as it is.', out)
        self.assertEqual(self.settings.read_bytes(), before)

    def test_settings_it_cannot_write_into_with_the_rest_kept_stay_and_are_left_for_a_person(self):
        self.installed('0.2.0')
        self.settings.parent.mkdir(parents=True)
        # the setting twice, once in a comment: replacing one cannot be told right from the text
        text = '{\n  // "tiaCoop.clonePath": "C:\\\\Old",\n  "tiaCoop.clonePath": ""\n}\n'
        self.settings.write_text(text, encoding='utf-8')

        code, out = self.answered()

        self.assertEqual(code, 0, out)
        self.assertIn('warning  VS Code extension: tiaCoop.clonePath cannot be written into', out)
        self.assertIn(f'- Add "tiaCoop.clonePath": {json.dumps(str(self.clone))} to {self.settings}.', out)
        self.assertEqual(self.settings.read_text(encoding='utf-8'), text)

    def test_settings_that_cannot_be_read_stay_with_a_warning(self):
        self.installed('0.2.0')
        self.settings.parent.mkdir(parents=True)
        self.settings.write_text('{not json', encoding='utf-8')

        code, out = self.answered()

        self.assertEqual(code, 0, out)
        self.assertIn(f'warning  VS Code extension: {self.settings} cannot be read', out)
        self.assertEqual(self.settings.read_text(encoding='utf-8'), '{not json')

    def test_a_failed_install_is_a_warning_and_sets_no_clone(self):
        self.put_vsix()
        self.extra_env['FAKE_CODE_FAIL'] = '--install-extension'

        code, out = self.answered()

        self.assertEqual(code, 0, out)
        self.assertIn('warning  VS Code extension: code --install-extension failed:\n         Failed Installing Extensions:', out)
        self.assertFalse(self.settings.exists())

    def test_a_list_that_fails_is_a_warning(self):
        self.put_vsix()
        self.extra_env['FAKE_CODE_FAIL'] = '--list-extensions'

        code, out = self.answered()

        self.assertEqual(code, 0, out)
        self.assertIn('warning  VS Code extension: code --list-extensions failed:', out)
        self.assertEqual(self.installs(), [])

    def test_the_id_is_the_extensions(self):
        package = json.loads((REPO / 'TiaVsCode' / 'package.json').read_text(encoding='utf-8'))
        setup = load_setup()
        self.assertEqual(setup.EXTENSION, f'{package["publisher"]}.{package["name"]}')
        self.assertTrue(setup.VSIX.fullmatch(f'{package["name"]}-{package["version"]}.vsix'))
        self.assertIn(setup.CLONE_SETTING, package['contributes']['configuration']['properties'])


class TheListOfGitsNames(unittest.TestCase):
    """GIT_CONTEXT holds every name git reads a repo from: a git that knows one more fails this."""

    def test_it_holds_every_name_git_gives(self):
        names = subprocess.run(['git', 'rev-parse', '--local-env-vars'], capture_output=True, text=True, check=True).stdout.split()
        self.assertIn('GIT_DIR', names)
        self.assertEqual([name for name in names if name not in load_setup().GIT_CONTEXT], [])


if __name__ == '__main__':
    unittest.main()
