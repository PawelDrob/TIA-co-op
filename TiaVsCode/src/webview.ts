// The page every webview of the extension shows a fragment of the worker in: its Content Security Policy, the theme's
// block and a script that keeps up with the theme.
//
//   shellHtml({cspSource, nonce, title, themeCss, body}) -> the page. body is a fragment of the worker or a notice
//   withNonce(html, nonce)  -> html with the nonce on every <script> tag, so that the fragment's scripts run under
//                              the CSP
//   csp(cspSource, nonce)   -> the policy: nothing is fetched but the webview's own resources (none, by
//                              Shells.options); scripts run only with the nonce; styles are the page's own (a
//                              fragment's <style> and style attributes) or the webview's; fonts are the webview's,
//                              pictures the webview's or data:/blob:
//   newNonce()              -> a nonce, new for each page
//   themeMessage(css)       -> the message that lays another theme's block over the page, keeping where it stands:
//                              what is open, scrolled or zoomed
//   THEME_LOADED            the type of the message the page's script sends when the page is made, from its html:
//                              its block may be older than the theme's (shells.ts)
//
// The theme's block (theme.ts) stands in <style id="tia-theme"> in the head, before the fragment's own styles in TIA's
// colours. It wins over them by its selector, not by where it stands: its .ldiff weighs more than their :where(.ldiff)
// (TiaChangeReports\theme.py, block and css). The page around the fragment takes the fragment's page colour (--page),
// so that TIA's white, or a theme of the user's own, is not framed by VS Code's background. The webview's API is
// window.tiaVsCode, as acquireVsCodeApi may be called once only, given in the head: a fragment's script looks for it
// when it is loaded (the cross-references of TiaChangeReports\xref_ui.py do, and do nothing in a page without it).
import { randomBytes } from 'node:crypto';

export const THEME_MESSAGE = 'tia-theme';
export const THEME_STYLE_ID = 'tia-theme';
export const THEME_LOADED = 'tia-theme-loaded';

export interface ShellParts {
    cspSource: string;        // webview.cspSource
    nonce: string;
    title: string;
    themeCss: string;         // the theme's block, '' for TIA's
    body: string;             // the fragment, or a notice
}

export function newNonce(): string {
    return randomBytes(16).toString('hex');
}

export function csp(cspSource: string, nonce: string): string {
    return [
        "default-src 'none'",
        `img-src ${cspSource} data: blob:`,
        `style-src ${cspSource} 'unsafe-inline'`,
        `font-src ${cspSource}`,
        `script-src 'nonce-${nonce}'`,
    ].join('; ');
}

// The nonce goes on each <script ...> tag: the text inside a script, up to its </script>, is passed over, so that a
// script's own '<script' in a string stays as written
export function withNonce(html: string, nonce: string): string {
    const open = /<script(?=[\s>])/gi;
    const close = /<\/script\s*>/gi;
    let out = '';
    let at = 0;
    for (;;) {
        open.lastIndex = at;
        const m = open.exec(html);
        if (!m) {
            return out + html.slice(at);
        }
        const tagEnd = html.indexOf('>', m.index);
        if (tagEnd < 0) {
            return out + html.slice(at);
        }
        out += html.slice(at, m.index) + `<script nonce="${nonce}"` + html.slice(m.index + m[0].length, tagEnd + 1);
        close.lastIndex = tagEnd + 1;
        const c = close.exec(html);
        const end = c ? c.index + c[0].length : html.length;
        out += html.slice(tagEnd + 1, end);
        at = end;
    }
}

export function themeMessage(css: string): { type: string; css: string } {
    return { type: THEME_MESSAGE, css };
}

// Before the fragment, whose scripts run where they stand
const API_JS = 'window.tiaVsCode = acquireVsCodeApi();';

// Lays a theme's block over the page and gives the page around the fragment the fragment's --page; says the page is
// made
const SHELL_JS = `(function () {
  var style = document.getElementById(${JSON.stringify(THEME_STYLE_ID)});
  function takePageColour() {
    var l = document.querySelector('.ldiff');
    var page = l ? getComputedStyle(l).getPropertyValue('--page').trim() : '';
    document.documentElement.style.background = page;
    document.body.style.background = page;
  }
  window.addEventListener('message', function (e) {
    var m = e.data;
    if (m && m.type === ${JSON.stringify(THEME_MESSAGE)} && typeof m.css === 'string') {
      style.textContent = m.css;
      takePageColour();
    }
  });
  takePageColour();
  window.tiaVsCode.postMessage({ type: ${JSON.stringify(THEME_LOADED)} });
})();`;

export function shellHtml(p: ShellParts): string {
    return '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
        + `<meta http-equiv="Content-Security-Policy" content="${escapeHtml(csp(p.cspSource, p.nonce))}">`
        + '<meta name="viewport" content="width=device-width, initial-scale=1">'
        + `<title>${escapeHtml(p.title)}</title>`
        + `<style id="${THEME_STYLE_ID}">${cssText(p.themeCss)}</style>`
        + `<script nonce="${p.nonce}">${API_JS}</script>`
        + '</head><body>'
        + withNonce(p.body, p.nonce)
        + `<script nonce="${p.nonce}">${SHELL_JS}</script>`
        + '</body></html>\n';
}

// CSS inside a <style>: a '</' would end the element
function cssText(css: string): string {
    return css.replace(/<\//g, '<\\/');
}

export function escapeHtml(s: string): string {
    return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}
