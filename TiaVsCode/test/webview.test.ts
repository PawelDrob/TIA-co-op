// The page of a webview: its policy, the nonce on the fragment's scripts, and its script keeping up with the theme
// (run here on a stand-in of the page's document, as no test opens VS Code).
import * as assert from 'node:assert/strict';
import { test } from 'node:test';
import * as vm from 'node:vm';
import { csp, shellHtml, THEME_LOADED, THEME_MESSAGE, themeMessage, withNonce } from '../src/webview';

const SOURCE = 'https://file+.vscode-resource.vscode-cdn.net';

test("the policy fetches only the webview's own resources, and runs only scripts with the nonce", () => {
    const p = csp(SOURCE, 'N1');
    assert.ok(p.startsWith("default-src 'none'; "));
    assert.match(p, /script-src 'nonce-N1'$/);
    assert.ok(!/script-src[^;]*unsafe/.test(p), 'no inline script without the nonce, no eval');
    assert.match(p, /style-src https:\/\/file\+\S+ 'unsafe-inline'/, "a fragment's <style> and style attributes");
    assert.match(p, /img-src \S+ data: blob:/);
    assert.ok(!/connect-src|frame-src/.test(p));
});

test("the nonce goes on every <script> tag and nothing inside a script's text", () => {
    const html = '<div class="ldiff"><style>.ldiff{}</style><SCRIPT>var s = "<script>x<\\/script>";</SCRIPT>'
        + '<script type="application/octet-stream" class="hmidata">H4sI</script><scripts></scripts>'
        + '<p>&lt;script&gt;</p><script>\nf()</script ></div>';
    assert.equal(withNonce(html, 'N'),
        '<div class="ldiff"><style>.ldiff{}</style><script nonce="N">var s = "<script>x<\\/script>";</SCRIPT>'
        + '<script nonce="N" type="application/octet-stream" class="hmidata">H4sI</script><scripts></scripts>'
        + '<p>&lt;script&gt;</p><script nonce="N">\nf()</script ></div>');
});

test('the page: the policy, the title, the theme block in the head, the fragment and the scripts, all with the nonce',
    () => {
        const html = shellHtml({ cspSource: SOURCE, nonce: 'N2', title: 'FB_<Motor> & "Pump"',
            themeCss: '@media screen{.ldiff{--page:rgba(1,2,3,1);}}</style>',
            body: '<div class="ldiff"><script>a()</script></div>' });
        assert.ok(html.includes(`content="${csp(SOURCE, 'N2')}"`));
        assert.ok(html.includes('<title>FB_&lt;Motor&gt; &amp; &quot;Pump&quot;</title>'));
        assert.ok(html.includes('<style id="tia-theme">@media screen{.ldiff{--page:rgba(1,2,3,1);}}<\\/style></style>'),
            'a </ in the block does not end its element');
        assert.ok(html.indexOf('<style id="tia-theme">') < html.indexOf('</head>'));
        const scripts = html.match(/<script[^>]*>/g)!;
        assert.equal(scripts.length, 3);
        assert.ok(scripts.every((s) => s.includes('nonce="N2"')));
    });

// The page's scripts on a stand-in of its document, one after the other as a browser runs them: what they read and
// set. The fragment's --page is page, or the one the theme's block sets once a message laid it
function runShell(page: string, fragment = '') {
    const html = shellHtml({ cspSource: SOURCE, nonce: 'N', title: 't', themeCss: '', body: fragment });
    const scripts = [...html.matchAll(/<script nonce="N">([\s\S]*?)<\/script>/g)].map((m) => m[1]);
    const style = { textContent: '' };
    const root = { style: { background: 'unset' } }, body = { style: { background: 'unset' } };
    let onMessage: (e: { data: unknown }) => void = () => undefined;
    const posted: unknown[] = [];
    const api = { postMessage: (m: unknown) => { posted.push(m); } };
    const window: Record<string, unknown> = {
        addEventListener: (type: string, f: typeof onMessage) => { if (type === 'message') onMessage = f; },
    };
    const sandbox = {
        window, acquireVsCodeApi: () => api,
        document: {
            getElementById: (id: string) => (id === 'tia-theme' ? style : null),
            querySelector: (sel: string) => (sel === '.ldiff' && page ? {} : null),
            documentElement: root, body,
        },
        getComputedStyle: () => ({ getPropertyValue: (name: string) => (name === '--page'
            ? ` ${/--page:([^;}]*)/.exec(style.textContent)?.[1] ?? page} ` : '') }),
    };
    vm.createContext(sandbox);
    scripts.forEach((script) => vm.runInContext(script, sandbox));
    return { style, root, body, window, api, posted, send: (data: unknown) => onMessage({ data }) };
}

test("a theme message lays the new block over the page, and the page around the fragment takes its --page", () => {
    const s = runShell('rgba(30,30,30,1)');
    assert.equal(s.window.tiaVsCode, s.api, "the webview's API for the page's other scripts");
    // as JSON: the message is an object of the page's context
    assert.equal(JSON.stringify(s.posted), JSON.stringify([{ type: THEME_LOADED }]),
        'the page says it is made, so that a theme newer than its html reaches it');
    assert.equal(s.body.style.background, 'rgba(30,30,30,1)');
    assert.equal(s.root.style.background, 'rgba(30,30,30,1)');
    s.send(themeMessage('@media screen{.ldiff{--page:rgba(9,9,9,1);}}'));
    assert.equal(s.style.textContent, '@media screen{.ldiff{--page:rgba(9,9,9,1);}}');
    assert.equal(s.body.style.background, 'rgba(9,9,9,1)');
    assert.equal(s.root.style.background, 'rgba(9,9,9,1)');
    s.send({ type: 'other', css: 'x' });
    s.send({ type: THEME_MESSAGE, css: 7 });
    assert.equal(s.style.textContent, '@media screen{.ldiff{--page:rgba(9,9,9,1);}}', 'other messages change nothing');
});

test("the fragment's script finds the webview's API as it is loaded: the cross-references look for it only then", () => {
    const s = runShell('', '<div class="ldiff"><script>window.atLoad = window.tiaVsCode;</script></div>');
    assert.equal(s.window.atLoad, s.api);
});

test('a page with no fragment keeps the background VS Code gives it', () => {
    const s = runShell('');
    assert.equal(s.body.style.background, '');
});
