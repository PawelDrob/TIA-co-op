"""The search of a whole program's page (view.program_page): beside the objects by the letters of their names, which the
tree finds on its own (rail.js), it finds

  an object      by its number (FB1076, 1076), its block title and its block comment
  a PLC tag      by its name, address, comment, and any tag that shares the memory of an address (%IW10, M3.4)
  a constant     by its name, value, comment
  a member       by its name (Drive.Speed; in a DB PlantDb.Drive.Speed too) and comment
  a network      by its title, and one that names an address and no tag by the memory of that address

each word of what is typed, in any order; the name of the object that holds it counts too ("fill076 speed"). Members and
networks from three letters on: fewer are in nearly every one.

data_html(blocks, tables, index) -> the packed list the page holds (packed.pack), read on the first letter typed
JS     r.ldiffFind for rail.js, which asks it on every search and lookup of the page's tree. A tag, a constant and a
       member open their cross-references by the key the data holds, which name the place it is declared (xref_ui.JS);
       in a page without them the object that holds it. A network opens at its place
CSS    what the tree shows below its objects"""
import json

from TiaChangeReports import iface, packed, plctags, xref, xref_marks

DEPTH = 12                          # structs in structs, as the cross-references go


def _bits(address, type_=None):
    """[area, first bit, bits] of an address, [] of none."""
    a = xref.parse_address(address, type_)
    return [a.area, a.start, a.length] if a else []


def _members(node, db=None, parts=(), row=(), every=frozenset()):
    """[name, data type, comment, key] of every member, a member of a struct as Struct.Member; the key its cross-
    references are asked with, its row's in the interface table (xref_marks), of a DB's member with db its name. row:
    the names of the row above, where a member of an array of struct stands under the first element; every: the
    paths of those first elements, each for every element of its array."""
    for m in node.children.values():
        own, path = parts + (m.name,), row + (m.name,)
        yield ['.'.join(own), iface.tia_type(m.type), m.comment or '', xref_marks.member_key(path, db, every)]
        if len(own) <= DEPTH:
            first = iface.first_element(m)
            under = path + (first,) if first else path
            yield from _members(m, db, own, under, every | {under} if first else every)


def _addresses(index, path):
    """{network: [[operand, area, first bit, bits]]} of the addresses a block names where a tag could stand."""
    out = {}
    for ref in index.blocks[path].refs if index and path in index.blocks else ():
        if ref.tag.scope == 'address' and ref.tag.addr:
            a = ref.tag.addr
            row = [ref.operand_text, a.area, a.start, a.length]
            if row not in out.setdefault(ref.network, []):
                out[ref.network].append(row)
    return out


def _block(blk, path, index):
    held = _addresses(index, path)
    out = {
        'x': [blk.props.get(k) or '' for k in ('S7_BlockTitle', 'S7_BlockComment')],
        'm': list(_members(blk.interface.root, blk.name if blk.kind == 'DATA_BLOCK' else None)),
        'n': [[n.index, n.title or '', *([held[n.index]] if n.index in held else [])]
              for n in blk.networks if n.title or n.index in held],
    }
    if blk.kind == 'DATA_BLOCK':
        out['db'] = blk.name
    elif blk.kind == 'TYPE':
        out['ty'] = '1'
    return out


def _table(tbl):
    """[name, data type, address or value, comment, key] of each tag and constant, a tag's memory after (_bits)."""
    return {
        't': [[e.name, e.type, e.where, e.comment or '', xref_marks.tag_key(e.name), *_bits(e.where, e.type)]
              for e in tbl.entries if e.kind == plctags.TAG],
        'c': [[e.name, e.type, e.where, e.comment or '', xref_marks.tag_key(e.name)]
              for e in tbl.entries if e.kind == plctags.CONSTANT],
    }


def data_html(blocks, tables, index=None):
    """blocks: [(path, Block)], tables: [Table], in the order of the page's sections. index: the program's
    xref.ProjectIndex, for the networks that name an address."""
    rows = [_block(blk, path, index) for path, blk in blocks] + [_table(t) for t in tables]
    held = [{'i': i, **{k: v for k, v in row.items() if v and any(v)}} for i, row in enumerate(rows)]
    return packed.pack(json.dumps(held, separators=(',', ':'), ensure_ascii=False), 'finds')


CSS = """
.ldiff .tree a.hit{flex-wrap:wrap}
.ldiff .tree a.hit .nm,.ldiff .tree a.hit .pt{max-width:100%}
.ldiff .tree a.hit .pt{flex:1 0 100%;box-sizing:border-box;margin-top:-2px;color:var(--muted);font-size:11px;overflow:hidden;
  text-overflow:ellipsis}
.ldiff .tree li.more{padding:1px 8px 1px 14px;color:var(--muted);font-size:11.5px}
"""

JS = r"""
(function(){var r=document.currentScript&&document.currentScript.closest('.ldiff'),data=r&&r.querySelector('script.finds');
if(!data||!r.querySelector('.rail')||r.classList.contains('flat'))return;
var SHOWN=50,EACH=33,FEW=3,GROUPS=['Tags','User constants','Members','Networks'],MEMBERS=2,NETWORKS=3,
 SIZE={x:1,b:8,w:16,d:32,l:64},AREA={e:'I',a:'Q',z:'C'},
 tree=r.querySelector('.rail .tree'),box=r.querySelector('.rail .rs input'),objs=null,rows=null,lists=null;
function join(a){return a.filter(String).join(' \u00b7 ')}
function load(){if(rows)return;var by=[],secs=r.querySelectorAll('section.blk');
 objs=[].map.call(tree.querySelectorAll('a.obj'),function(a){var k=a.querySelector('.k').textContent,i=+a.getAttribute('data-i'),
   n=/\[(?:[^\]]* )?([A-Z]+)(\d+)\]/.exec(k),o={a:a,sec:secs[i],name:a.querySelector('.nm').textContent,k:k,rest:''};
  o.low=o.name.toLowerCase();o.no=n?[(n[1]+n[2]).toLowerCase(),n[2]]:[];return by[i]=o});
 rows=[];
 JSON.parse(r.ldiffUnpack(data)).forEach(function(d){var o=by[d.i];if(!o)return;
  var at=o.name+' '+o.k;o.rest=o.no.slice(0,1).concat(d.x||[]).join('\n').toLowerCase();
  function add(g,name,rest,k,pt,more){var x={g:g,o:o,name:name,low:name.toLowerCase(),rest:rest.join('\n').toLowerCase(),k:k,pt:pt};
   for(var p in more)x[p]=more[p];rows.push(x)}
  (d.t||[]).forEach(function(t){add(0,t[0],[t[2],t[3]],join([t[2],t[1]]),join([t[3],o.name]),{key:t[4],mem:t.slice(5)})});
  (d.c||[]).forEach(function(c){add(1,c[0],[c[2],c[3]],join([c[2],c[1]]),join([c[3],o.name]),{key:c[4]})});
  (d.m||[]).forEach(function(m){
   add(MEMBERS,m[0],[m[2]],m[1],join([m[2],at]),
    d.db?{key:m[3],full:(d.db+'.'+m[0]).toLowerCase()}:d.ty?{row:m[3]}:{key:m[3]})});
  (d.n||[]).forEach(function(n){if(n[1])add(NETWORKS,n[1],[],'Network '+n[0],at,{net:n[0]});
   (n[2]||[]).forEach(function(a){add(NETWORKS,a[0],[],'Network '+n[0],join([at,n[1]]),{net:n[0],mem:a.slice(1)})})})})}
// The words typed, without what an operand's text has around its names: #Drive.Speed, "PlantDb".Speed
function words(t){return t.toLowerCase().replace(/["#]/g,'').split(/\s+/).filter(String)}
// The memory an address names, as xref.parse_address reads it: [area, first bit, bits], null for no address
function memory(t){var m=/^%?([iqmea])(?:([xbwdl])(\d+)(?:\.(\d+))?|(\d+)\.(\d+))(?::p)?$/.exec(t);
 function area(c){return AREA[c]||c.toUpperCase()}
 if(m)return m[5]?[area(m[1]),m[5]*8+ +m[6],1]:[area(m[1]),m[3]*8+ +(m[4]||0),SIZE[m[2]]];
 if(m=/^%?([tcz])(\d+)$/.exec(t))return [area(m[1]),+m[2],1];
 m=/^%?db(\d+)\.db([xbwd])(\d+)(?:\.(\d+))?$/.exec(t);return m?['DB'+ +m[1],m[3]*8+ +(m[4]||0),SIZE[m[2]]]:null}
// How well a thing holds the words, the best lowest, null where it lacks one: 0 its whole name or number, 1 the start of
// its name, 2 a part of its name that starts a word, 3 any part, 4 in its other texts. The name of the object it is in
// counts for a word (4), not for all of them. 5 is left for letters of an object's name in order (rail.js)
function grade(x,w,start){var all=w.join(' ');
 if(x.no&&x.no.indexOf(all)>=0)return 0;
 if(w.every(function(t){return x.low.indexOf(t)>=0}))return x.low==all?0:x.low.indexOf(all)==0?1:start.test(x.low)?2:3;
 if(x.full&&all.length>x.o.low.length&&x.full.indexOf(all)==0)return 1;
 var own=0;return w.every(function(t){var held=x.low.indexOf(t)>=0||x.rest.indexOf(t)>=0;own+=held;
  return held||x.o&&x.o.low.indexOf(t)>=0})&&own?4:null}
function starts(w){return new RegExp('(?:^|[^\\p{L}])'+w[0].replace(/[\\^$.*+?()[\]{}|\/]/g,'\\$&'),'u')}
// Where the words stand in a name, for its marks
function marks(low,w){var on=[],at=[];w.forEach(function(t){var j=low.indexOf(t);for(var k=0;j>=0&&k<t.length;k++)on[j+k]=1});
 for(var k=0;k<low.length;k++)if(on[k])at.push(k);return at}
// The tags, constants, members and networks found, the best first, each [grade, row]. What shares the memory of an
// address comes before all else, in the order of its bits: a tag of the same memory, those that overlap it, then the
// networks that name such memory
function found(text){load();var w=words(text),m=w.length==1?memory(w[0]):null,out=[];if(!w.length)return out;var start=starts(w);
 var few=!w.some(function(t){return t.length>=FEW});
 rows.forEach(function(x){var a=x.mem,g=m&&a&&a[0]==m[0]&&a[1]<m[1]+m[2]&&m[1]<a[1]+a[2]?
   (x.g==NETWORKS?-2:-4)+(a[1]==m[1]&&a[2]==m[2]?0:1):few&&x.g>=MEMBERS?null:grade(x,w,start);
  if(g!==null)out.push([g,x])});
 return out.sort(function(p,q){var x=p[1],y=q[1];return p[0]-q[0]||x.g-y.g||(p[0]<0?x.mem[1]-y.mem[1]:0)||
  x.name.length-y.name.length||(x.low<y.low?-1:x.low>y.low?1:0)})}
function open(x){
 if(x.key&&r.ldiffAsk){r.ldiffAsk(x.o.sec,x.key);return}
 if(r.ldiffJump){r.ldiffJump({pageKey:x.o.a.getAttribute('data-key'),net:x.net,memberKey:x.row});return}
 location.hash=x.o.a.getAttribute('href');
 if(x.net)setTimeout(function(){[].some.call(x.o.sec.querySelectorAll('.nw'),function(n){var no=n.querySelector('.nwt .no');
  if(!no||no.textContent.replace(/\D/g,'')!=x.net)return false;n.classList.remove('fold');n.scrollIntoView({block:'center'});return true})},20)}
// By their first value, those alike as they were
function inOrder(a){return a.map(function(x,n){return [x,n]}).sort(function(x,y){return x[0][0]-y[0][0]||x[1]-y[1]})
 .map(function(x){return x[0]})}
function item(html,cls){var li=document.createElement('li');li.className=cls||'';li.innerHTML=html;return li}
r.ldiffFind={name:'Find an object, tag, address, comment, member or network',
 none:function(text){var w=words(text);return w.length==1&&memory(w[0])&&!r.ldiffAsk?'No tag found. A network that names an '+
  'address without a tag is not looked for: this page was made without cross-references':'Nothing found'},
 // The objects found, as rail.js's rank gives them ([.., .., number, link, marks]), each with its grade at 7: of those
 // alike the ones it ranked in its order, then the shorter name first
 objects:function(text,ranked){load();var w=words(text),by=[],start=w.length&&starts(w);if(!w.length)return ranked;
  ranked.forEach(function(h,n){by[h[2]]=[h,n]});
  return objs.map(function(o,k){var h=by[k],g=grade(o,w,start);if(!h&&g===null)return null;
   return {h:[0,0,k,o.a,h?h[0][4]:marks(o.low,w),null,null,g===null?5:g],n:h?h[1]:objs.length*(1+o.name.length)+k}}).filter(Boolean)
   .sort(function(x,y){return x.h[7]-y.h[7]||x.n-y.n}).map(function(x){return x.h})},
 // All found, for the lookup window, whose rows take a text of their own (5) and what stands beside it (6). It shows the
 // first 100: past EACH of a kind the others go first, or the tags of a large plant would hide what else there is
 rows:function(text,ranked){var w=words(text),n=[],out=r.ldiffFind.objects(text,ranked).map(function(h){return [h[7],h,4]});
  found(text).forEach(function(f){var x=f[1];
   out.push([f[0],[0,0,-1,{run:function(){open(x)}},marks(x.low,w),x.name,['net',x.k,x.pt]],x.g])});
  out=inOrder(out);out.forEach(function(x){n[x[2]]=(n[x[2]]||0)+1;x[0]=n[x[2]]>EACH?1:0});
  return inOrder(out).map(function(x){return x[1]})},
 // Those that are no objects, in lists of their own in the tree, and all links in the order of how well they fit
 lists:function(text,links,ranked){var w=words(text),got=w.length?found(text):[],best=[],n=[],w0=ranked.length?ranked[0][7]:9;
  if(!lists)lists=GROUPS.map(function(name){var li=item('<span class="fn"><span class="nm">'+name+'</span><span class="n"></span></span><ul></ul>','fd');
   li.hidden=true;tree.appendChild(li);return li});
  lists.forEach(function(li,g){li.lastChild.textContent='';n[g]=0});r.querySelector('.rail .nf').textContent=r.ldiffFind.none(text);
  got.forEach(function(f){var x=f[1],g=x.g,li;if(n[g]++>=SHOWN)return;if(n[g]==1)lists[g].style.order=f[0]<w0?-1:1000;
   li=item('<a class="obj hit"><span class="nm">'+ldiffFuzzy.marked(x.name,marks(x.low,w))+'</span><span class="k">'+
    ldiffFuzzy.esc(x.k)+'</span><span class="pt">'+ldiffFuzzy.esc(x.pt)+'</span></a>');
   var a=li.firstChild;a.href=x.o.a.getAttribute('href');a.title=join([x.name,x.k,x.pt]);a.run=function(){open(x)};
   a.onclick=function(e){if(e.ctrlKey||e.metaKey||e.shiftKey)return;e.preventDefault();open(x)};
   lists[g].lastChild.appendChild(li);best.push([f[0],a])});
  lists.forEach(function(li,g){li.hidden=!n[g];li.querySelector('.n').textContent=n[g];
   if(n[g]>SHOWN)li.lastChild.appendChild(item(n[g]-SHOWN+' more: type more letters','more'))});
  return inOrder(links.map(function(a,k){return [ranked[k][7],a]}).concat(best)).map(function(x){return x[1]})}};
box.placeholder='Search names, addresses, comments';
box.title='The name, number, title or comment of an object, a tag, a member or a network, an address (%M3.4), or letters of '+
 'an object\'s name in order (prfd finds PrepareFillData). Enter opens, Esc clears. Ctrl+K or / opens this search over the page, ? lists every key'})();
"""
