"""Every state of the three rows that change with what is already there, read as the window shows them: the project repos
folder, the MCP server tia and the block viewer. Each combination is set up in a temp clone with a temp home (the setup
tests' fixture), or under a registry key of the test's own, and its words are held whole."""
import importlib.util
import itertools
import json
import os
from unittest import mock

from TiaChangeReports.tests import registry_guard
from TiaChangeReports.viewer import register
from tools.setup.tests.test_setup import SCRIPT_ARGS, SetupCase
from tools.setup.window import model, viewer

NEW, OLD = r'C:\Work\Repos', r'C:\Work\Old'
OTHER_CLONE = r'C:\Work\other\TiaBridge\TiaBridge.ps1'
COMMAND = r'C:\Tools\tool.ps1'
REMOVE_LOCAL = ['pushd "', 'claude mcp remove --scope local tia']    # to the clone first: from a terminal opened anywhere, on any drive
FORM = 'powershell.exe -NoProfile -STA -ExecutionPolicy Bypass -File '


class Rows(SetupCase):
    def setup_module(self):
        patch = mock.patch.dict(os.environ, {**self.env(), 'SystemRoot': str(self.system_root)}, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        spec = importlib.util.spec_from_file_location('first_setup_states', self.clone / 'tools' / 'setup' / 'setup.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module


class Folder(Rows):
    """The folder: none stored, the same stored, another stored; the rules of the new folder none, some or all there; the
    rules of an old folder none or some, or Claude Code's settings that cannot be read. The field holds the new folder, as
    the window plans for it. The row is the bridge's: Claude Code's rules show in its own row (ClaudeRules), but for those
    of the old folder, which a new one moves."""

    def folder_row(self, setup, stored, new_rules, old_rules):
        bridge = {'tiaRoot': str(self.tia)}
        if stored != 'none':
            bridge['projectsRoot'] = NEW if stored == 'same' else OLD
        self.bridge_settings.write_text(json.dumps(bridge))
        allow = {'none': [], 'some': setup.allow_rules(NEW)[:3], 'all': setup.allow_rules(NEW)}[new_rules]
        allow = allow + {'none': [], 'some': setup.allow_rules(OLD)[:3], 'unreadable': []}[old_rules] + ['Bash(a rule of my own)']
        self.user_settings.write_text('{ not json' if old_rules == 'unreadable' else json.dumps({'permissions': {'allow': allow}}))
        look = model.with_folder(model.Look(clone=str(self.clone), claude='claude'), setup, NEW)
        return model.topic_row(look, 'projectsRoot')

    def expected(self, stored, new_rules, old_rules):
        if stored == 'same':
            return 'ok', [f'Folder: {NEW}', 'The bridge makes its sessions folder there, _bridge\\sessions, each time a client starts it.']
        lines = ['Not saved. Save writes:', f'Folder: {NEW}' + (f' (in place of {OLD})' if stored == 'other' else ''), 'Saved in: TiaBridge\\settings.json']
        if stored == 'other' and old_rules == 'some':
            lines.append(f"Claude Code's allow rules on the old folder move to this one, in {self.user_settings}.")
        if stored == 'other' and old_rules == 'unreadable':
            lines.append(f"Claude Code's allow rules on the old folder do not move: {self.user_settings} cannot be read.")
        return 'todo', lines

    def test_every_combination_reads_as_written(self):
        setup = self.setup_module()
        for stored, new_rules, old_rules in itertools.product(('none', 'same', 'other'), ('none', 'some', 'all'), ('none', 'some', 'unreadable')):
            with self.subTest(stored=stored, new_rules=new_rules, old_rules=old_rules):
                row = self.folder_row(setup, stored, new_rules, old_rules)
                self.assertEqual((row.state, row.text.split('\n')), self.expected(stored, new_rules, old_rules))
                self.assertEqual([a.label for a in row.actions if a.kind == 'make'], [] if row.state == 'ok' else ['Save'])


class ClaudeRules(Rows):
    """Claude Code's allow rules on the stored folder: none, some, one short or all there."""

    def rules_row(self, setup, allow):
        self.bridge_settings.write_text(json.dumps({'tiaRoot': str(self.tia), 'projectsRoot': NEW}))
        self.user_settings.write_text(json.dumps({'permissions': {'allow': allow + ['Bash(a rule of my own)']}}))
        return model.topic_row(model.Look(clone=str(self.clone), claude='claude', findings={'Claude Code': setup.claude_rules_step()}), 'Claude Code')

    def test_every_count_reads_as_written(self):
        setup = self.setup_module()
        rules = setup.allow_rules(NEW)
        for allow, state, text in ((rules, 'ok', f'It may read, edit and use git in the project repos folder: 6 allow rules, in {self.user_settings}.'),
                                   ([], 'todo', f'It may not read, edit and use git in the project repos folder yet. Add rules writes 6 allow rules in {self.user_settings}.'),
                                   (rules[:3], 'todo', f'It may not read, edit and use git in the project repos folder yet. Add rules writes 3 allow rules in {self.user_settings}.'),
                                   (rules[1:], 'todo', f'It may not read, edit and use git in the project repos folder yet. Add rules writes 1 allow rule in {self.user_settings}.')):
            with self.subTest(len(allow)):
                row = self.rules_row(setup, allow)
                self.assertEqual((row.state, row.text), (state, text))
                self.assertEqual([a.label for a in row.actions if a.kind == 'make'], [] if state == 'ok' else ['Add rules'])

    def test_no_folder_stored_says_nothing_of_them(self):
        setup = self.setup_module()
        self.bridge_settings.write_text(json.dumps({'tiaRoot': str(self.tia)}))
        self.assertEqual(setup.claude_rules_step(), [])


class Server(Rows):
    """The server tia: of your Windows user none, this clone's, another clone's or another command; of this folder the same."""
    flags = ('--client', 'claude-code')

    def server_row(self, setup, user, local):
        script = {'this': str(self.clone / 'TiaBridge' / 'TiaBridge.ps1'), 'clone': OTHER_CLONE, 'command': COMMAND}
        state = {}
        if user != 'none':
            state['mcpServers'] = {'tia': {'type': 'stdio', 'command': 'powershell.exe', 'args': [*SCRIPT_ARGS, script[user]]}}
        if local != 'none':
            state['projects'] = {self.clone.as_posix(): {'mcpServers': {'tia': {'type': 'stdio', 'command': 'powershell.exe', 'args': [*SCRIPT_ARGS, script[local]]}}}}
        (self.config / '.claude.json').write_text(json.dumps(state))
        return model.topic_row(model.Look(clone=str(self.clone), claude='claude', findings={'Claude Code': setup.server_step('claude')}),
                               'Claude Code')

    def expected(self, user, local):
        """(state, [(the start of each text, its commands' starts)])."""
        if local in ('clone', 'command'):       # a session here starts that one, whatever your Windows user's is
            too = ' too' if user == 'this' else ''
            return 'missing', [("In this folder tia is a server that is not this clone's, and a session here starts it" + (' in place of the one of your Windows user' if user != 'none' else '') + '. It stays as it is. '
                                f'To start this clone here{too}, run these in a terminal, then press Refresh and Register:', REMOVE_LOCAL)]
        if user == 'none' and local == 'this':      # a session here starts this clone already
            return 'todo', [('Registered for this folder only: it starts the bridge of this clone. Register adds it for your Windows '
                             'user too, for sessions in other folders,', ['claude mcp add --scope user tia'])]
        if user == 'none':
            return 'todo', [('Not registered. Register adds it for your Windows user,', ['claude mcp add --scope user tia'])]
        if user == 'this':
            return 'ok', [('Registered for your Windows user: it starts the bridge of this clone.', [])]
        if local == 'none':
            return 'todo', [("Not registered. Register adds it for this folder only, beside the one of your Windows user, which is not this clone's,",
                             ['claude mcp add --scope local tia'])]
        return 'ok', [("Registered for this folder; the one of your Windows user is not this clone's.", ['claude mcp remove --scope user tia'])]

    def test_every_combination_reads_as_written_each_text_before_its_commands(self):
        setup = self.setup_module()
        for user, local in itertools.product(('none', 'this', 'clone', 'command'), repeat=2):
            with self.subTest(user=user, local=local):
                row = self.server_row(setup, user, local)
                state, blocks = self.expected(user, local)
                self.assertEqual(row.state, state)
                self.assertEqual(len(row.blocks), len(blocks), row.blocks)
                for (text, commands), (start, command_starts) in zip(row.blocks, blocks):
                    self.assertTrue(text.startswith(start), (text, start))
                    self.assertEqual(len(commands), len(command_starts))
                    for command, command_start in zip(commands, command_starts):
                        self.assertTrue(command.startswith(command_start), command)

    def test_what_another_one_runs_is_in_the_detail(self):
        setup = self.setup_module()
        self.assertEqual(self.server_row(setup, 'clone', 'none').details, [f'For your Windows user tia runs {FORM}{OTHER_CLONE}.'])
        self.assertEqual(self.server_row(setup, 'this', 'command').details, [f'In this folder tia runs {FORM}{COMMAND}.'])
        self.assertEqual(self.server_row(setup, 'command', 'clone').details, [f'In this folder tia runs {FORM}{OTHER_CLONE}.'])

    def test_the_command_says_once_that_this_folder_starts_another_and_adds_nothing_beside_it(self):
        """Your Windows user's tia none or this clone's: a session here starts this folder's, so --client claude-code adds
        nothing, and the run fails until this folder's is taken out."""
        setup = self.setup_module()
        for user in ('none', 'this'):
            with self.subTest(user=user):
                self.server_row(setup, user, 'command')
                code, out = self.answered()      # the command, in a process of its own with the fixture's environment
                self.assertEqual(code, 1, out)
                lines = [line for line in out.splitlines() if 'in this folder tia runs' in line]
                self.assertEqual(len(lines), 1, out)
                self.assertTrue(lines[0].startswith(f'missing  Claude Code: MCP server tia: in this folder tia runs {FORM}{COMMAND}, and a session here starts it'
                                                    + (' in place of the one of your Windows user' if user == 'this' else '') + '. It stays as it is.'), out)
                self.assertNotIn('registered, user scope', out)


class NoServer(Rows):
    """Each row that names a tia setup cannot read as a server, as the window shows it: Claude Code's of this folder, of
    your Windows user, of another spelling of this folder and of this clone's .mcp.json; VS Code's, Cursor's and Codex's.
    Its sentence says so, and its detail gives the value as it is, with no word of what it runs or starts."""
    # each value there, as setup writes it
    VALUES = {'{}': {}, '[]': [], '{"args": ["a"]}': {'args': ['a']}, '""': {'command': ''}, '{"type": "stdio"}': {'type': 'stdio'}}
    CODEX = {'""': 'command = ""', '{"url": "http://localhost:1"}': 'url = "http://localhost:1"'}

    def claude_row(self, setup, state, project=None):
        (self.config / '.claude.json').write_text(json.dumps(state))
        mcp = self.clone / '.mcp.json'
        mcp.unlink(missing_ok=True)
        if project is not None:
            mcp.write_text(json.dumps({'mcpServers': {'tia': project}}))
        return model.topic_row(model.Look(clone=str(self.clone), claude='claude', findings={'Claude Code': setup.server_step('claude')}), 'Claude Code')

    def assert_row(self, row, sentence, details):
        self.assertIn(sentence, row.text.split('\n'), row.text)
        self.assertEqual(row.details, details)
        for text in (sentence, *details):
            self.assertNotRegex(text, r'\b(runs|starts)\b')

    def test_each_claude_code_row_says_so(self):
        setup = self.setup_module()
        this = {'type': 'stdio', 'command': 'powershell.exe', 'args': [*SCRIPT_ARGS, str(self.clone / 'TiaBridge' / 'TiaBridge.ps1')]}
        here, there = self.clone.as_posix(), self.clone.as_posix().upper()
        for written, value in self.VALUES.items():
            with self.subTest(value=value, of='this folder'):
                self.assert_row(self.claude_row(setup, {'projects': {here: {'mcpServers': {'tia': value}}}}),
                                'In this folder tia is none setup can read as a server. It stays as it is. To start this clone here, run these in a terminal, '
                                'then press Refresh and Register:', [f'In this folder tia is {written}.'])
            with self.subTest(value=value, of='your Windows user'):
                row = self.claude_row(setup, {'mcpServers': {'tia': value}})
                self.assertEqual(row.details, [f'For your Windows user tia is {written}.'])
                self.assertNotRegex(row.text, r'\b(runs|starts)\b')
            with self.subTest(value=value, of='another spelling'):
                self.assert_row(self.claude_row(setup, {'mcpServers': {'tia': this}, 'projects': {there: {'mcpServers': {'tia': value}}}}),
                                f'In {there}, this folder in another spelling, tia is none setup can read as a server. It stays as it is.', [f'In {there} tia is {written}.'])
            with self.subTest(value=value, of='.mcp.json'):
                self.assert_row(self.claude_row(setup, {}, value),
                                "This clone's .mcp.json has a tia too, which is none setup can read as a server. Taking it out of .mcp.json clears this line; then press Refresh.",
                                [f'In .mcp.json tia is {written}.'])

    def test_each_row_of_vs_code_cursor_and_codex_says_so(self):
        setup = self.setup_module()
        cases = [(topic, path, json.dumps({key: {'tia': value}}), written, step) for topic, path, key, step in (
                     ('VS Code', self.vscode(), 'servers', lambda: setup.json_client_step('vscode', True)),
                     ('Cursor', self.cursor(), 'mcpServers', lambda: setup.json_client_step('cursor', True)))
                 for written, value in self.VALUES.items()]
        cases += [('Codex', self.codex(), f'[mcp_servers.tia]\n{table}\n', written, lambda: setup.codex_step(True)) for written, table in self.CODEX.items()]
        for topic, path, text, written, step in cases:
            with self.subTest(topic=topic, text=text):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding='utf-8')
                row = model.topic_row(model.Look(clone=str(self.clone), claude='claude', findings={topic: step()}), topic)
                sentence = row.text.split('\n')[0]
                self.assertTrue(sentence.startswith('Its tia is none setup can read as a server, so it stays as it is. To have setup read it, put it in the form below, or take '),
                                sentence)
                self.assert_row(row, sentence, [f'tia is {written}.'])
                path.unlink()


class Viewer(Rows):
    """The viewer's two rows, each in every state of the other: the double-click on .s7dcl not registered, this clone's,
    another clone's, with "Open with" for .s7dcl naming another program or not; the .xml entry not there, its program id
    alone, its value alone, this clone's, another clone's. Under a key of the test's own (registry_guard)."""

    def setUp(self):
        super().setUp()
        root = registry_guard.own_key(self, 'TiaCoopSetupStates')
        self.keys = (root + r'\Classes', root + r'\UserChoice')
        self.other = register.command(r'C:\Work\other\TiaChangeReports\viewer')

    def make(self, s7dcl, xml, chosen):
        classes = self.keys[0]
        for key in self.keys:
            register.delete_tree(*key.rsplit('\\', 1))
        if s7dcl != 'none':
            register.register(None if s7dcl == 'this' else self.other, *self.keys, notify=False)
        if xml != 'none':
            register.register_xml(self.other if xml == 'other' else None, classes, notify=False)
        if xml == 'id alone':
            register.delete_value(classes, register.XML_LIST, register.XML_PROGID)
        if xml == 'value alone':
            register.delete_tree(classes, register.XML_PROGID)
        if chosen:
            register.write_value(self.keys[1], '', 'Other.Editor', 'ProgId')

    def rows(self):
        return model.page_rows(model.Look(clone=str(self.clone), viewer=viewer.state(*self.keys)), 'viewer')

    def test_every_combination_of_both_rows_reads_as_written(self):
        key = 'HKEY_CURRENT_USER\\' + self.keys[0]
        note = ('Windows opens .s7dcl files with Other.Editor, as chosen in "Open with": right-click one, Open with, Choose another app, '
                'Block viewer, Always.')
        writes = [f'{key}\\TiaChangeReports.BlockViewer.Xml: the program and its open command',
                  f'{key}\\.xml\\OpenWithProgids: the value TiaChangeReports.BlockViewer.Xml, which lists it in "Open with" for .xml files; '
                  'what opens .xml files stays']
        s7dcl_rows = {
            'none': ('todo', 'Not registered. Register sets it up for your Windows user only, to open with:', [register.command()],
                     [f'{key}\\TiaChangeReports.BlockViewer: the program and its open command', f'{key}\\.s7dcl: the program a double-click opens'],
                     ['Register']),
            'this': ('ok', 'Registered for this clone.', [], [], ['Unregister']),
            'other': ('warning', 'Registered for another clone. Register this clone to take it over.', [], [f'It opens with: {self.other}'],
                      ['Register this clone', 'Unregister'])}
        not_listed = ('todo', 'Not listed. Register lists it for your Windows user only, to open with:', [register.command()], writes,
                      ['Register'])
        xml_rows = {
            'none': not_listed, 'id alone': not_listed, 'value alone': not_listed,
            'this': ('ok', 'Listed for this clone.', [], writes, ['Unregister']),
            'other': ('warning', 'Listed for another clone. Register this clone to take it over.', [], [f'It opens with: {self.other}', *writes],
                      ['Register this clone', 'Unregister'])}
        for s7dcl, xml, chosen in itertools.product(s7dcl_rows, xml_rows, (False, True)):
            with self.subTest(s7dcl=s7dcl, xml=xml, chosen=chosen):
                self.make(s7dcl, xml, chosen)
                first, second = self.rows()
                self.assertEqual((first.title, second.title), ('Block viewer (.s7dcl)', 'Block viewer in "Open with" (.xml)'))
                self.assertEqual((first.state, first.text, first.commands, first.details, [a.label for a in first.actions]), s7dcl_rows[s7dcl])
                self.assertEqual(first.note, note if chosen else '')
                self.assertEqual((second.state, second.text, second.commands, second.details, [a.label for a in second.actions]), xml_rows[xml])
                self.assertEqual(second.note, '')

    def test_a_button_of_one_row_leaves_the_other_row_as_it_was(self):
        presses = {'register': (0, lambda: viewer.register(*self.keys)), 'unregister': (0, lambda: viewer.unregister(self.keys[0])),
                   'register xml': (1, lambda: viewer.register_xml(self.keys[0])),
                   'unregister xml': (1, lambda: viewer.unregister_xml(self.keys[0]))}
        for s7dcl, xml, (name, (pressed, press)) in itertools.product(('none', 'this', 'other'), ('none', 'id alone', 'value alone', 'this', 'other'),
                                                                      presses.items()):
            with self.subTest(s7dcl=s7dcl, xml=xml, pressed=name):
                self.make(s7dcl, xml, False)
                before = self.rows()[1 - pressed]
                failed, text = press()
                self.assertFalse(failed, text)
                self.assertEqual(self.rows()[1 - pressed], before)
                self.assertEqual(self.rows()[pressed].state, 'ok' if name.startswith('register') else 'todo')
