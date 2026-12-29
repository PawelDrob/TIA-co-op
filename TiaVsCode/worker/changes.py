"""diff_manifest and diff_object: what changed between two states of a project repo, object by object, and one object's
diff drawn as the change report draws it, cached.

  diff_manifest(repo, rev1, rev2='WORKTREE', lang='en-US') -> {manifest, before, after, objects, otherFiles,
                                                               notCompared}
  diff_object(manifest, object) -> {html, cached}

A revision is a commit (any name git takes), STAGED (the index) or WORKTREE (the working tree, as the report's --git
reads it: tracked and untracked files, not the ignored ones); WORKTREE only as rev2. STAGED is read as a commit of the
index: git write-tree and git commit-tree write its tree and a commit that no ref names, as git stash does, with a fixed
author and time, so the same index is the same commit; nothing else of the repo changes, and git gc takes them away.
While the index holds the bytes it held, on the same HEAD, that commit is not made again (Changes._staged).

A manifest asks git in few processes, each a start of 10 to 20 ms: one git rev-parse for the repo's top and state and
the commits (resolve), the working tree listed once with its untracked files marked, and one git cat-file --batch for
every file the report and the HMI part read (source.batch); the HMI part takes its listing of a commit from the
report's (hmipreview.sides.listed). An object drawn asks one git cat-file too, beside the hashes of the working tree
(below): what the blocks call and the PLC tags of both sides are read for the first of a manifest (Manifest.lookups).

The manifest reads what the report reads (TiaChangeReports.__main__ for --git), without drawing: the blocks with a changed
file (source.git_snapshots), paired as the report pairs them (source.pair_blocks), the PLC tag tables (plctags.compare)
and the HMI objects (hmi.compare: those not 'same' and those whose file differs). objects, in that order:
  {id, kind: block | plcTags | hmi, name, state, folder: [TIA's folders], before: {path, files} | null, after: ...}
    state: of a block new, deleted or changed (by its files: the report may find a changed one the same); of a table
    or an HMI object the report's. files: the paths of the object on that side, of a block its .s7dcl or .xml with its
    .s7res and .libinfo beside it. An HMI object also has hmiKind (screen, tagtable, graphic, ...).
otherFiles: the changed files nothing of the report reads (otherfiles.py), as the page names them; notCompared:
[{path, reason}] the files the report does not compare (skipped, outside the export folders, unreadable).

diff_object draws one object of a manifest as the report's page of the two sides draws it: a block through
compare_snapshots on the manifest's blocks of its name, paired as the manifest paired them (a block deleted from one PLC
and one of its name new in another are two, as on the page), on the two sides restricted to their files, so that a
program block and its library type are linked as on the page (one change shown once, the type's version, "differs from
library type"); a table or an HMI object from the manifest's comparison of all of them (a tag moved between tables is
told so), made into the page's part of all of them, which decides each one's key and the device in its header, and cut
to the one. The fragment (page.render(fragment=True)) is in TIA's own colours, --theme tia, so the cache holds no
theme: the extension lays the block of the theme over the fragment, in the page's head, where it wins by its selector;
TiaVsCode\\src\\webview.ts has how. An HMI fragment holds the documents of the object and of what it is drawn with
(templates, text and graphic lists, graphics), not those of the other objects of the repo.

The cache key (cache.key) holds: the manifest's language and the two sides' labels (the page names them); the commit of
each side, STAGED's too, which fixes every file git reads of it (None: the working tree); whether the pair is read as a
project repo (source._in_layout, which every file of the repo decides, a README too); the object's kind; the paths and
blob ids of its own files on both sides; per side a hash of the blob ids of every file its kind is drawn with
(Manifest.drawn_with: a block every .s7dcl, .s7res, .libinfo and .xml, where the calls' interfaces come from, Callees; a
table every .xml but the HMI's, as a table is drawn with the others; an HMI object hmi/ and project/graphics/); what it
is drawn with that the files changed choose (Manifest.drawn_together: a block's blocks of its name as paired, a
table's tables compared); and cache.RENDERER. A cached fragment is answered from memory and the cache, with no git.
The manifest reads each side by its commit, resolved when it is made, and hashes the working tree before it reads it;
before drawing an object of WORKTREE, after drawing it (before storing it) and when the draw fails, the worker hashes
the working tree again: a file the object is drawn with that changed since the manifest, or a pair no longer read as
it was, is STALE_MANIFEST, so no fragment is stored under a key of another state, nor answered. The hash before the
draw tells a file written since the manifest and written back while the draw ran.
"""
import collections
import copy
import datetime
import hashlib
import json
import os
import subprocess
import uuid

from TiaChangeReports import hmi, plctags, s7dcl
from TiaChangeReports.compare import Callees, compare_snapshots
from TiaChangeReports.kept import Side
from TiaChangeReports.otherfiles import other_files
from TiaChangeReports.page import _folders, across_names, render
from TiaChangeReports.source import (_FULL_ID, GIT_CONTEXT, LOADED, REPO_STATE, _in_layout, batch, commit_tree,
                                     git_snapshots, not_compared, pair_blocks, skipped, stem)

from . import cache as cache_code
from .objects import DRAWN_WITH, TIA
from .server import STALE_MANIFEST, UNKNOWN_MANIFEST, RequestError

WORKTREE, STAGED = 'WORKTREE', 'STAGED'
KEPT = 16                   # manifests kept in memory, the newest
# The index as a commit: always the same author and time, so one index is one commit
STAGED_AUTHOR = {'GIT_AUTHOR_NAME': 'TiaVsCode', 'GIT_AUTHOR_EMAIL': 'staged@tiavscode.invalid',
                 'GIT_AUTHOR_DATE': '2000-01-01T00:00:00Z', 'GIT_COMMITTER_NAME': 'TiaVsCode',
                 'GIT_COMMITTER_EMAIL': 'staged@tiavscode.invalid', 'GIT_COMMITTER_DATE': '2000-01-01T00:00:00Z'}
STAGED_TIME = int(datetime.datetime.fromisoformat(STAGED_AUTHOR['GIT_AUTHOR_DATE']).timestamp())
ASK = object()              # staged_commit's head: ask git
HMI_ROOTS = tuple(r + '/' for r in ('hmi', 'project/graphics'))


def git(top, *args, input=None, env=None):
    """git's stdout in top, without a parent git's context; ValueError with git's words when it fails."""
    clean = {k: v for k, v in os.environ.items() if k not in GIT_CONTEXT}
    clean.update(env or {})
    try:
        r = subprocess.run(['git', '-C', top, '-c', 'core.quotepath=off'] + list(args), input=input or b'',
                           capture_output=True, env=clean, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except OSError as ex:
        raise ValueError('git: %s' % ex)
    if r.returncode:
        raise ValueError('git %s in %s: %s' % (args[0], top, r.stderr.decode('utf-8', 'replace').strip()))
    return r.stdout


def _names(out):
    return [p for p in out.decode('utf-8').split('\0') if p]


def toplevel(repo):
    if not os.path.isdir(repo):
        raise ValueError('not a folder: %s' % repo)
    return os.path.normpath(git(repo, 'rev-parse', '--show-toplevel').decode('utf-8').strip())


def top_and_state(repo):
    """(the top, the repo's state) of the repo holding the folder repo, in one git rev-parse: the state as
    source.repo_state gives it, which what is kept of the repo is read under."""
    if not os.path.isdir(repo):
        raise ValueError('not a folder: %s' % repo)
    top, state = git(repo, 'rev-parse', '--show-toplevel', *REPO_STATE).decode('utf-8').split('\n', 1)
    return os.path.normpath(top), state


def resolve(repo, revs, short=None):
    """(top, git folder, common git folder, state, commits, short name) of the repo holding the folder repo, in one git
    rev-parse: the top, the folder of its index, the folder of its objects, its state (as top_and_state gives it), the
    commit each of revs names, and the short name of the commit of short, one of revs (None: none asked). None where
    this one call does not tell them as the calls it stands for do (top_and_state, commit_of, label), and the caller
    asks those, for their answers and their words: a revision that starts with '-', which rev-parse reads as an option
    that may print no line, so that a replacement's line takes its place; a line more or less than asked, as of a repo
    with replacements (their names take --symbolic-full-name, after which rev-parse prints no short name) or of a
    revision it reads as a range; a commit that is no full id, as of '^...'; a short name that is none of that commit;
    any error of git. Each other revision prints a line at least, so the count of lines tells the replacements apart.
    The state is the git folder alone, as REPO_STATE prints it with no replacements."""
    if not os.path.isdir(repo) or any(r.startswith('-') for r in revs):
        return None
    args = ['rev-parse', '--show-toplevel', '--path-format=absolute', '--git-dir', '--git-common-dir',
            '--glob=refs/replace/*'] + [r + '^{commit}' for r in revs] + (['--short', short + '^{commit}'] if short else [])
    try:
        lines = git(repo, *args).decode('utf-8').split('\n')[:-1]
    except ValueError:
        return None
    if len(lines) != 3 + len(revs) + bool(short):          # replacements' ids among them, or a revision read otherwise
        return None
    top, git_dir, common = lines[:3]
    commits = lines[3:3 + len(revs)]
    name = lines[-1] if short else None
    if not all(_FULL_ID.fullmatch(c) for c in commits) or (
            short and not (len(name) >= 4 and commits[revs.index(short)].startswith(name))):
        return None
    return os.path.normpath(top), git_dir, common, common + '\n', commits, name


def commit_of(top, rev):
    """The commit a revision names (STAGED: the index as a commit)."""
    if rev == STAGED:
        return staged_commit(top)
    try:
        return git(top, 'rev-parse', '--verify', '--quiet', rev + '^{commit}').decode().strip()
    except ValueError:
        raise ValueError('no commit %s in %s' % (rev, top))


def staged_commit(top, head=ASK, objects=None):
    """The index as a commit no ref names, on HEAD when there is one. head: HEAD's commit, of a caller that resolved it
    (None: a repo with no commit yet). objects: the repo's objects folder, of a caller that read it: git commit-tree
    runs only when the commit it would make is not a file there already (staged_id, _freshened)."""
    try:
        tree = git(top, 'write-tree').decode().strip()
    except ValueError as ex:
        raise ValueError('STAGED: the index cannot be read as a tree (unmerged files?): %s' % ex)
    if head is ASK:
        try:
            head = git(top, 'rev-parse', '--verify', '--quiet', 'HEAD^{commit}').decode().strip()
        except ValueError:                               # a repo with no commit yet
            head = None
    if objects is not None and head is not None:
        made = staged_id(tree, head)
        if _freshened(objects, made):
            return made
    return git(top, 'commit-tree', tree, *(['-p', head] if head else []), '-m', 'staged',
               env=STAGED_AUTHOR).decode().strip()


def staged_id(tree, parent):
    """The id of the commit git commit-tree makes of tree on parent with STAGED_AUTHOR and the message 'staged', of
    sha1 or sha256 by the length of the ids. A config that makes it another (commit.gpgSign, i18n.commitEncoding)
    makes one that is no file yet, and git commit-tree runs."""
    who = '%s <%s> %d +0000' % (STAGED_AUTHOR['GIT_AUTHOR_NAME'], STAGED_AUTHOR['GIT_AUTHOR_EMAIL'], STAGED_TIME)
    body = ('tree %s\nparent %s\nauthor %s\ncommitter %s\n\nstaged\n' % (tree, parent, who, who)).encode()
    return hashlib.new('sha1' if len(tree) == 40 else 'sha256', b'commit %d\0' % len(body) + body).hexdigest()


def _freshened(objects, oid):
    """Is the object oid a file of its own in the objects folder (git writes a new one so; git gc packs it), its time
    set to now: as git does when it would write an object it holds, so that git gc, which prunes an object no ref
    names two weeks after its time, keeps one a manifest names."""
    try:
        os.utime(os.path.join(objects, oid[:2], oid[2:]))
        return True
    except OSError:
        return False


def _file_bytes(path):
    """The bytes of a file, None when it cannot be read."""
    try:
        with open(path, 'rb') as f:
            return f.read()
    except OSError:
        return None


def drawn(path):
    """Is a file one that a drawing reads: a block's or a table's (LOADED), or the HMI part's."""
    return path.endswith(LOADED) or path.startswith(HMI_ROOTS)


def rev_ids(top, commit, state=None):
    """{path: blob id} of the files of a commit that a drawing reads, from the report's listing of it, which it keeps
    under the repo's state for the snapshots of that commit (source.commit_tree)."""
    return {path: oid for path, oid in commit_tree(top, commit, state).items() if drawn(path)}


def worktree(top):
    """({path: blob id}, laid_out, files, others) of the working tree: the ids of the files a drawing reads, as git
    would store them (its filters applied), whether its files are a project repo's (source._in_layout), its files as
    the report lists them (source._working_files): tracked and untracked, not the ignored ones, a file gone left out,
    and the untracked ones as git ls-files --others --exclude-standard lists them. A manifest gives them to the report
    and the HMI part, which then neither list nor hash it again. -t marks each file listed (untracked: '? '), and
    lists them as without it."""
    tagged = _names(git(top, 'ls-files', '-z', '-t', '--cached', '--others', '--exclude-standard'))
    listed, others = [p[2:] for p in tagged], [p[2:] for p in tagged if p.startswith('? ')]
    files = [p for p in listed if os.path.isfile(os.path.join(top, p))]
    paths = [p for p in dict.fromkeys(files) if drawn(p)]
    ids = b''
    if paths:
        ids = git(top, 'hash-object', '--stdin-paths', input=''.join(p + '\n' for p in paths).encode('utf-8'))
    return dict(zip(paths, ids.decode().split())), _in_layout(files), files, others


def drawn_with_hash(ids, drawn_with):
    """The hash of the blob ids of the files of a side (ids) that drawn_with(path) takes."""
    return hashlib.sha256(json.dumps(sorted((p, i) for p, i in ids.items() if drawn_with(p))).encode()).hexdigest()


class Manifest:
    """What diff_object draws from: the two sides as the report reads them (before, after: source.GitSnapshot), their
    commits (None: the working tree), the blob ids of their files (ids_b, ids_a), whether the pair is read as a project
    repo (laid_out, as git_snapshots decided it for both; before_laid_out the before side's own), the blocks as paired,
    the tag tables the sides list (tables), the HMI part's comparison (hmi_changes, None without), the files not
    compared, and the objects: {id: (what the answer holds, what drawing it takes)}; once a block is drawn, what the
    blocks call and the PLC tags of both sides, read once for all of them (lookups), and once a tag is clicked the
    cross-references of both (indices, xref.XrefService); once made, what it was read from
    (reading: the top, the repo's state, the two commits, the language and the labels) and its answer but its id
    (answer). A manifest of two commits read before in a repo of the same state is a copy of the one kept, with an id
    of its own: all it is made from is kept under that state (source.repo_state), so nothing of it changes."""

    def __init__(self, top, rev2, lang, before, after, commits, ids_b, ids_a, blocks, tables, hmi_changes,
                 files_not_compared):
        self.id = uuid.uuid4().hex
        self.top, self.rev2, self.lang, self.commits = top, rev2, lang, commits
        self.before, self.after, self.ids_b, self.ids_a = before, after, ids_b, ids_a
        self.laid_out, self.before_laid_out = before.laid_out(), _in_layout(before.found())
        self.blocks, self.tables, self.hmi_changes, self.not_compared = blocks, tables, hmi_changes, files_not_compared
        self.objects = {}
        self._callees = self._sides = self.indices = None
        self._hashes = {}

    def lookups(self):
        """The compare.Callees of the before and the after side. Kept, so who reads with them and then finds a file
        written since the manifest calls forget(), as they may hold it."""
        if self._callees is None:
            self._callees = Callees(self.before), Callees(self.after)
        return self._callees

    def sides(self):
        """The two sides for the cross-references (kept.Side), on the lookups and kept with them."""
        if self._sides is None:
            self._sides = tuple(map(Side, self.lookups(), (self.ids_b, self.ids_a)))
        return self._sides

    def forget(self):
        self._callees = self._sides = None

    def drawn_with(self, kind, path):
        """Is a file one that an object of kind is drawn with. A block: every file of a block export, where the calls'
        interfaces come from (Callees), those under hmi/ too: a folder that is no project repo holds blocks anywhere,
        and a project repo reads an .xml there that holds a block as one. A tag table: every .xml but the HMI's, and
        the tables the sides list there: a folder that is no project repo holds tables anywhere, and a table is drawn
        with the others (a tag moved between them). An HMI object: hmi/ and project/graphics/."""
        if kind == 'block':
            return path.endswith(LOADED)
        if kind == 'plcTags':
            return path.endswith('.xml') and (not path.startswith(HMI_ROOTS) or path in self.tables)
        return path.startswith(HMI_ROOTS)

    def drawn_with_hashes(self, kind):
        """[before, after]: the drawn_with_hash of kind of each side."""
        if kind not in self._hashes:
            self._hashes[kind] = [drawn_with_hash(ids, lambda p: self.drawn_with(kind, p))
                                  for ids in (self.ids_b, self.ids_a)]
        return self._hashes[kind]

    def blocks_named(self, paths):
        """The manifest's pairs of blocks with a path of a name of paths, or of a name of such a pair (a renamed block
        has two)."""
        names = {_name(p) for p in paths if p}
        while True:
            pairs = [pair for pair in self.blocks if any(p and _name(p) in names for p in pair)]
            more = {_name(p) for pair in pairs for p in pair if p}
            if more <= names:
                return pairs
            names |= more

    def drawn_together(self, kind, source):
        """What an object of kind is drawn with that the changed files choose (a file of any kind, a block's notes
        beside it too, puts its block or table among them): of a block (source: its paths) the manifest's pairs of the
        blocks of its name (blocks_named), of a table the tables compared; of an HMI object nothing."""
        if kind == 'block':
            return sorted([p or '' for p in pair] for pair in self.blocks_named(source))
        if kind == 'plcTags':
            return sorted(self.tables)
        return []


class Changes:
    """The manifests made, the newest KEPT, and the fragments drawn of their objects, through the cache."""

    def __init__(self, cache):
        self.cache = cache
        self._manifests = collections.OrderedDict()
        self._rev_ids = collections.OrderedDict()   # (state, top, commit) -> rev_ids, of the newest 2 * KEPT used
        self._staged_commits = collections.OrderedDict()   # (index, its bytes' hash, HEAD) -> commit (_staged)

    def _ids(self, state, top, commit):
        k = (state, top, commit)
        if k not in self._rev_ids:
            self._rev_ids[k] = rev_ids(top, commit, state)  # a commit never changes in a repo of that state
            while len(self._rev_ids) > 2 * KEPT:
                self._rev_ids.popitem(last=False)
        self._rev_ids.move_to_end(k)
        return self._rev_ids[k]

    def manifest(self, repo: str, rev1: str, rev2: str = WORKTREE, lang: str = 'en-US'):
        if rev1 == WORKTREE:
            raise ValueError('rev1 is a commit or STAGED: the working tree is only ever the after side (rev2)')
        top, state, c1, c2, labels = self._revisions(repo, rev1, rev2)
        ids_b, work, untracked = self._ids(state, top, c1), None, None  # before reading: a write after it is STALE_MANIFEST
        if c2 is None:
            ids_a, _, files, untracked = worktree(top)
            work = (files, ids_a)
        else:
            ids_a = self._ids(state, top, c2)
        s7dcl.LANG = lang
        reading = (top, state, c1, c2, lang, tuple(labels))
        if c2 is not None:                               # two commits read before: that answer, as a manifest of its own
            kept = next((k for k in reversed(self._manifests.values()) if k.reading == reading), None)
            if kept is not None:
                m = copy.copy(kept)
                m.id = uuid.uuid4().hex
                self._keep(m)
                return {'manifest': m.id, **m.answer}
        with batch(top) as blobs, hmi.sides.through(top, blobs.output):   # one git cat-file for all it reads
            m = self._read(top, rev2, lang, (c1, c2), labels, state, (ids_b, ids_a), work, untracked)
        m.reading = reading
        self._keep(m)
        return {'manifest': m.id, **m.answer}

    def _revisions(self, repo, rev1, rev2):
        """(top, state, c1, c2, labels) of a manifest: the repo's top and state, the commit of each revision (c2 None:
        the working tree) and what the page calls each (None: the working tree, which keeps its own). One git rev-parse
        (resolve) where it tells them, STAGED's commit by _staged; else the calls it stands for."""
        named = [r for r in (rev1, rev2) if r not in (STAGED, WORKTREE)]
        asked = named + (['HEAD'] if STAGED in (rev1, rev2) else [])    # STAGED's parent
        short = next((r for r in named if not _FULL_ID.fullmatch(r)), None)   # a commit's own id needs none
        got = resolve(repo, asked, short)
        if got is None:
            top, state = top_and_state(repo)
            commits = [commit_of(top, rev1), None if rev2 == WORKTREE else commit_of(top, rev2)]
            name = None
        else:
            top, git_dir, common, state, ids, name = got
            of = dict(zip(asked, ids))
            commits = [None if rev == WORKTREE else self._staged(top, git_dir, common, of['HEAD']) if rev == STAGED
                       else of[rev] for rev in (rev1, rev2)]
        labels = [None if c is None else '%s (staged)' % os.path.basename(top) if rev == STAGED
                  else label(top, rev, c, name if rev == short else None) for rev, c in zip((rev1, rev2), commits)]
        return top, state, commits[0], commits[1], labels

    def _staged(self, top, git_dir, common, head):
        """The index as a commit on head (staged_commit), with no git while the index holds the bytes it held when that
        commit was made of it, on the same head, and the commit is a file of the repo (_freshened): the same index is
        the same tree.
        Kept only when the index read after git write-tree holds the bytes it held before: no other wrote it between,
        and write-tree wrote nothing of its own in it (it adds the index's tree the first time)."""
        index, objects = os.path.join(git_dir, 'index'), os.path.join(common, 'objects')
        before = _file_bytes(index)
        k = None if before is None else (index, hashlib.sha256(before).digest(), head)
        c = self._staged_commits.get(k)
        if c is not None and _freshened(objects, c):
            self._staged_commits.move_to_end(k)
            return c
        c = staged_commit(top, head, objects)
        if k is not None and _file_bytes(index) == before:
            self._staged_commits[k] = c
            while len(self._staged_commits) > KEPT:
                self._staged_commits.popitem(last=False)
        return c

    def _read(self, top, rev2, lang, commits, labels, state, ids, work, untracked):
        """The Manifest of the two commits (c2 None: the working tree) as the report reads them, by commit: a name
        may name another one when a block is drawn."""
        (c1, c2), (ids_b, ids_a) = commits, ids
        before, after = git_snapshots(top, c1, c2, work, labels, state=state, untracked=untracked)
        pair = None
        if hmi.has_files(before.found(), after.found()):
            for c in (c1, c2):                           # the HMI part's listing is in the report's
                if c is not None:
                    hmi.sides.listed(top, c, state, commit_tree(top, c, state))
            pair = hmi.sides_of(top, c1, c2, work=work, labels=labels, state=state)
        blocks = pair_blocks(before, after)
        tables = plctags.compare(before, after)
        hmi_changes = hmi.compare([pair])[0] if pair else None
        hmi_skipped = hmi_changes.skipped if hmi_changes else []
        m = Manifest(top, rev2, lang, before, after, [c1, c2], ids_b, ids_a, blocks,
                     set(before.tag_tables()) | set(after.tag_tables()), hmi_changes,
                     not_compared(before, after) + hmi_skipped)
        named = {path for path, _ in m.not_compared}
        others = other_files(before, after, hmi.read_paths([pair], 'tia', 'tia') if pair else set(),
                             {path for path, _ in skipped((before, after)) + hmi_skipped},
                             lambda p: not hmi.beside_exports(p), [(pb, pa) for pb, pa in blocks if pb and pa and pb != pa])
        for pb, pa in blocks:
            self._add(m, 'block', stem(pa or pb).rsplit('/', 1)[-1],
                      'new' if pb is None else 'deleted' if pa is None else 'changed', _folders(pa or pb)[0],
                      _block_files(pb, m.ids_b), _block_files(pa, m.ids_a), (pb, pa))
        for d in tables:
            self._add(m, 'plcTags', d.name, d.state, _folders(d.path_a or d.path_b)[0],
                      [d.path_b] if d.path_b else None, [d.path_a] if d.path_a else None, d)
        for o in (hmi_changes.objects if hmi_changes else ()):
            pb, pa = o['path']['before'], o['path']['after']
            if o['state'] == 'same' and pb == pa and m.ids_b.get(pb) == m.ids_a.get(pa):
                continue
            self._add(m, 'hmi', o['name'], o['state'], hmi.Item(o, '', False).folders,
                      [pb] if pb else None, [pa] if pa else None, o, hmiKind=o['kind'])
        m.answer = {
            'before': before.label, 'after': after.label, 'objects': [shown for shown, _ in m.objects.values()],
            'otherFiles': [p for p in others if p not in named],
            'notCompared': [{'path': path, 'reason': why} for path, why in m.not_compared]}
        return m

    def _keep(self, m):
        self._manifests[m.id] = m
        while len(self._manifests) > KEPT:
            self._manifests.popitem(last=False)

    def _add(self, m, kind, name, state, folder, files_b, files_a, source, **more):
        oid = '%s:%s>%s' % (kind, files_b[0] if files_b else '', files_a[0] if files_a else '')
        shown = {'id': oid, 'kind': kind, 'name': name, 'state': state, 'folder': folder,
                 'before': {'path': files_b[0], 'files': files_b} if files_b else None,
                 'after': {'path': files_a[0], 'files': files_a} if files_a else None, **more}
        m.objects[oid] = (shown, source)

    def diff_object(self, manifest: str, object: str):
        m = self._manifests.get(manifest)
        if m is None:
            raise RequestError(UNKNOWN_MANIFEST, 'no manifest %s: ask diff_manifest again' % manifest)
        if object not in m.objects:
            raise ValueError('no object %s in manifest %s' % (object, manifest))
        shown, source = m.objects[object]
        kind = shown['kind']
        own_files = [[(p, ids.get(p)) for p in (side or {}).get('files', ())]
                     for side, ids in ((shown['before'], m.ids_b), (shown['after'], m.ids_a))]
        k = cache_code.key([m.lang, m.before.label, m.after.label, m.commits, m.laid_out, kind, own_files,
                            m.drawn_with_hashes(kind), m.drawn_together(kind, source)])
        html = self.cache.get(k)
        if html is not None:
            return {'html': html, 'cached': True}
        _same_working_tree(m, kind)                      # a write since the manifest, written back while it draws
        s7dcl.LANG = m.lang
        try:
            with batch(m.top) as blobs, hmi.sides.through(m.top, blobs.output):   # one git cat-file for all it reads
                html = getattr(self, '_draw_' + kind)(m, source)
            _same_working_tree(m, kind)                  # a write since the manifest, while it was drawn too
        except Exception as ex:
            m.forget()                                   # what was written meanwhile may be in the lookups
            if not isinstance(ex, RequestError):
                _same_working_tree(m, kind)              # a draw that failed on a file written since: STALE_MANIFEST
            raise
        self.cache.put_drawn(k, html)                    # the HMI part reads its scripts as it draws
        return {'html': html, 'cached': False}

    def _render(self, m, diffs=(), **parts):
        return render(list(diffs), m.before.label, m.after.label, fragment=True, lang=m.lang,
                      plc_tags=parts.pop('plc_tags', plctags.PlcTagPart([])), theme=TIA, host_xref=True, **parts)

    def _draw_block(self, m, paths):
        """The block with the blocks of its name in the manifest, paired as there: a program block and its library
        type, which the report links (compare.link_library_types), showing one change once. Paired again on the
        restricted sides, a block deleted and one of its name new would be one (source.pair_blocks pairs one with
        one). Each restricted side has a skipped of its own, of their files only, as its paths() would make it: the
        manifest's names every file the sides skipped, and a draw adds a file that does not parse to the side's."""
        pairs = m.blocks_named(paths)
        before, after = copy.copy(m.before), copy.copy(m.after)
        before.only = after.only = only = {stem(p) for pair in pairs for p in pair if p}
        for side in (before, after):
            side.skipped = [x for x in side.skipped if stem(x[0]) in only]
        across = []
        diffs = compare_snapshots(before, after, across=across, pairs=pairs, callees=m.lookups())
        return self._render(m, diffs, not_compared=not_compared(before, after), across=across_names(across))

    def _draw_plcTags(self, m, d):
        """The table among every table of the manifest, as the page makes them, which decides from all of them its key
        (its PLC's name in it with several PLCs, '~2' after another of that key) and the PLC in its header; then the
        table alone."""
        part = plctags.PlcTagPart([source for shown, source in m.objects.values() if shown['kind'] == 'plcTags'])
        part.items = [it for it in part.items if it.d is d]
        return self._render(m, plc_tags=part, not_compared=[x for x in m.not_compared if x[0] in (d.path_b, d.path_a)])

    def _draw_hmi(self, m, o):
        """The object among every object of the manifest's comparison, as the page makes them, which decides from all of
        them the keys (the device's name in them with several devices, '~2' after another of that key) and the device in
        the header; then its section alone, and in the page's data the object and those it is drawn with (DRAWN_WITH,
        the graphics), with their documents."""
        every = m.hmi_changes
        part = hmi.HmiPart([every])                      # one part: its documents are 'p0' + their id (HmiPart)
        at = next(i for i, x in enumerate(every.objects) if x is o)
        kept = [i for i, x in enumerate(every.objects) if i == at or x['kind'] in DRAWN_WITH + ('graphic',)]
        part.objects = [part.objects[i] for i in kept]
        used = {x.get(side) for x in part.objects for side in ('bdoc', 'adoc')}
        part.docs = {k: v for k, v in part.docs.items() if k in used or k[2:] not in every.docs}
        shown = [(it, kept.index(i)) for it, i in zip(part.items, part.index) if i == at]
        part.items, part.index = [it for it, _ in shown], [i for _, i in shown]
        return self._render(m, hmi=part if part.items else None,
                            not_compared=[x for x in m.not_compared if x[0] in set(o['path'].values())])


def label(top, rev, commit, short=None):
    """What the page calls a commit named rev, as source.GitSnapshot and the HMI part's GitSide do: rev, and the
    commit's short name after it unless rev starts with it. short: that name, of a caller that read it. git is asked
    it when neither gives it, as a rev that is its commit's own id starts with it."""
    if short is None:
        if rev == commit:
            return '%s @ %s' % (os.path.basename(top), rev)
        short = git(top, 'rev-parse', '--short', commit).decode().strip()
    return '%s @ %s' % (os.path.basename(top), rev if rev.startswith(short) else '%s (%s)' % (rev, short))


def _same_working_tree(m, kind):
    """STALE_MANIFEST when a manifest of WORKTREE has a file an object of kind is drawn with changed since, or the pair
    is no longer read as it was (a project repo or a folder of exports)."""
    if m.rev2 != WORKTREE:
        return
    ids, laid_out, _, _ = worktree(m.top)
    if (drawn_with_hash(ids, lambda p: m.drawn_with(kind, p)) != m.drawn_with_hashes(kind)[1]
            or (m.before_laid_out and laid_out) != m.laid_out):
        raise RequestError(STALE_MANIFEST, 'the working tree changed since manifest %s: ask diff_manifest again' % m.id)


def _name(path):
    """A block's name as the report pairs it, from its path."""
    return stem(path).rsplit('/', 1)[-1].lower()


def _block_files(path, ids):
    """The files of a block on a side: its export first, then the .s7res and .libinfo beside it."""
    if path is None:
        return None
    return [path] + [stem(path) + ext for ext in ('.s7res', '.libinfo') if stem(path) + ext in ids]
