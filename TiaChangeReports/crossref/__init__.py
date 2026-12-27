"""Cross-references for an agent: where a tag, an address, a member, a block or a data type of a project repo is used,
in the few lines an answer in a conversation has room for. The bridge's tool cross_reference asks it (TiaBridge\\Tools\\
CrossReference.ps1), or a person or an agent at a prompt (__main__.py).

  Asked().answer(repo, names, block=None, device=None, access=None, limit=LIMIT, chars=None, all_to=None, lang='en-US')
                 -> {items, exported, notRead, all} (say.py); ValueError for a question that cannot be answered
          .lines(repo, names, block, device, access, lang) -> [str], every place, a line each

It reads the exports in the working tree as they are at that moment, an agent's edits not imported yet with them, and
never TIA. The engine is TiaChangeReports.xref; this package turns a name into what it stands for (names.py), collects
its uses (uses.py), those in the HMI too (hmi.py), keeps the project read between questions (project.py), and says them
short and whole (say.py).

What an answer rests on, it says: exported, when the whole project was last exported; notRead, what no answer covers:
the blocks and files no reader reads (know-how protected, GRAPH, a file that is cut), the objects TIA did not export, an
HMI that is in no export. Nothing is cut in silence: past limit a list says how many places it leaves out, and all_to
gets every one of them, a line each. block: the block a #name is of; for any other name only the uses in that block.
"""
import collections
import os

from .. import s7dcl
from . import names as naming, say, uses
from .project import Project

KEPT_PROJECTS = 4
LIMIT = 25                                          # places given of a name, unless asked for more
MATCHES = 40                                        # names given for a pattern
SIMILAR = 8                                         # and for a name nothing has
ACCESS = ('read', 'write')


class Asked:
    """The projects asked about, the newest KEPT_PROJECTS used kept read."""

    def __init__(self):
        self._projects = collections.OrderedDict()

    def _project(self, repo, lang):
        if not os.path.isdir(repo):
            raise ValueError('no such folder: %s' % repo)
        s7dcl.LANG = lang
        key = os.path.normcase(os.path.abspath(repo)), lang
        project = self._projects.pop(key, None) or Project(repo)
        self._projects[key] = project
        while len(self._projects) > KEPT_PROJECTS:
            self._projects.popitem(last=False)
        return project.look()

    def answer(self, repo, names, block=None, device=None, access=None, limit=LIMIT, chars=None, all_to=None,
               lang='en-US'):
        project, items = self._ask(repo, names, block, device, access, lang)
        return say.answer(project, items, max(1, limit), chars, all_to)

    def lines(self, repo, names, block=None, device=None, access=None, lang='en-US'):
        project, items = self._ask(repo, names, block, device, access, lang)
        return [line for item in items for line in say.lines(project, item)]

    def _ask(self, repo, names, block, device, access, lang):
        names = [n.strip() for n in ([names] if isinstance(names, str) else names) if n and n.strip()]
        if not names:
            raise ValueError('names is empty: give what to look up, as "Motor".Speed, Start_PB, %I0.0, FB_Motor, Pump*')
        if access and access not in ACCESS:
            raise ValueError('access is read or write, not %s' % access)
        project = self._project(repo, lang)
        if not project.index.blocks and not project.index.plc_tags:
            raise ValueError('no exported block or PLC tag table in %s: export the project first' % project.root)
        device = naming.device_of(project.index, device)
        return project, [item for name in names for item in self._items(project, name, block, device, access)]

    @staticmethod
    def _items(project, name, block, device, access):
        if ('*' in name or '?' in name) and '[' not in name:
            found = naming.matching(project, name, device)
            return [say.Names(name, found, MATCHES)]
        if name.startswith('#') and not block:
            return [say.Unknown(name, 'a member of a block: give the block too', _declaring(project, name))]
        if block and not any(naming.find_block(project.index, block, d)
                             for d in ([device] if device else naming.devices(project.index))):
            unread = naming.does_not_read(project, block)
            raise ValueError('the export of the block %s does not read: %s' % (block, unread) if unread else
                             'no block %s in the exports' % block)

        def unknown(why):
            unread = naming.does_not_read(project, name)
            return say.Unknown(name, 'its export does not read (%s)' % unread if unread else why,
                               naming.similar(project, name, device)[:SIMILAR])
        out = []
        for s in naming.subjects(project, name, block, device):
            within = naming.find_block(project.index, block, s.device) if block and s.kind != 'member' else None
            item = uses.item(project, s, access, within)
            out.append(item if item.declared or item.used() else unknown(item.what + ', and no block names it'))
        if not out and naming.is_number(name):
            return [unknown('no block of this number in the exports, '
                            'which do not tell the number of one TIA numbers itself')]
        return out or [unknown('no tag, DB, block or data type in the exports has this name, and no block names one')]


def _declaring(project, name):
    first = (name.lstrip('#').strip('"').split('.')[0].split('[')[0]).casefold()
    return [naming.Found(naming.block_label(bx), 'declares it', bx.path) for bx in project.index.blocks.values()
            if (('f', first),) in bx.defs and bx.kind not in ('DATA_BLOCK', 'TYPE') and not bx.is_library][:SIMILAR]
