"""Focus-style cross-reference overlay UI (XREF_CSS, XREF_JS) shared across standalone Change Reports,
the standalone Block Viewer, VS Code TIA Viewer, and VS Code TIA Diff tab.

Every colour comes from TiaHmiGenerator/hmipreview/static/tia-theme.css (checked by test_theme.py).
No inline event handlers and no fetch() calls (compatible with VS Code webview CSP)."""
import json

from . import packed
from .xref import encode_payload

# Focus-style full-viewport overlay (z-index 36: stacks cleanly over Network Focus .fcs at 35).
CSS = """
.ldiff .xr{cursor:pointer}
.ldiff table.scl .xr:hover,.ldiff table.itf .xr:hover,.ldiff svg.lad tspan.xr:hover{text-decoration:underline;text-decoration-color:var(--link-underline)}
.ldiff svg.lad .xcall:hover{text-decoration:underline}
.ldiff .xr-flash{outline:2px solid var(--focus);outline-offset:-1px}
.ldiff .xrfs{position:fixed;inset:0;z-index:36;display:flex;flex-direction:column;background:var(--page);color:var(--text);
  overflow:hidden;font:13px/1.45 "Segoe UI",Arial,Helvetica,sans-serif}
.ldiff .xrfs[hidden]{display:none}
.ldiff .xrfs:focus{outline:none}
.ldiff .xrh{flex:none;display:flex;align-items:center;gap:8px 12px;flex-wrap:wrap;padding:8px 16px;
  background:var(--band);border-bottom:1px solid var(--edge)}
.ldiff .xrh .xrnav{display:inline-flex;gap:3px}
.ldiff .xrh button,.ldiff .xrf button{font:12px "Segoe UI",Arial,sans-serif;color:var(--button-text);
  background:var(--button);border:1px solid var(--button-line);border-radius:2px;padding:2px 8px;cursor:pointer}
.ldiff .xrh button:hover,.ldiff .xrf button:hover{background:var(--button-hover)}
.ldiff .xrh button:disabled,.ldiff .xrf button:disabled{color:var(--button-off-text);cursor:default}
.ldiff .xrh .xrtit{font:600 14px/1.3 Consolas,"Courier New",monospace;word-break:break-word}
.ldiff .xrh .xraddr{font:600 12px/1.35 Consolas,"Courier New",monospace;padding:1px 6px;border-radius:2px;
  background:var(--field);border:1px solid var(--edge);color:var(--text);white-space:nowrap}
.ldiff .xrh .xrmeta{font-size:12px;color:var(--muted)}
.ldiff .xrh .xrdef{font-size:12px;color:var(--link);background:var(--page);border:1px solid var(--button-line);
  border-radius:2px;padding:2px 8px;cursor:pointer}
.ldiff .xrh .xrdef:hover{background:var(--hover)}
.ldiff .xrh .xrcls{margin-left:auto;font-weight:600;padding:2px 10px}
.ldiff .xrf{flex:none;display:flex;align-items:center;gap:6px 10px;flex-wrap:wrap;padding:6px 16px;
  background:var(--row);border-bottom:1px solid var(--grid)}
.ldiff .xrf .xrg{display:inline-flex;gap:2px}
.ldiff .xrf button[aria-pressed="true"]{background:var(--selected);border-color:var(--focus);font-weight:600}
.ldiff .xrf input{margin-left:auto;min-width:180px;max-width:320px;flex:1 1 180px;padding:3px 8px;
  font:12.5px "Segoe UI",Arial,sans-serif;background:var(--input);color:var(--input-text);
  border:1px solid var(--edge);border-radius:2px}
.ldiff .xrf input:focus{outline:none;border-color:var(--focus)}
.ldiff .xrbd{flex:1 1 0;min-height:0;overflow:auto;padding:8px 16px 16px}
.ldiff .xremp{padding:18px 8px;color:var(--muted);font-style:italic}
.ldiff table.xrt{width:100%;border-collapse:collapse;font-size:12.5px}
.ldiff table.xrt th{position:sticky;top:0;z-index:2;text-align:left;padding:5px 8px;background:var(--band);
  border-bottom:1px solid var(--edge);font-weight:600;white-space:nowrap}
.ldiff table.xrt td{padding:5px 8px;border-bottom:1px solid var(--grid);vertical-align:top}
.ldiff table.xrt tbody tr{cursor:pointer}
.ldiff table.xrt tbody tr.xrd{background:var(--opened-member)}
.ldiff table.xrt tbody tr.xrband{background:var(--row);border-top:2px solid var(--edge)}
.ldiff table.xrt tbody tr.xrband td{padding:5px 8px;font-weight:600;border-bottom:1px solid var(--line)}
.ldiff table.xrt tbody tr.xrband .xrbcnt{font-weight:400;color:var(--muted);margin-left:6px;font-size:11.5px}
.ldiff table.xrt tbody tr.xrbr{background:var(--opened-member)}
.ldiff table.xrt tbody tr.xrbr td{padding:4px 8px;border-bottom:1px solid var(--grid);font-size:12px}
.ldiff table.xrt tbody tr.xrbr:hover,.ldiff table.xrt tbody tr.xrband:hover{background:var(--hover)}
.ldiff table.xrt tbody tr.xrhit:hover{background:var(--hover)}
.ldiff table.xrt tbody tr.xrhit.sel{background:var(--selected)}
.ldiff table.xrt tbody tr.xst-added{background:var(--added-fill)}
.ldiff table.xrt tbody tr.xst-removed{background:var(--removed-fill)}
.ldiff table.xrt .xrcell{display:flex;align-items:stretch}
.ldiff table.xrt .xrgd{flex:none;width:18px;border-left:1.5px solid var(--edge);margin-left:6px}
.ldiff table.xrt .xrelb{flex:none;width:12px;height:10px;border-left:1.5px solid var(--edge);
  border-bottom:1.5px solid var(--edge);margin:0 6px 0 6px;align-self:flex-start}
.ldiff table.xrt .xrtw{display:inline-block;width:14px;color:var(--muted);font-size:11px;text-align:center;flex:none}
.ldiff table.xrt .xrblbl{font-weight:600;color:var(--text)}
.ldiff table.xrt .xrbsub{color:var(--muted);margin-left:6px;font-size:11.5px}
.ldiff table.xrt .xrbcode{font-family:Consolas,"Courier New",monospace;font-weight:600}
.ldiff table.xrt .xobj{font-weight:600;white-space:nowrap}
.ldiff table.xrt .xpath{display:block;font-size:11px;color:var(--muted);font-weight:400;word-break:break-all}
.ldiff table.xrt .xop{font-family:Consolas,"Courier New",monospace;white-space:nowrap}
.ldiff table.xrt .xaddr{display:inline-block;margin-left:6px;font:11px/1.4 Consolas,"Courier New",monospace;
  color:var(--muted);white-space:nowrap}
.ldiff table.xrt .xsame{color:var(--muted)}
.ldiff table.xrt .xsnip{display:block;font:11.5px/1.35 Consolas,"Courier New",monospace;color:var(--muted);
  margin-top:2px;word-break:break-word}
.ldiff table.xrt .xch{font-size:11.5px;color:var(--muted)}
.ldiff table.xrt .xch .xhop{display:inline-block;margin-right:4px}
.ldiff .xbg{display:inline-block;padding:0 5px;border-radius:2px;font:600 11px/1.5 Arial,sans-serif;
  border:1px solid var(--edge);color:var(--text);white-space:nowrap;margin-right:4px}
.ldiff .xbg.acc-w{background:var(--band);font-weight:700}
.ldiff .xbg.acc-rw{background:var(--row);font-weight:600}
.ldiff .xbg.acc-r{background:var(--page);font-weight:400}
.ldiff .xbg.lc{background:var(--page);border-style:dashed;color:var(--muted);font-weight:400}
.ldiff .xbg.mk{background:var(--field);border-color:var(--mark-line);font-weight:400}
.ldiff .xbg.st-added{background:var(--added-fill);border-color:var(--mark-line)}
.ldiff .xbg.st-removed{background:var(--removed-fill);border-color:var(--mark-line)}
.ldiff .xrft{flex:none;padding:5px 16px;font-size:11.5px;color:var(--muted);
  background:var(--row);border-top:1px solid var(--grid);display:flex;justify-content:space-between;gap:12px}
.ldiff .ptag .ex.warn{color:var(--removed);font-weight:600}
@media print{.ldiff .xrfs{display:none!important}}
"""

# Shared JS: lazy hydration of SCL/STL/FBD/interface/PLC-tag operands, the entries of .xrefdata (gzip), of the
# .xrefpart of a large page (parts_html) or by VS Code RPC,
# Focus-style overlay with history, access/scope/diff/text filtering, keyboard nav, and jump-to-location reveal.
JS = r"""
(function(){
var r=document.currentScript&&document.currentScript.closest('.ldiff');
if(!r)return;
var dataEl=r.querySelector('script.xrefdata'),hasHost=!!window.tiaVsCode,
 parts=[].slice.call(r.querySelectorAll('script.xrefpart')),read=[];
if(!dataEl&&!parts.length&&!hasHost)return;
var de=document.documentElement,store=null,decoding=null,reqSeq=0,pending=null;
var hist=[],hPos=-1,curData=null,curCtx=null,curSel=-1,visibleHits=[],prevOv='',prevFocus=null,originY=0;
var xrSid='xr-'+Math.random().toString(36).slice(2),inXrHist=false,xrDepth=0,ignorePop=false;
var flt={acc:'all',origins:{},matches:{},state:'all',q:''};
var shutBr={},shutBand={},allBranchKeys=[];

// A name without quotes, letters of any language, or a slice (%X0): one part of an operand, as xref.parse_operand reads it
var PART=/^[\p{L}\p{Nl}\p{No}_%][\p{L}\p{N}_%]*/u,
  NAME='(?:"(?:[^"]|"")*"|'+PART.source.slice(1)+')',MORE='(?:\\s*(?:\\.\\s*'+NAME+'|\\[[^\\]]*\\]|\\^))*',
  OPERAND=new RegExp('#'+NAME+MORE+'|"(?:[^"]|"")*"'+MORE+'|%[IQMEA](?:[XBWDL]\\d+(?:\\.\\d+)?|\\d+\\.\\d+)(?::P)?|%[TCZ]\\d+|'+
    '%DB\\d+\\.DB[XBWD]\\d+(?:\\.\\d+)?','giu');
// As Python's str.casefold for the letters lower case leaves apart
function low(s){return s.toLowerCase().replace(/\u00df/g,'ss').replace(/\u03c2/g,'\u03c3').replace(/\u00b5/g,'\u03bc')}
function quoted(n){return '"'+n.replace(/"/g,'""')+'"'}
// A name in a key, as xref.py's _key_part: in quotes where an operand cannot write it without
function keyPart(n){var m=PART.exec(n=low(n));return m&&m[0]==n?n:quoted(n)}

function normOp(raw){
  if(!raw)return null;
  var s=raw.trim().replace(/^not(?:\s+|$)/i,'').trim();
  if(!s||s=='...'||/^wire#/i.test(s)||s.toLowerCase()=='eno')return null;
  if(s[0]=='%'){
    var m=/^%([iqmea])(?:([xbwdl])(\d+(?:\.\d+)?)|(\d+)\.(\d+))(?::p)?$/i.exec(s);
    if(m){
      var a=({e:'i',a:'q'})[m[1].toLowerCase()]||m[1].toLowerCase();
      if(m[4]!=null)return '%'+a+parseInt(m[4],10)+'.'+parseInt(m[5],10);
      var sz=(m[2]||'').toLowerCase(),num=m[3];
      if(num.indexOf('.')>=0){var ps=num.split('.');return '%'+a+parseInt(ps[0],10)+'.'+parseInt(ps[1],10)}
      return '%'+a+sz+parseInt(num,10);
    }
    var mt=/^%([tcz])(\d+)$/i.exec(s);
    if(mt){var ta=mt[1].toLowerCase()=='z'?'c':mt[1].toLowerCase();return '%'+ta+parseInt(mt[2],10)}
    var md=/^%db(\d+)\.db([xbwd])(\d+)(?:\.(\d+))?$/i.exec(s);
    if(md){var dsz=md[2].toLowerCase();return '%db'+parseInt(md[1],10)+'.db'+dsz+parseInt(md[3],10)+(dsz=='x'?'.'+parseInt(md[4]||'0',10):'')}
    return null;
  }
  if(s[0]!='#'&&s[0]!='"')return null;
  var scope=s[0]=='#'?'local':'global',pos=scope=='local'?1:0,n=s.length;
  function readId(st){
    if(st>=n)return [null,st];
    if(s[st]=='"'){
      var j=st+1,b='';
      while(j<n){
        if(s[j]=='"'){if(j+1<n&&s[j+1]=='"'){b+='"';j+=2;continue}return [b,j+1]}
        b+=s[j];j++;
      }
      return [null,st];
    }
    var mr=PART.exec(s.slice(st));
    return mr?[mr[0],st+mr[0].length]:[null,st];
  }
  var rd=readId(pos),root=rd[0];pos=rd[1];
  if(!root)return null;
  var out=(scope=='local'?'#'+keyPart(root):'"'+low(root)+'"');
  while(pos<n){
    var ch=s[pos];
    if(/\s/.test(ch)||ch=='^'){pos++;continue}
    if(ch=='.'){
      pos++;while(pos<n&&/\s/.test(s[pos]))pos++;
      var pr=readId(pos);if(!pr[0])break;
      pos=pr[1];out+='.'+keyPart(pr[0]);continue;
    }
    if(ch=='['){
      var d=1,j=pos+1,qt=null;
      while(j<n&&d>0){
        var c=s[j];
        if(qt){if(c==qt)qt=null}
        else if(c=='"'||c=="'")qt=c;
        else if(c=='[')d++;
        else if(c==']')d--;
        j++;
      }
      if(d!=0)break;
      var inner=s.slice(pos+1,j-1);pos=j;
      var parts=inner.split(',').map(function(x){x=x.trim();return /^[+-]?\d+$/.test(x)?String(parseInt(x,10)):'*'});
      out+='['+parts.join(',')+']';continue;
    }
    break;
  }
  return out;
}

function opSegments(raw){
  // Split compound operand (#ioDrive.Fault, "PlantDb".Conv1.Speed) into per-segment prefix slices [{s,e,key,disp}]
  var s=raw||'',n=s.length,pos=0,out=[];
  if(!n||(s[0]!='#'&&s[0]!='"')){
    var k0=normOp(s);return k0?[{s:0,e:n,key:k0,disp:s}]:[];
  }
  function readId(st){
    if(st>=n)return [null,st];
    if(s[st]=='"'){
      var j=st+1;
      while(j<n){
        if(s[j]=='"'){if(j+1<n&&s[j+1]=='"'){j+=2;continue}return [s.slice(st,j+1),j+1]}
        j++;
      }
      return [null,st];
    }
    var mr=PART.exec(s.slice(st));
    return mr?[mr[0],st+mr[0].length]:[null,st];
  }
  var rStart=0,rd=readId(s[0]=='#'?1:0);
  if(!rd[0])return [];
  pos=rd[1];
  while(pos<n&&s[pos]=='^')pos++;
  var rk=normOp(s.slice(0,pos));
  if(rk)out.push({s:rStart,e:pos,key:rk,disp:s.slice(0,pos)});
  while(pos<n){
    if(/\s/.test(s[pos])||s[pos]=='^'){pos++;continue}
    if(s[pos]=='.'){
      pos++;while(pos<n&&/\s/.test(s[pos]))pos++;
      var segStart=pos,pr=readId(pos);if(!pr[0])break;
      pos=pr[1];
      while(pos<n&&s[pos]=='^')pos++;
      // Attach immediate [...] index to this segment so Arr[0] clicks as Arr[0]
      while(pos<n&&s[pos]=='['){
        var d=1,j=pos+1,qt=null;
        while(j<n&&d>0){
          var c=s[j];
          if(qt){if(c==qt)qt=null}else if(c=='"'||c=="'")qt=c;
          else if(c=='[')d++;else if(c==']')d--;
          j++;
        }
        if(d!=0)break;
        pos=j;
      }
      var sk=normOp(s.slice(0,pos));
      if(sk)out.push({s:segStart,e:pos,key:sk,disp:s.slice(0,pos)});
      continue;
    }
    if(s[pos]=='['){
      var d2=1,j2=pos+1,qt2=null;
      while(j2<n&&d2>0){
        var c2=s[j2];
        if(qt2){if(c2==qt2)qt2=null}else if(c2=='"'||c2=="'")qt2=c2;
        else if(c2=='[')d2++;else if(c2==']')d2--;
        j2++;
      }
      if(d2!=0)break;
      pos=j2;
      if(out.length){
        var ak=normOp(s.slice(0,pos));
        if(ak){out[out.length-1].e=pos;out[out.length-1].key=ak;out[out.length-1].disp=s.slice(0,pos)}
      }
      continue;
    }
    break;
  }
  return out;
}

function hydrateLadGroup(g){
  if(g._xrh)return;g._xrh=1;
  var gk=g.getAttribute('data-xr')||'';
  if(gk.indexOf('.')<0)return;
  var ops=[].slice.call(g.querySelectorAll('text.l-text'));
  if(!ops.length)return;
  ops.sort(function(a,b){return (parseFloat(a.getAttribute('y'))||0)-(parseFloat(b.getAttribute('y'))||0)});
  var full='',ranges=[];
  ops.forEach(function(t){
    var s=t.textContent||'';
    ranges.push({el:t,s:full.length,e:full.length+s.length,txt:s});
    full+=s;
  });
  var segs=opSegments(full);
  if(segs.length<=1)return;
  var NS='http://www.w3.org/2000/svg';
  ranges.forEach(function(rg){
    var cur=rg.s,frag=document.createDocumentFragment(),changed=false;
    segs.forEach(function(sg){
      if(sg.e<=rg.s||sg.s>=rg.e)return;
      var a=Math.max(sg.s,rg.s),b=Math.min(sg.e,rg.e);
      if(a>cur)frag.appendChild(document.createTextNode(rg.txt.slice(cur-rg.s,a-rg.s)));
      var ts=document.createElementNS(NS,'tspan');
      ts.setAttribute('class','xr');ts.setAttribute('data-xr',sg.key);
      ts.textContent=rg.txt.slice(a-rg.s,b-rg.s);
      frag.appendChild(ts);cur=b;changed=true;
    });
    if(changed){
      if(cur<rg.e)frag.appendChild(document.createTextNode(rg.txt.slice(cur-rg.s)));
      rg.el.textContent='';rg.el.appendChild(frag);
    }
  });
}

function hydrateSclCell(td){
  if(td._xrh)return;td._xrh=1;
  var hasCol=!!td.querySelector('.so,.sl,.sb,.sk,.sx');
  if(!hasCol){
    var txt=td.textContent||'';
    if(!/[#"%]/.test(txt))return;
    var walker=document.createTreeWalker(td,NodeFilter.SHOW_TEXT,null),nodes=[],nd;
    while((nd=walker.nextNode()))nodes.push(nd);
    nodes.forEach(function(tn){
      var v=tn.nodeValue;if(!v||!/[#"%]/.test(v))return;
      OPERAND.lastIndex=0;var m,last=0,frag=null;
      while((m=OPERAND.exec(v))){
        var segs=opSegments(m[0]);if(!segs.length)continue;
        if(!frag)frag=document.createDocumentFragment();
        if(m.index>last)frag.appendChild(document.createTextNode(v.slice(last,m.index)));
        var cur=0;
        segs.forEach(function(sg){
          if(sg.s>cur)frag.appendChild(document.createTextNode(m[0].slice(cur,sg.s)));
          var sp=document.createElement('span');sp.className='xr';sp.setAttribute('data-xr',sg.key);
          sp.title='Cross-reference '+sg.disp;sp.textContent=m[0].slice(sg.s,sg.e);
          frag.appendChild(sp);cur=sg.e;
        });
        if(cur<m[0].length)frag.appendChild(document.createTextNode(m[0].slice(cur)));
        last=m.index+m[0].length;
      }
      if(frag){if(last<v.length)frag.appendChild(document.createTextNode(v.slice(last)));tn.parentNode.replaceChild(frag,tn)}
    });
    return;
  }
  // Collect colour spans in document order, assigning each dotted segment its own cumulative prefix key
  var toks=[].slice.call(td.querySelectorAll('span[class]'));
  var INST_M=/^(TON|TOF|TP|TONR|R_TRIG|F_TRIG|CTU|CTD|CTUD|S_RS|S_SR|RS|SR)$/i;
  for(var i=0;i<toks.length;i++){
    var el=toks[i],t=el.textContent||'';
    if(!/^(so|sl|sb)$/.test(el.className)||!/^[#"%]/.test(t))continue;
    var parts=[t],j=i+1,lastEl=el;
    var rk=normOp(t);
    if(rk){el.classList.add('xr');el.setAttribute('data-xr',rk);el.title='Cross-reference '+t}
    while(j<toks.length){
      var nx=toks[j],nt=nx.textContent||'';
      if(nx.className=='sx'&&nt=='^'){parts.push('^');j++;continue}
      if(nx.className=='sx'&&nt=='.'&&j+1<toks.length&&/^(so|sb)$/.test(toks[j+1].className)){
        var mt=toks[j+1].textContent||'';
        if(toks[j+1].className=='sb'&&INST_M.test(mt))break;
        parts.push('.',mt);
        var pref=parts.join(''),pk=normOp(pref);
        lastEl=toks[j+1];
        if(pk){lastEl.classList.add('xr');lastEl.setAttribute('data-xr',pk);lastEl.title='Cross-reference '+pref}
        j+=2;continue;
      }
      if(nx.className=='sx'&&nt=='['){
        var dep=1,k=j+1,buf='[';
        while(k<toks.length&&dep>0){
          var kt=toks[k].textContent||'';buf+=kt;
          if(toks[k].className=='sx'){if(kt=='[')dep++;else if(kt==']')dep--}
          k++;
        }
        if(dep==0){
          parts.push(buf);
          var apref=parts.join(''),ak=normOp(apref);
          if(ak&&lastEl){lastEl.setAttribute('data-xr',ak);lastEl.title='Cross-reference '+apref}
          // Also mark inner operand tokens clickable on their own
          for(var u=j+1;u<k-1;u++){
            var ue=toks[u],ut=ue.textContent||'';
            if(/^(so|sl)$/.test(ue.className)&&/^[#"%]/.test(ut)){
              var uk=normOp(ut);if(uk){ue.classList.add('xr');ue.setAttribute('data-xr',uk);ue.title='Cross-reference '+ut}
            }
          }
          j=k;continue;
        }
        break;
      }
      break;
    }
    i=j-1;
  }
}

function xhost(sec){
  if(sec){
    var x=sec.querySelector(':scope>.bh>.xctx,:scope>.xctx');if(x)return x;
    if(sec.hasAttribute('data-xblk')||sec.hasAttribute('data-xdev')||sec.hasAttribute('data-xkind'))return sec;
    var bh=sec.querySelector(':scope>.bh');
    if(bh&&(bh.hasAttribute('data-xblk')||bh.hasAttribute('data-xdev')||bh.hasAttribute('data-xkind')))return bh;
  }
  return r.querySelector(':scope>.xctx')||r;
}

// A called FB's or FC's name opens its block, where the page says where that is (data-xcalls: {name: the block's key in
// a page of the whole program, its path in VS Code's viewer}): the name and the number in a box's head, and a name in text
function hydrateCalls(sec,calls){
  function mark(el,name){
    var p=calls[(name||'').trim().replace(/^"|"$/g,'').toLowerCase()];
    if(!p)return false;
    el.classList.add('xr','xcall');el.removeAttribute('data-xr');el.setAttribute('data-call',p);
    return true;
  }
  sec.querySelectorAll('svg.lad rect.l-head').forEach(function(h){
    var t=h.nextElementSibling;
    while(t&&t.tagName!='text')t=t.nextElementSibling;
    var no=t&&t.classList.contains('l-num')?t:null,nm=no?no.nextElementSibling:t;
    if(nm&&mark(nm,nm.textContent)&&no)mark(no,nm.textContent);
  });
  sec.querySelectorAll('table.scl .xr[data-xr]').forEach(function(s){
    var isCall=s.classList.contains('sb')||(!s.classList.contains('so')&&!s.classList.contains('sl')&&
      s.nextSibling&&/^\s*\(/.test(s.nextSibling.nodeValue||''));
    if(isCall&&/^"[^"]*"$/.test(s.textContent)&&mark(s,s.textContent))s.title='Open '+s.textContent;
  });
}

function hydrateSection(sec){
  if(!sec||sec._xrh)return;sec._xrh=1;
  var host=xhost(sec);
  var kind=host.getAttribute('data-xkind')||'',bname=host.getAttribute('data-xname')||'';
  sec.querySelectorAll('table.scl td:not(.ln)').forEach(hydrateSclCell);
  sec.querySelectorAll('svg.lad g.xr[data-xr]').forEach(hydrateLadGroup);
  if(sec.classList.contains('ptag')){
    sec.querySelectorAll('table.itf tr').forEach(function(tr){
      var td=tr.querySelector('td.tn');if(!td)return;
      var sp=td.querySelector(':scope>span');if(!sp)return;
      var nm=(sp.querySelector('.tx.ins')||sp.querySelector('.tx.del')||sp).textContent.trim();
      var key=nm?normOp(quoted(nm)):null;
      if(key){sp.classList.add('xr');sp.setAttribute('data-xr',key);tr.setAttribute('data-row-xr',key)}
    });
    return;
  }
  var calls=host.getAttribute('data-xcalls');
  if(calls)hydrateCalls(sec,JSON.parse(calls));
  if(!bname)return;
  var isDb=kind=='DATA_BLOCK'||kind=='DB'||kind=='IDB';
  sec.querySelectorAll('table.itf').forEach(function(tbl){
    var stack=[],hasSec=!!tbl.querySelector('tr.sec');
    [].forEach.call(tbl.rows,function(tr){
      if(tr.classList.contains('hd')||tr.classList.contains('skip'))return;
      if(tr.classList.contains('sec')){stack=[];return}
      var td=tr.querySelector('td.nm[data-d]');if(!td)return;
      var d=+td.getAttribute('data-d'),depth=hasSec?d-1:d;
      if(depth<0)return;
      // Extract member name text (excluding .tw twisty and .ex notes)
      var ins=td.querySelector(':scope>.tx.ins'),rawNm='';
      if(ins){rawNm=ins.textContent.trim()}
      else{
        for(var c=td.firstChild;c;c=c.nextSibling){
          if(c.nodeType==3)rawNm+=c.nodeValue;
          else if(c.nodeType==1&&c.classList.contains('tx')&&!c.classList.contains('del'))rawNm+=c.textContent;
        }
        rawNm=rawNm.trim();
      }
      if(!rawNm)return;
      // The table shows a name without quotes; an array's element as its index
      stack.length=depth;stack[depth]=rawNm.replace(/^[^\[].*?(?=(?:\[[^\]]*\])*$)/,quoted);
      var full=(isDb?quoted(bname)+'.':'#')+stack.join('.');
      var key=normOp(full);if(!key)return;
      tr.setAttribute('data-row-xr',key);
      // Wrap plain name text node in <span class="xrn xr"> so clicking name opens xref while .tw still folds
      if(!td.querySelector('.xr')){
        for(var n=td.firstChild;n;n=n.nextSibling){
          if(n.nodeType==3&&n.nodeValue.trim()){
            var sp=document.createElement('span');sp.className='xrn xr';sp.setAttribute('data-xr',key);
            sp.textContent=n.nodeValue;td.replaceChild(sp,n);break;
          }
          if(n.nodeType==1&&n.classList.contains('tx')){
            n.classList.add('xr');n.setAttribute('data-xr',key);
          }
        }
      }
    });
  });
}

// The entry of a key in a page that holds them in parts, in the order of their keys: a part begins with data-from. The
// parts read last are kept, not all, as those of a large program are 100 MB and more
function partEntry(k){
  var a=0,b=parts.length-1;
  while(a<b){var m=(a+b+1)>>1;if(parts[m].getAttribute('data-from')<=k)a=m;else b=m-1}
  var p=read.filter(function(x){return x.at==a})[0];
  if(!p){p={at:a,entries:JSON.parse(r.ldiffUnpack(parts[a]))};read=[p].concat(read.slice(0,7))}
  return p.entries[k];
}

function loadStore(){
  if(store)return Promise.resolve(store);
  if(decoding)return decoding;
  if(!dataEl)return Promise.resolve(null);
  var b64=dataEl.textContent.trim();
  if(!b64)return Promise.resolve(null);
  var bin=atob(b64),arr=new Uint8Array(bin.length);
  for(var i=0;i<bin.length;i++)arr[i]=bin.charCodeAt(i);
  var ds=new DecompressionStream('gzip');
  decoding=new Response(new Blob([arr]).stream().pipeThrough(ds)).json().then(function(d){store=d;return d});
  return decoding;
}

// Build overlay DOM once
var ov=document.createElement('div');ov.className='xrfs';ov.hidden=true;ov.tabIndex=-1;
ov.setAttribute('role','dialog');ov.setAttribute('aria-label','Cross-references');
ov.innerHTML='<div class="xrh"><span class="xrnav"><button type="button" class="xrbk" title="Back (Alt+Left)" disabled>\u2190</button>'+
 '<button type="button" class="xrfw" title="Forward (Alt+Right)" disabled>\u2192</button></span>'+
 '<span class="xrtit"></span><span class="xraddr" hidden></span><span class="xrmeta"></span><button type="button" class="xrdef" hidden></button>'+
 '<button type="button" class="xrcls" title="Close (Esc)">\u00d7 Close</button></div>'+
 '<div class="xrf"></div><div class="xrbd"></div><div class="xrft"><span class="xrcnt"></span><span class="xrlim"></span></div>';
r.appendChild(ov);

var bBack=ov.querySelector('.xrbk'),bFwd=ov.querySelector('.xrfw'),elTit=ov.querySelector('.xrtit'),
 elAddr=ov.querySelector('.xraddr'),elMeta=ov.querySelector('.xrmeta'),bDef=ov.querySelector('.xrdef'),bCls=ov.querySelector('.xrcls'),
 elFlt=ov.querySelector('.xrf'),elBody=ov.querySelector('.xrbd'),elCnt=ov.querySelector('.xrcnt'),elLim=ov.querySelector('.xrlim');

function esc(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;')}

function kindText(k){
  return ({FUNCTION_BLOCK:'FB',FUNCTION:'FC',ORGANIZATION_BLOCK:'OB',DATA_BLOCK:'DB',TYPE:'UDT'})[k]||k;
}

function openOverlay(){
  if(ov.hidden){prevOv=de.style.overflow;prevFocus=document.activeElement;de.style.overflow='hidden';ov.hidden=false}
  ov.focus({preventScroll:true});
}

function closeVisual(restoreScroll){
  if(ov.hidden)return;
  ov.hidden=true;de.style.overflow=prevOv;
  if(restoreScroll)window.scrollTo(0,originY);
  if(prevFocus&&prevFocus.focus)try{prevFocus.focus({preventScroll:true})}catch(e){}
}

function closeOverlay(){
  var wasOpen=!ov.hidden;
  closeVisual(true);
  if(wasOpen&&inXrHist){
    inXrHist=false;xrDepth=0;
    try{history.replaceState({xrClosed:1,sid:xrSid},'')}catch(e){}
  }
}

function pushXrState(pos){
  try{
    if(pos===0&&history.state&&history.state.xrClosed&&history.state.sid===xrSid){
      history.replaceState({xr:1,sid:xrSid,pos:pos},'');
    }else{
      history.pushState({xr:1,sid:xrSid,pos:pos},'');
    }
    inXrHist=true;xrDepth=pos+1;
  }catch(e){}
}

function flashEl(el){
  if(!el)return;
  el.classList.add('xr-flash');
  el.scrollIntoView({behavior:'auto',block:'center'});
  setTimeout(function(){el.classList.remove('xr-flash')},1800);
}

function revealInSection(sec,net,line,member){
  if(!sec)return false;
  // Switch standalone block viewer to Drawing tab if hidden
  var dv=sec.closest('.view[data-view="drawing"]');
  if(dv&&dv.hidden){var b=document.querySelector('.vbar .sw button[data-view="drawing"]');if(b)b.click()}
  if(member){
    hydrateSection(sec);
    var mk=normOp(member)||member;
    var tr=sec.querySelector('tr[data-row-xr="'+CSS.escape(mk)+'"]');
    if(tr){
      var nw=tr.closest('.nw');if(nw){nw.classList.remove('fold');nw.classList.add('all')}
      var tbl=tr.closest('table.itf');if(tbl&&tbl.ldiffFold)tbl.ldiffFold(false);
      flashEl(tr);return true;
    }
  }
  if(net!=null){
    var nws=[].slice.call(sec.querySelectorAll('.nw'));
    var hitNw=null;
    for(var i=0;i<nws.length;i++){
      var nos=nws[i].querySelectorAll('.nwt .no');
      for(var j=0;j<nos.length;j++){
        if(parseInt((nos[j].textContent||'').replace(/\D/g,''),10)==net){hitNw=nws[i];break}
      }
      if(hitNw)break;
    }
    if(hitNw){
      hitNw.classList.remove('fold');
      if(line!=null){
        hitNw.classList.add('all');
        var lns=hitNw.querySelectorAll('table.scl td.ln');
        for(var k=0;k<lns.length;k++){
          if(parseInt(lns[k].textContent,10)==line){flashEl(lns[k].parentNode);return true}
        }
      }
      flashEl(hitNw);return true;
    }
  }
  flashEl(sec.querySelector('.bh')||sec);return true;
}

function jumpTo(target){
  if(hasHost){
    var selfSec=r.querySelector('section.blk');
    var selfHost=xhost(selfSec);
    var selfPath=selfHost&&selfHost.getAttribute('data-xblk');
    if(target.path&&selfPath&&target.path==selfPath){
      closeVisual(false);revealInSection(selfSec,target.net,target.line,target.memberKey);return;
    }
    window.tiaVsCode.postMessage({
      type:'tia-xref-open',path:target.path,net:target.net,line:target.line,
      member:target.memberKey||null,pageKey:target.pageKey||null,side:(curCtx&&curCtx.side)||null
    });
    closeVisual(false);return;
  }
  if(target.pageKey=='self'){
    closeVisual(false);
    if(inXrHist){try{history.pushState({xrJump:1,sid:xrSid},'')}catch(e){}inXrHist=false;xrDepth=0}
    revealInSection(r.querySelector('section.blk'),target.net,target.line,target.memberKey);return;
  }
  if(target.pageKey){
    closeVisual(false);
    var a=r.querySelector('.tree a.obj[data-key="'+CSS.escape(target.pageKey)+'"]');
    var prevHash=location.hash;
    if(a){a.click()}
    if(inXrHist){
      if(location.hash==prevHash){try{history.pushState({xrJump:1,sid:xrSid},'')}catch(e){}}
      inXrHist=false;xrDepth=0;
    }
    var bh=r.querySelector('#blk-'+CSS.escape(target.pageKey));
    var sec=bh?bh.closest('section.blk'):r.querySelector('section.blk.on');
    setTimeout(function(){revealInSection(sec,target.net,target.line,target.memberKey)},20);
  }
}

var ORIGIN_LABELS={direct:'Direct',via_interface:'Via interface',via_instance:'Via instance',
  upstream:'Upstream caller',external_instance:'External instance'};
var MATCH_LABELS={exact:'exact',child:'child',parent:'parent',bit_overlap:'bit overlap'};
var ACC_LABELS={W:'Write',R:'Read','R/W':'Read / Write'};

function renderFilters(data){
  var hits=data.hits||[];
  var nW=0,nR=0,origs={},mchs={},sts={};
  hits.forEach(function(h){
    if(h.acc=='W'||h.acc=='R/W')nW++;
    if(h.acc=='R'||h.acc=='R/W')nR++;
    origs[h.origin]=(origs[h.origin]||0)+1;
    mchs[h.match]=(mchs[h.match]||0)+1;
    if(h.state)sts[h.state]=(sts[h.state]||0)+1;
  });
  var acts=[],html='';
  function group(items){
    if(!items.length)return;
    html+='<span class="xrg">'+items.map(function(it){
      var idx=acts.length;acts.push(it.cb);
      return '<button type="button" data-xa="'+idx+'" aria-pressed="'+(it.on?'true':'false')+'">'+esc(it.label)+'</button>';
    }).join('')+'</span>';
  }
  group([
    {label:'All ('+hits.length+')',on:flt.acc=='all',cb:function(){flt.acc='all';renderFilters(data);renderTable(data)}},
    {label:'Write ('+nW+')',on:flt.acc=='W',cb:function(){flt.acc='W';renderFilters(data);renderTable(data)}},
    {label:'Read ('+nR+')',on:flt.acc=='R',cb:function(){flt.acc='R';renderFilters(data);renderTable(data)}}
  ]);
  var orItems=[];
  ['direct','via_interface','via_instance','upstream','external_instance'].forEach(function(o){
    if(!origs[o])return;
    var on=flt.origins[o]!==false;
    orItems.push({label:ORIGIN_LABELS[o]+' ('+origs[o]+')',on:on,cb:function(){flt.origins[o]=!on;renderFilters(data);renderTable(data)}});
  });
  if(orItems.length>1)group(orItems);
  var mkItems=[];
  ['child','parent','bit_overlap'].forEach(function(m){
    if(!mchs[m])return;
    var on=flt.matches[m]!==false;
    mkItems.push({label:MATCH_LABELS[m]+' ('+mchs[m]+')',on:on,cb:function(){flt.matches[m]=!on;renderFilters(data);renderTable(data)}});
  });
  if(mkItems.length)group(mkItems);
  if(data.diff&&(sts.added||sts.removed)){
    var stItems=[{label:'All changes',on:flt.state=='all',cb:function(){flt.state='all';renderFilters(data);renderTable(data)}}];
    if(sts.added)stItems.push({label:'Added ('+sts.added+')',on:flt.state=='added',cb:function(){flt.state='added';renderFilters(data);renderTable(data)}});
    if(sts.removed)stItems.push({label:'Removed ('+sts.removed+')',on:flt.state=='removed',cb:function(){flt.state='removed';renderFilters(data);renderTable(data)}});
    group(stItems);
  }
  var hasNested=hits.some(function(h){return h.origin=='via_interface'||h.origin=='via_instance'});
  if(hasNested){
    var anyOpen=allBranchKeys.length?allBranchKeys.some(function(k){return !shutBr[k]}):!Object.keys(shutBr).length;
    group([{label:anyOpen?'Collapse nested':'Expand nested',on:!anyOpen,cb:function(){
      var shut=anyOpen;
      allBranchKeys.forEach(function(k){shutBr[k]=shut});
      renderTable(data);renderFilters(data);
    }}]);
  }
  html+='<input type="search" placeholder="Filter by block, network, operand, chain...">';
  elFlt.innerHTML=html;
  elFlt.querySelectorAll('button[data-xa]').forEach(function(b){b.onclick=acts[+b.getAttribute('data-xa')]});
  var inp=elFlt.querySelector('input');
  inp.value=flt.q;
  inp.oninput=function(){flt.q=inp.value;renderTable(data)};
}

function hopKey(c){
  return [c.path||'',c.net==null?'':c.net,c.sec||'',(c.callee||'').toLowerCase(),(c.param||'').toLowerCase(),c.actual||''].join('|');
}

function countTree(nd){
  var c={n:0,r:0,w:0,rw:0,lc:0};
  (nd.hits||[]).forEach(function(h){
    c.n++;if(h.acc=='W'){c.w++;if(h.lc)c.lc++}else if(h.acc=='R/W'){c.rw++;if(h.lc)c.lc++}else c.r++;
  });
  (nd.children||[]).forEach(function(ch){
    var s=countTree(ch);c.n+=s.n;c.r+=s.r;c.w+=s.w;c.rw+=s.rw;c.lc+=s.lc;
  });
  return c;
}

function fmtCounts(c){
  var ps=[];
  if(c.r)ps.push(c.r+' Read');
  if(c.w)ps.push(c.w+' Write'+(c.lc&&c.lc==c.w?' (local copy)':c.lc?' ('+c.lc+' local copy)':''));
  if(c.rw)ps.push(c.rw+' Read / Write');
  return c.n+' access'+(c.n==1?'':'es')+(ps.length?' \u00b7 '+ps.join(', '):'');
}

function fmtBranchLabel(hops,attached){
  if(!hops.length)return '';
  var last=hops[hops.length-1],pre=hops.slice(0,-1),parts=[];
  if(!attached){
    pre.forEach(function(h){
      parts.push(h.sec=='INSTANCE'?esc(h.actual||h.name):esc(h.name)+(h.net!=null?' NW'+h.net:'')+' ('+esc(h.param)+')');
    });
  }
  if(last.sec=='INSTANCE'){
    var target=last.callee||last.param;
    var via=parts.length?parts.join(' \u2192 ')+' \u2192 ':'';
    return 'via instance <span class="xrbcode">'+via+esc(last.actual||last.name)+'</span> \u2192 inside <span class="xrblbl">'+esc(target)+'</span>';
  }
  var prefix=parts.length?'from <span class="xrbcode">'+parts.join(' \u2192 ')+'</span> \u2192 ':(!attached?'from <span class="xrbcode">'+esc(last.name)+(last.net!=null?' NW'+last.net:'')+'</span> \u2192 ':'');
  var tgt=last.callee||'called block';
  return prefix+'inside <span class="xrblbl">'+esc(tgt)+'</span> via <span class="xrbcode">'+esc(last.param)+'</span>'+(last.sec?' ('+esc(last.sec)+')':'');
}

function renderTable(data){
  var hits=data.hits||[],q=flt.q.trim().toLowerCase();
  var filtered=hits.filter(function(h){
    if(flt.acc=='W'&&h.acc!='W'&&h.acc!='R/W')return false;
    if(flt.acc=='R'&&h.acc!='R'&&h.acc!='R/W')return false;
    if(flt.origins[h.origin]===false)return false;
    if(h.match!='exact'&&flt.matches[h.match]===false)return false;
    if(data.diff&&flt.state!='all'&&h.state!=flt.state)return false;
    if(q){
      var hay=(h.name+' '+h.path+' '+(h.netTitle||'')+' '+(h.target||'')+' '+(h.tAddr||'')+' '+h.op+' '+(h.opAddr||'')+' '+(h.snip||'')+' '+
        (h.chain||[]).map(function(c){return c.name+' '+(c.callee||'')+' '+c.param+' '+c.actual}).join(' ')).toLowerCase();
      if(hay.indexOf(q)<0)return false;
    }
    return true;
  });
  elCnt.textContent=filtered.length+' of '+hits.length+' reference'+(hits.length==1?'':'s');
  elLim.textContent=data.limits||'';
  if(!filtered.length){
    visibleHits=[];allBranchKeys=[];
    elBody.innerHTML='<div class="xremp">'+(hits.length?'No references match the current filter.':'No references found in exported PLC blocks.')+'</div>';
    curSel=-1;return;
  }
  var showDiff=!!data.diff,colCount=showDiff?7:6;
  var upHits=[],ovHits=[],mainHits=[];
  filtered.forEach(function(h){
    if(h.origin=='upstream'||h.origin=='external_instance')upHits.push(h);
    else if(h.origin=='direct'&&h.match=='bit_overlap')ovHits.push(h);
    else mainHits.push(h);
  });

  // Build recursive call/instance tree for mainHits
  var root={hop:null,key:'root',hits:[],children:[],byKey:{}};
  mainHits.forEach(function(h){
    var cur=root,ch=h.chain||[];
    for(var i=0;i<ch.length;i++){
      var hk=hopKey(ch[i]);
      if(!cur.byKey[hk]){
        var nxt={hop:ch[i],key:cur.key+'>'+hk,hits:[],children:[],byKey:{}};
        cur.byKey[hk]=nxt;cur.children.push(nxt);
      }
      cur=cur.byKey[hk];
    }
    cur.hits.push(h);
  });

  var rows=[],navHits=[];allBranchKeys=[];
  function guides(depth,elbow){
    var g='';
    for(var d=0;d<depth;d++)g+='<span class="xrgd"></span>';
    if(elbow)g+='<span class="xrelb"></span>';
    return g;
  }

  function renderHitRow(h,depth,inBranch){
    var idx=navHits.length;navHits.push(h);
    var accCls=h.acc=='W'?'acc-w':h.acc=='R/W'?'acc-rw':'acc-r';
    var badges='<span class="xbg '+accCls+'">'+esc(ACC_LABELS[h.acc]||h.acc)+'</span>';
    if(h.lc)badges+='<span class="xbg lc" title="Pass-by-value INPUT parameter: writes local copy only">local copy</span>';
    var tags='';
    if(h.match&&h.match!='exact')tags+='<span class="xbg mk">'+esc(MATCH_LABELS[h.match]||h.match)+'</span>';
    if(!inBranch&&h.origin&&h.origin!='direct')tags+='<span class="xbg mk">'+esc(ORIGIN_LABELS[h.origin]||h.origin)+'</span>';
    var loc=(h.net!=null?'Network '+h.net+(h.netTitle?': '+h.netTitle:''):'Interface')+(h.line!=null?' (line '+h.line+')':'');
    var chHtml='';
    if(!inBranch&&h.chain&&h.chain.length){
      chHtml='<div class="xch">'+h.chain.map(function(c){
        return '<span class="xhop">'+esc(c.name)+(c.net!=null?' NW'+c.net:'')+' ('+esc(c.param)+')</span>';
      }).join(' \u2192 ')+'</div>';
    }
    var snipHtml=h.snip?'<span class="xsnip">'+esc(h.snip)+'</span>':'';
    var kLbl=kindText(h.kind);
    var note=!hasHost&&!h.pageKey?' (not in this view)':'';
    var stCell=showDiff?'<td>'+(h.state&&h.state!='same'?'<span class="xbg st-'+esc(h.state)+'">'+esc(h.state)+'</span>':'\u2014')+'</td>':'';
    var cls='xrhit'+(depth>0?' xrd':'')+(h.state&&h.state!='same'?' xst-'+esc(h.state):'');
    var objInner='<span class="xobj">'+esc(h.name)+' ['+esc(kLbl+(h.num||''))+']</span><span class="xpath">'+esc(h.path+note)+'</span>';
    var objCell=depth>0?'<div class="xrcell">'+guides(depth,false)+'<div>'+objInner+'</div></div>':objInner;
    var tgt=h.target||h.op,sameOp=tgt===h.op;
    var tAddrHtml=h.tAddr?'<span class="xaddr">'+esc(h.tAddr)+'</span>':'';
    var oAddrHtml=!sameOp&&h.opAddr?'<span class="xaddr">'+esc(h.opAddr)+'</span>':'';
    var asHtml=(sameOp?'<span class="xsame">\u2014</span>':'<span class="xop">'+esc(h.op)+'</span>'+oAddrHtml)+(tags?'<div>'+tags+'</div>':'');
    rows.push('<tr data-hi="'+idx+'" class="'+cls+'"><td>'+objCell+'</td>'+
      '<td>'+esc(loc)+'</td><td>'+badges+'</td>'+
      '<td><span class="xop">'+esc(tgt)+'</span>'+tAddrHtml+'</td>'+
      '<td>'+asHtml+'</td>'+
      '<td>'+chHtml+snipHtml+'</td>'+stCell+'</tr>');
  }

  function renderBranch(node,depth,attached,prefixHops){
    // Collapse single-child pass-through chains (e.g. filtered-out intermediate block or multi-instance path)
    var hops=(prefixHops||[]).concat(node.hop?[node.hop]:[]);
    while(!node.hits.length&&node.children.length==1){
      node=node.children[0];
      if(node.hop)hops.push(node.hop);
    }
    var bkey=node.key;
    allBranchKeys.push(bkey);
    var shut=!!shutBr[bkey];
    var cnt=countTree(node);
    var lbl=fmtBranchLabel(hops,attached);
    rows.push('<tr class="xrbr" data-br="'+esc(bkey)+'"><td colspan="'+colCount+'"><div class="xrcell">'+
      guides(Math.max(0,depth-1),depth>0)+'<span class="xrtw">'+(shut?'\u25b8':'\u25be')+'</span>'+
      '<span>'+lbl+'<span class="xrbsub">'+esc(fmtCounts(cnt))+'</span></span></div></td></tr>');
    if(shut)return;
    renderNodeBody(node,depth,true);
  }

  function matchParentHit(hitsList,hop){
    var best=-1,bestScore=0,pl=(hop.param||'').toLowerCase();
    for(var i=0;i<hitsList.length;i++){
      var p=hitsList[i];
      if(p.path!=hop.path||(hop.net!=null&&p.net!=hop.net))continue;
      var sc=1;
      if(hop.line!=null&&p.line==hop.line)sc=2;
      if(pl&&p.snip&&p.snip.toLowerCase().indexOf(pl)>=0)sc=3;
      if(sc>bestScore){bestScore=sc;best=i}
    }
    return best;
  }

  function renderNodeBody(node,depth,inBranch){
    var byHit={},unattached=[];
    node.children.forEach(function(ch){
      var pi=ch.hop&&ch.hop.sec!='INSTANCE'?matchParentHit(node.hits,ch.hop):-1;
      if(pi>=0){(byHit[pi]=byHit[pi]||[]).push(ch)}
      else unattached.push(ch);
    });
    node.hits.forEach(function(h,i){
      renderHitRow(h,depth,inBranch);
      if(byHit[i]){
        byHit[i].forEach(function(ch){renderBranch(ch,depth+1,true,[])});
      }
    });
    unattached.forEach(function(ch){renderBranch(ch,depth+1,false,[])});
  }

  function addBand(id,title,summary,bodyFn){
    var shut=!!shutBand[id];
    rows.push('<tr class="xrband" data-band="'+esc(id)+'"><td colspan="'+colCount+'">'+
      '<span class="xrtw">'+(shut?'\u25b8':'\u25be')+'</span>'+esc(title)+
      '<span class="xrbcnt">'+esc(summary)+'</span></td></tr>');
    if(!shut)bodyFn();
  }

  var showBands=(upHits.length?1:0)+(mainHits.length?1:0)+(ovHits.length?1:0)>1||upHits.length>0||ovHits.length>0;

  if(upHits.length){
    upHits.sort(function(a,b){
      var oa=a.origin=='upstream'?0:1,ob=b.origin=='upstream'?0:1;
      if(oa!=ob)return oa-ob;
      return (a.chain?a.chain.length:0)-(b.chain?b.chain.length:0);
    });
    addBand('up','Upstream (callers & external instance)',upHits.length+' reference'+(upHits.length==1?'':'s'),function(){
      upHits.forEach(function(h){
        var d=h.origin=='upstream'&&h.chain&&h.chain.length>1?h.chain.length-1:0;
        renderHitRow(h,d,false);
      });
    });
  }

  if(mainHits.length){
    var nDir=root.hits.length,nInd=mainHits.length-nDir;
    var mainSum=nInd?(nDir?nDir+' direct, '+nInd+' inside calls':nInd+' inside calls'):nDir+' direct';
    if(showBands){
      addBand('main',nInd?'Direct & inside calls':'Direct accesses',mainSum,function(){renderNodeBody(root,0,false)});
    }else{
      renderNodeBody(root,0,false);
    }
  }

  if(ovHits.length){
    addBand('ov','Bit / AT overlaps',ovHits.length+' overlap'+(ovHits.length==1?'':'s'),function(){
      ovHits.forEach(function(h){renderHitRow(h,0,false)});
    });
  }

  visibleHits=navHits;
  elBody.innerHTML='<table class="xrt"><thead><tr><th>Object</th><th>Location</th><th>Access</th><th>Operand</th><th>Accessed as</th>'+
    '<th>Context</th>'+(showDiff?'<th>Change</th>':'')+'</tr></thead><tbody>'+rows.join('')+'</tbody></table>';
  curSel=navHits.length?0:-1;
  var hitTrs=elBody.querySelectorAll('tbody tr.xrhit');
  if(hitTrs[0])hitTrs[0].classList.add('sel');
  hitTrs.forEach(function(tr){
    tr.onclick=function(){
      var h=visibleHits[+tr.getAttribute('data-hi')];
      if(h)jumpTo(h);
    };
  });
  elBody.querySelectorAll('tbody tr.xrbr').forEach(function(tr){
    tr.onclick=function(){
      var k=tr.getAttribute('data-br');
      shutBr[k]=!shutBr[k];
      renderTable(data);renderFilters(data);
    };
  });
  elBody.querySelectorAll('tbody tr.xrband').forEach(function(tr){
    tr.onclick=function(){
      var k=tr.getAttribute('data-band');
      shutBand[k]=!shutBand[k];
      renderTable(data);
    };
  });
}

function showData(data,ctx,pushHist){
  curData=data;curCtx=ctx;
  if(pushHist){
    hist=hist.slice(0,hPos+1);hist.push({data:data,ctx:ctx});hPos=hist.length-1;
    pushXrState(hPos);
  }
  bBack.disabled=false;
  bBack.title=hPos>0?'Previous cross-reference (Alt+Left)':'Back to page (Alt+Left or browser Back)';
  bFwd.disabled=hPos>=hist.length-1;
  flt={acc:'all',origins:{},matches:{},state:'all',q:''};
  shutBr={};shutBand={};allBranchKeys=[];
  elTit.textContent=data.display||data.key||ctx.key;
  if(data.addr){elAddr.textContent=data.addr;elAddr.hidden=false}else{elAddr.textContent='';elAddr.hidden=true}
  var d=data.def,meta=[];
  if(d){
    if(d.sec)meta.push(d.sec);
    if(d.type)meta.push(d.type);
    if(d.where&&d.where!=data.addr)meta.push(d.where);
    if(d.comment)meta.push(d.comment);
  }
  elMeta.textContent=meta.join(' \u00b7 ');
  if(d&&d.path){
    bDef.hidden=false;
    bDef.textContent='Declared in '+d.name+(d.objKind?' ['+kindText(d.objKind)+(d.num||'')+']':'');
    bDef.onclick=function(){jumpTo({path:d.path,net:null,line:null,memberKey:d.memberKey,pageKey:d.pageKey})};
  }else{bDef.hidden=true}
  renderTable(data);
  renderFilters(data);
  openOverlay();
}

function goBack(){
  if(inXrHist&&xrDepth>0){
    try{history.back();return}catch(e){}
  }
  if(hPos>0){hPos--;showData(hist[hPos].data,hist[hPos].ctx,false)}
  else{closeVisual(true)}
}

function goFwd(){
  if(hPos>=hist.length-1)return;
  if(inXrHist){
    try{history.forward();return}catch(e){}
  }
  hPos++;showData(hist[hPos].data,hist[hPos].ctx,false);
}

window.addEventListener('popstate',function(e){
  if(ignorePop){ignorePop=false;return}
  var st=e.state;
  if(st&&st.xr&&st.sid===xrSid&&hist[st.pos]){
    inXrHist=true;hPos=st.pos;xrDepth=st.pos+1;
    showData(hist[hPos].data,hist[hPos].ctx,false);
    return;
  }
  inXrHist=false;xrDepth=0;
  if(!ov.hidden)closeVisual(true);
});

function askXref(ctx){
  if(ov.hidden){originY=window.scrollY||0;hist=[];hPos=-1;xrDepth=0}
  if(hasHost){
    openOverlay();
    elTit.textContent=ctx.key;elAddr.hidden=true;elMeta.textContent='';bDef.hidden=true;elFlt.innerHTML='';
    elBody.innerHTML='<div class="xremp">Searching cross-references...</div>';
    var id=++reqSeq;pending={id:id,ctx:ctx};
    window.tiaVsCode.postMessage({type:'tia-xref',id:id,key:ctx.key,blk:ctx.blk,dev:ctx.dev,side:ctx.side});
    return;
  }
  (parts.length?Promise.resolve():loadStore()).then(function(st){
    if(!parts.length&&(!st||!st.entries))return;
    function find(k){return parts.length?partEntry(k):st.entries[k]}
    var ek=(ctx.key[0]=='#'?ctx.blk+'|'+ctx.key:(ctx.dev||'')+'|'+ctx.key);
    var entry=find(ek)||find('|'+ctx.key);
    if(!entry){
      entry={key:ctx.key,display:ctx.key,def:null,hits:[],limits:'No cross-reference entry recorded for this operand.'};
    }
    showData(entry,ctx,true);
  });
}

// For a search over the page (viewer/find.py): the cross-references of an operand, written as in the object of a section,
// and the jump to a place {pageKey, net, line, memberKey}
r.ldiffAsk=function(sec,op){
  var h=xhost(sec),k=normOp(op);
  if(k)askXref({key:k,blk:h.getAttribute('data-xblk')||'',dev:h.getAttribute('data-xdev')||'',side:'a'});
};
r.ldiffJump=jumpTo;

bCls.onclick=closeOverlay;
bBack.onclick=goBack;
bFwd.onclick=goFwd;

// Click delegation on .ldiff for any operand (.xr)
r.addEventListener('click',function(e){
  var xr=e.target&&e.target.closest&&e.target.closest('.xr');
  if(!xr||!r.contains(xr)||ov.contains(xr))return;
  if(String(window.getSelection&&window.getSelection()||''))return;
  var call=xr.getAttribute('data-call');
  if(call){e.preventDefault();e.stopPropagation();jumpTo({path:call,pageKey:hasHost?null:call,net:null,line:null});return}
  var key=xr.getAttribute('data-xr');if(!key)return;
  e.preventDefault();e.stopPropagation();
  var sec=xr.closest('section.blk');
  var host=xhost(sec);
  var blk=host.getAttribute('data-xblk')||'';
  var dev=host.getAttribute('data-xdev')||'';
  var side='a';
  var pane=xr.closest('.pane');
  if(pane&&pane.parentNode&&pane.parentNode.children.length>1&&pane===pane.parentNode.children[0])side='b';
  var td=xr.closest('td.b');if(td)side='b';
  if(host.getAttribute('data-xblk-b')&&side=='b')blk=host.getAttribute('data-xblk-b');
  askXref({key:key,blk:blk,dev:dev,side:side});
});

// Keyboard navigation inside overlay (capture phase so Esc closes Xref before Network Focus!)
document.addEventListener('keydown',function(e){
  if(ov.hidden)return;
  if(e.key=='Escape'){e.preventDefault();e.stopImmediatePropagation();closeOverlay();return}
  if(e.altKey&&e.key=='ArrowLeft'){e.preventDefault();bBack.click();return}
  if(e.altKey&&e.key=='ArrowRight'){e.preventDefault();bFwd.click();return}
  if(e.target&&e.target.tagName=='INPUT')return;
  if(e.key=='/'){var inp=elFlt.querySelector('input');if(inp){e.preventDefault();inp.focus()}return}
  var trs=elBody.querySelectorAll('tbody tr.xrhit');if(!trs.length)return;
  if(e.key=='ArrowDown'||e.key=='ArrowUp'){
    e.preventDefault();
    if(curSel>=0&&trs[curSel])trs[curSel].classList.remove('sel');
    curSel=e.key=='ArrowDown'?Math.min(trs.length-1,curSel+1):Math.max(0,curSel-1);
    trs[curSel].classList.add('sel');trs[curSel].scrollIntoView({block:'nearest'});
  }else if(e.key=='Enter'&&curSel>=0&&visibleHits[curSel]){
    e.preventDefault();jumpTo(visibleHits[curSel]);
  }
},true);

window.addEventListener('beforeprint',function(){closeVisual(false)});

// VS Code extension host messages
window.addEventListener('message',function(e){
  var m=e.data;if(!m||typeof m!='object')return;
  if(m.type=='tia-xref-result'&&pending&&m.id==pending.id){
    var ctx=pending.ctx;pending=null;
    if(m.error){elBody.innerHTML='<div class="xremp">'+esc(m.error)+'</div>';return}
    showData(m.data,ctx,true);
  }else if(m.type=='tia-reveal'){
    var rs=r.querySelector('section.blk'),rh=xhost(rs);
    revealInSection(rs,m.net,m.line,m.member);
    if(m.xref&&m.member&&rh)askXref({key:m.member,blk:rh.getAttribute('data-xblk')||'',dev:rh.getAttribute('data-xdev')||'',side:'a'});
  }
});

// Lazy section hydration (mirrors hmi.js: active .blk.on in rail mode, or all sections in viewer/fragment/flat)
var secs=[].slice.call(r.querySelectorAll('section.blk'));
if(r.querySelector('.rail')&&!r.classList.contains('flat')){
  var obs=new MutationObserver(function(ms){ms.forEach(function(m){
    if(m.target.classList.contains('on'))hydrateSection(m.target);
  })});
  secs.forEach(function(s){
    if(s.classList.contains('on'))hydrateSection(s);
    obs.observe(s,{attributes:true,attributeFilter:['class']});
  });
}else{
  secs.forEach(hydrateSection);
}
})();
"""


PART = 1 << 18              # characters of JSON a part holds: read in some ms on the first click that asks for one


def parts_html(entries):
    """The entries of a large page, (key, entry) in the order of their keys by UTF-16 (xref.program_entries), in packed
    parts: a click unpacks the part that holds its tag, not all of them."""
    out, held, size, first = [], [], 0, None

    def close():
        out.append(packed.pack('{%s}' % ','.join(held), 'xrefpart', **{'from': first}))
    for key, entry in entries:
        text = '%s:%s' % (json.dumps(key, ensure_ascii=False), json.dumps(entry, separators=(',', ':'), ensure_ascii=False))
        if held and size + len(text) > PART:
            close()
            held, size = [], 0
        if not held:
            first = key
        held.append(text)
        size += len(text)
    if held:
        close()
    return ''.join(out)


def data_html(payload):
    """Compact gzip+base64 script element holding pre-resolved cross-reference entries."""
    if not payload:
        return ''
    return '<script type="application/octet-stream" class="xrefdata">%s</script>' % encode_payload(payload)
