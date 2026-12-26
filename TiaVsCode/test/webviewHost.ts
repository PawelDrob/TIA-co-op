// A webview host as VS Code's extension host makes one, a WebviewPanel or a WebviewView, as read from its bundle
// (extensionHostProcess.js: the classes of the panel, of the view and of their webview; workbench.desktop.main.js:
// the page's overlay), before and after dispose:
//
//   member                       panel                            view
//   webview                      the webview; then throws         the webview, after dispose too
//   visible                      whether shown; then throws       whether shown; then as it was
//   webview.html, get and set    the html; then throws ("Webview is disposed"), of both
//   webview.options, get and set the options; then throws, of both
//   webview.postMessage          true, or false while hidden and not kept; then false, of both. A page not yet
//                                shown (a panel restored in a tab not in front) holds the message, and gives
//                                the page's answer when first shown, or false if disposed before
//   webview.cspSource            the source, after dispose too, of both
//   onDidDispose and             take a listener; then none, as their emitters are disposed, of both
//   webview.onDidReceiveMessage
//
// dispose() fires onDidDispose while the webview still takes its html, then disposes the webview and the emitters; a
// second dispose does nothing. hide() and reveal() are the user hiding the host and showing it again: a page not kept
// (no retainContextWhenHidden) drops messages while hidden, and VS Code makes it again from its html when it is shown.
// The stand-in's page is shown from the start and holds no message: Shells waits for the answer however late it
// comes, and takes a late one as an early one. hold() makes the answers late, as VS Code's come from another process:
// those of the messages posted after it come when the function it gives back is called. load() is VS Code making the
// page from its html, whose script then says so; send(m) is the page's script posting m. page, options and posted
// read the html and options set and every message posted, delivered or not, after dispose too.
//
// panel(viewType, title, options) is a panel as window.createWebviewPanel makes one, its webview's options those
// given; it adds, as VS Code's panel has them (1.148): viewType, title (get and set) and reveal(), each throwing once
// disposed ("Webview is disposed"), and onDidChangeViewState, fired when the panel is hidden or shown again. reveals counts
// the reveals, a reveal also shows a hidden panel.
import type { WebviewOptions } from 'vscode';
import type { ShellHost } from '../src/shells';
import { THEME_LOADED } from '../src/webview';
import { EventEmitter } from './vscodeStub';

export type Kind = 'panel' | 'view';
export const KINDS: Kind[] = ['panel', 'view'];

export function host(kind: Kind) {
    const disposed = new EventEmitter<void>();
    const received = new EventEmitter<unknown>();
    const posted: unknown[] = [];
    let page = '', visible = true, hostGone = false, webviewGone = false;
    let options: WebviewOptions = {};
    let held: (() => void)[] | undefined;
    const notGone = (gone: boolean) => {
        if (gone) {
            throw new Error('Webview is disposed');
        }
    };
    const webview = {
        get html() {
            notGone(webviewGone);
            return page;
        },
        set html(v: string) {
            notGone(webviewGone);
            page = v;
        },
        get options() {
            notGone(webviewGone);
            return options;
        },
        set options(v: WebviewOptions) {
            notGone(webviewGone);
            options = v;
        },
        cspSource: 'vscode-resource:', onDidReceiveMessage: received.event,
        postMessage: async (m: unknown) => {
            posted.push(m);
            const delivered = !webviewGone && visible;
            if (held) {
                await new Promise<void>((resolve) => held!.push(resolve));
            }
            return delivered;
        },
    };
    // The answers of the messages posted from now on come when the function given back is called
    const hold = () => {
        held = [];
        return () => {
            const answers = held ?? [];
            held = undefined;
            answers.forEach((answer) => answer());
        };
    };
    const load = () => received.fire({ type: THEME_LOADED });
    const send = (m: unknown) => received.fire(m);
    const h = {
        get webview() {
            notGone(kind === 'panel' && hostGone);
            return webview;
        },
        get visible() {
            notGone(kind === 'panel' && hostGone);
            return visible;
        },
        onDidDispose: disposed.event, posted, load, send, hold,
        get page() {
            return page;
        },
        get options() {
            return options;
        },
        hide: () => {
            visible = hostGone ? visible : false;
        },
        reveal: () => {
            if (!hostGone) {
                visible = true;
                if (page) {
                    load();
                }
            }
        },
        dispose: () => {
            if (hostGone) {
                return;
            }
            hostGone = true;
            disposed.fire();
            webviewGone = true;
            received.dispose();
            disposed.dispose();
        },
    };
    return h as typeof h & ShellHost;
}

export function panel(viewType: string, title: string, options: WebviewOptions) {
    const h = host('panel');
    const { hide, reveal: show } = h;
    const viewState = new EventEmitter<void>();
    let gone = false, name = title, reveals = 0;
    h.onDidDispose(() => {
        gone = true;
        viewState.dispose();
    });
    h.webview.options = options;
    const live = () => {
        if (gone) {
            throw new Error('Webview is disposed');
        }
    };
    const more = {
        get viewType() {
            live();
            return viewType;
        },
        get title() {
            live();
            return name;
        },
        set title(v: string) {
            live();
            name = v;
        },
        onDidChangeViewState: viewState.event,
        hide: () => {
            hide();
            viewState.fire();
        },
        reveal: () => {
            live();
            reveals++;
            const was = h.visible;
            show();
            if (!was) {
                viewState.fire();
            }
        },
        get reveals() {
            return reveals;
        },
    };
    // the accessors themselves, not their values, as Object.assign would copy
    return Object.defineProperties(h, Object.getOwnPropertyDescriptors(more)) as typeof h & typeof more;
}
