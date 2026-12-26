"""Live cross-reference queries for the VS Code extension worker (TiaVsCode\\worker).

  xref_tag(path, key, blk=None, dev=None)
      Resolve PLC tag cross-references across the project folder containing `path` (view.project_root(path)), on the
      index of the project kept (project.py), which reads again only what a change of its files touches.

  xref_manifest_tag(manifest, key, side='a', blk=None, dev=None)
      Resolve diff-aware PLC tag cross-references across the before and after snapshots of a live diff_manifest,
      caching (before_idx, after_idx) on the manifest so subsequent tag clicks answer in milliseconds."""
import os

from TiaChangeReports import s7dcl, xref
from TiaChangeReports.source import plc_device
from TiaChangeReports.viewer import view

from .changes import _same_working_tree
from .server import UNKNOWN_MANIFEST, RequestError


def _plc_of(idx, key):
    """The PLC that the PLC tag of an HMI tag is of: an HMI's files name its connection, not the PLC, so it is the one
    that holds such a tag or DB; with one PLC, None."""
    plcs = idx.devices_of(key)
    if len(plcs) > 1:
        raise ValueError('%s is in %s: click it in the tag table or DB of the one meant' % (key, ' and '.join(plcs)))
    return plcs[0] if plcs else None


class XrefService:
    """Cached offline cross-reference queries for TIA Viewer and TIA Diff tabs."""

    def __init__(self, changes, projects):
        self._changes, self._projects = changes, projects

    def xref_tag(self, path: str, key: str, blk: str | None = None, dev: str | None = None, lang: str = 'en-US'):
        path = os.path.abspath(path)
        root = view.project_root(path) if os.path.isfile(path) else path
        if not os.path.isdir(root):
            raise ValueError('not a project folder: %s' % root)
        idx = self._projects.at(root, lang).index()
        rel_blk = blk or (os.path.relpath(path, root).replace(os.sep, '/') if os.path.isfile(path) else None)
        device = dev if dev else (plc_device(rel_blk) if rel_blk else None)
        if device is None and rel_blk and rel_blk.startswith('hmi/'):
            device = _plc_of(idx, key)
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
