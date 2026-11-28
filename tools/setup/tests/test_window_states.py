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
REMOVE_LOCAL = ['cd "', 'claude mcp remove --scope local tia']    # cd to the clone first: from a terminal opened anywhere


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
        holder = {'clone': 'another clone', 'command': 'another command'}
        before_yours = (f'In this folder, though, {holder.get(local)} is registered, and a session here starts that one.', REMOVE_LOCAL)
        if user == 'none' and local == 'this':      # a session here starts this clone already
            return 'todo', [('Registered for this folder only, so a session here starts this clone. Register adds it for your Windows '
                             'user too, for sessions in other folders,', ['claude mcp add --scope user tia'])]
        if user == 'none':
            blocks = [('Not registered. Register adds it for your Windows user,', ['claude mcp add --scope user tia'])]
            return 'todo', blocks + ([before_yours] if local in holder else [])
        if user == 'this':
            ok = ('Registered for your Windows user: it starts the bridge of this clone.', [])
            return ('warning', [ok, before_yours]) if local in holder else ('ok', [ok])
        if local == 'none':
            return 'todo', [(f'Not registered. Register adds it for this folder only, as {holder[user]} has it for your Windows user,',
                             ['claude mcp add --scope local tia'])]
        if local == 'this':
            return 'ok', [(f'Registered for this folder; {holder[user]} has it for your Windows user.', ['claude mcp remove --scope user tia'])]
        return 'missing', [(f'Registered in this folder for {holder[local]}, which a session here starts; it stays as it is. To start '
                            'this clone here, run these in a terminal, then press Refresh and Register:', REMOVE_LOCAL)]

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
        self.assertEqual(self.server_row(setup, 'clone', 'none').details, [f'For your Windows user, in other folders, tia starts {OTHER_CLONE}.'])
        self.assertEqual(self.server_row(setup, 'this', 'command').details, [f'In this folder tia starts {COMMAND}.'])
        self.assertEqual(self.server_row(setup, 'command', 'clone').details, [f'In this folder tia starts {OTHER_CLONE}.'])

    def test_the_command_says_once_that_this_folder_starts_another_and_its_exit_code_stays(self):
        """Both states the warning comes in: your Windows user's tia none, which setup then registers, and this clone's.
        A warning is no failure: setup's exit code is that of the same run without it."""
        setup = self.setup_module()
        for user, line_before in (('none', 'done     Claude Code: MCP server tia registered, user scope'), ('this', 'ok       Claude Code: MCP server tia')):
            with self.subTest(user=user):
                self.server_row(setup, user, 'command')
                code, out = self.answered()      # the command, in a process of its own with the fixture's environment
                self.assertEqual(code, 0, out)
                lines = out.splitlines()
                warnings = [i for i, line in enumerate(lines) if 'which a session here starts in place of the one of your Windows user' in line]
                self.assertEqual(len(warnings), 1, out)
                self.assertTrue(lines[warnings[0]].startswith('warning  Claude Code: MCP server tia: in this folder it is registered for '), out)
                self.assertEqual(lines[warnings[0] - 1], line_before, out)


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
