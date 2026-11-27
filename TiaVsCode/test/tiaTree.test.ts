// What TIA Changes and TIA History show of a manifest: its objects in their TIA folder, each with its badge and its
// files, and the files the report does not read or compare under Other.
import * as assert from 'node:assert/strict';
import { test } from 'node:test';
import { badge, groups, objectPaths } from '../src/tiaTree';
import type { Manifest, ManifestObject } from '../src/workerClient';

function obj(name: string, folder: string[], before: string[] | null, after: string[] | null,
    more: Partial<ManifestObject> = {}): ManifestObject {
    return {
        id: `block:${before?.[0] ?? ''}>${after?.[0] ?? ''}`, kind: 'block', name, folder,
        state: before && after ? 'changed' : before ? 'deleted' : 'new',
        before: before && { path: before[0], files: before }, after: after && { path: after[0], files: after },
        ...more,
    };
}

function manifest(objects: ManifestObject[], otherFiles: string[] = [],
    notCompared: { path: string; reason: string }[] = []): Manifest {
    return { manifest: 'm1', before: 'Plant @ HEAD', after: 'Plant (working tree)', objects, otherFiles, notCompared };
}

const A = ['plc/blocks/Units/A.s7dcl', 'plc/blocks/Units/A.s7res'];

test('badge: A for an object new, D for one removed, R for one at another path, M otherwise', () => {
    assert.equal(badge(obj('A', ['Program blocks'], null, A)), 'A');
    assert.equal(badge(obj('A', ['Program blocks'], A, null)), 'D');
    assert.equal(badge(obj('A2', ['Program blocks'], A, ['plc/blocks/Units/A2.s7dcl'])), 'R');
    assert.equal(badge(obj('A', ['Program blocks'], A, A)), 'M');
    // a table or an HMI object the report finds the same, whose file differs: its file changed
    assert.equal(badge(obj('Plant', ['PLC tags'], ['plc/tags/Plant.xml'], ['plc/tags/Plant.xml'],
        { kind: 'plcTags', state: 'same' })), 'M');
});

test('objectPaths: the files of both sides, each once, the before side first', () => {
    assert.deepEqual(objectPaths(obj('A', [], A, A)), A);
    assert.deepEqual(objectPaths(obj('A2', [], A, ['plc/blocks/Units/A2.s7dcl', 'plc/blocks/Units/A2.s7res'])),
        [...A, 'plc/blocks/Units/A2.s7dcl', 'plc/blocks/Units/A2.s7res']);
    assert.deepEqual(objectPaths(obj('N', [], null, ['plc/blocks/N.s7dcl'])), ['plc/blocks/N.s7dcl']);
});

test('groups: one TIA folder each, in TIA order, the objects by name with the folders below as their place', () => {
    const g = groups(manifest([
        obj('Zeta', ['Types', 'Bottling'], null, ['library/types/Bottling/Zeta/Zeta.s7dcl']),
        obj('b', ['Program blocks'], ['plc/blocks/b.s7dcl'], ['plc/blocks/b.s7dcl']),
        obj('Filler', ['HMI', 'Screens'], ['hmi/screens/Filler.xml'], ['hmi/screens/Filler.xml'],
            { kind: 'hmi', hmiKind: 'screen' }),
        obj('A', ['Program blocks', 'Units'], A, A),
        obj('typeHatch', ['PLC data types'], ['plc/types/typeHatch.s7dcl'], null),
        obj('Plant', ['PLC tags'], ['plc/tags/Plant.xml'], ['plc/tags/Plant.xml'], { kind: 'plcTags' }),
    ]));
    assert.deepEqual(g.map((x) => x.folder), ['Program blocks', 'PLC tags', 'PLC data types', 'HMI', 'Types']);
    assert.deepEqual(g[0].entries.map((e) => e.type === 'object' && [e.object.name, e.place]),
        [['A', 'Units'], ['b', '']]);
    assert.deepEqual(g[3].entries.map((e) => e.type === 'object' && e.place), ['Screens']);
});

test('groups: with several devices, a folder per device, its TIA folders as the place', () => {
    const g = groups(manifest([
        obj('Main', ['PLC_2', 'Program blocks'], ['plc/PLC_2/blocks/Main.xml'], ['plc/PLC_2/blocks/Main.xml']),
        obj('Main', ['PLC_1', 'Program blocks', 'Units'], ['plc/PLC_1/blocks/Units/Main.xml'],
            ['plc/PLC_1/blocks/Units/Main.xml']),
        obj('Door', ['HMI_1', 'Screens'], ['hmi/HMI_1/screens/Door.xml'], null, { kind: 'hmi' }),
        obj('T', ['Types'], null, ['library/types/T/T.s7dcl']),
    ]));
    assert.deepEqual(g.map((x) => x.folder), ['HMI_1', 'PLC_1', 'PLC_2', 'Types']);
    assert.deepEqual(g[1].entries.map((e) => e.type === 'object' && e.place), ['Program blocks / Units']);
});

test('groups: the files not read and not compared under Other, last, by path, each with its note', () => {
    const g = groups(manifest([obj('A', ['Program blocks'], A, A)], ['plc/notes.txt', 'hmi/a.bin'],
        [{ path: 'plc/blocks/Broken.s7dcl', reason: 'unreadable: no SD' },
            { path: 'misc/Stray.s7dcl',
                reason: 'not compared: outside the folders a project repo holds exports in' }]));
    assert.deepEqual(g.map((x) => x.folder), ['Program blocks', 'Other']);
    assert.deepEqual(g[1].entries, [
        { type: 'file', path: 'hmi/a.bin', note: 'not read' },
        { type: 'file', path: 'misc/Stray.s7dcl',
            note: 'not compared: outside the folders a project repo holds exports in' },
        { type: 'file', path: 'plc/blocks/Broken.s7dcl', note: 'not compared: unreadable: no SD' },
        { type: 'file', path: 'plc/notes.txt', note: 'not read' },
    ]);
});

test('groups: an object with no folder is under Other, and an empty manifest has no group', () => {
    const g = groups(manifest([obj('X', [], ['x.s7dcl'], ['x.s7dcl'])]));
    assert.deepEqual(g.map((x) => [x.folder, x.entries.length]), [['Other', 1]]);
    assert.deepEqual(groups(manifest([])), []);
});
