"""Live cross-reference queries for the VS Code extension worker (TiaVsCode\\worker).

  xref_tag(path, key, blk=None, dev=None)
      Resolve PLC tag cross-references across the project folder containing `path` (view.project_root(path)),
      caching the ProjectIndex per root by a fast (rel_path, mtime_ns, size) fingerprint of PLC exports.

  xref_manifest_tag(manifest, key, side='a', blk=None, dev=None)
      Resolve diff-aware PLC tag cross-references across the before and after snapshots of a live diff_manifest,
      caching (before_idx, after_idx) on the manifest so subsequent tag clicks answer in milliseconds."""
import collections
import os

from TiaChangeReports import s7dcl, xref
from TiaChangeReports.source import FolderSnapshot, plc_device
from TiaChangeReports.viewer import view

from .changes import _same_working_tree
from .server import UNKNOWN_MANIFEST, RequestError

KEPT_ROOTS = 8


def _plc_fingerprint(root):
    """Fast directory fingerprint of every PLC .s7dcl/.xml file under root: tuple of (rel, mtime_ns, size)."""
    snap = FolderSnapshot(root)
    files = list(snap.paths()) + list(snap.tag_tables())
    out = []
    for rel in sorted(set(files)):
        full = os.path.join(root, *rel.split('/'))
        try:
            st = os.stat(full)
            out.append((rel, st.st_mtime_ns, st.st_size))
        except OSError:
            continue
    return tuple(out)


class XrefService:
    """Cached offline cross-reference queries for TIA Viewer and TIA Diff tabs."""

    def __init__(self, changes):
        self._changes = changes
        self._roots = collections.OrderedDict()  # root -> (fingerprint, ProjectIndex)

    def _index_for_root(self, root):
        root = os.path.abspath(root)
        fp = _plc_fingerprint(root)
        hit = self._roots.get(root)
        if hit is not None and hit[0] == fp:
            self._roots.move_to_end(root)
            return hit[1]
        idx = xref.ProjectIndex.from_snapshot(FolderSnapshot(root))
        self._roots[root] = (fp, idx)
        self._roots.move_to_end(root)
        while len(self._roots) > KEPT_ROOTS:
            self._roots.popitem(last=False)
        return idx

    def xref_tag(self, path: str, key: str, blk: str | None = None, dev: str | None = None, lang: str = 'en-US'):
        path = os.path.abspath(path)
        s7dcl.LANG = lang
        root = view.project_root(path) if os.path.isfile(path) else path
        if not os.path.isdir(root):
            raise ValueError('not a project folder: %s' % root)
        idx = self._index_for_root(root)
        rel_blk = blk or (os.path.relpath(path, root).replace(os.sep, '/') if os.path.isfile(path) else None)
        device = dev if dev else (plc_device(rel_blk) if rel_blk else None)
        res = idx.query(key, block_path=rel_blk if key.startswith('#') else None, device=device)
        data = xref.serialize_result(res)
        data['root'] = root
        return data

    def xref_manifest_tag(self, manifest: str, key: str, side: str = 'a', blk: str | None = None,
                          dev: str | None = None):
        m = self._changes._manifests.get(manifest)
        if m is None:
            raise RequestError(UNKNOWN_MANIFEST, 'no manifest %s: ask diff_manifest again' % manifest)
        _same_working_tree(m, 'block')
        s7dcl.LANG = m.lang
        pair = getattr(m, '_xref_indices', None)
        if pair is None:
            pair = (xref.ProjectIndex.from_snapshot(m.before), xref.ProjectIndex.from_snapshot(m.after))
            m._xref_indices = pair
        b_idx, a_idx = pair

        pk_b, pk_a = {}, {}
        for oid, (shown, _) in m.objects.items():
            if shown.get('before'):
                pk_b[shown['before']['path']] = oid
            if shown.get('after'):
                pk_a[shown['after']['path']] = oid

        device = dev if dev else (plc_device(blk) if blk else None)
        if key.startswith('#'):
            # Resolve before/after block paths for this object if renamed/moved
            bp_b, bp_a = blk, blk
            for _, (shown, _) in m.objects.items():
                pb = shown.get('before') and shown['before']['path']
                pa = shown.get('after') and shown['after']['path']
                if blk and blk in (pb, pa):
                    bp_b, bp_a = pb, pa
                    break
            bres = b_idx.query(key, block_path=bp_b, device=device) if bp_b else None
            ares = a_idx.query(key, block_path=bp_a, device=device) if bp_a else None
        else:
            bres = b_idx.query(key, device=device)
            ares = a_idx.query(key, device=device)
        data = xref.diff_results(bres, ares, pk_b, pk_a)
        data['root'] = m.top
        return data
