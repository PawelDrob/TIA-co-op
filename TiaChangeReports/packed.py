"""What a page of a whole program keeps packed until it is shown: each object's drawing, and its data in parts. A program
of 1,500 objects is 30 MB of drawings, of which a person looks at one at a time.

pack(text, kind, **attrs) -> a <script> element of class kind that holds text, for JS to unpack: raw deflate (RFC 1951)
in base64, the length of its UTF-8 in data-n. No browser runs it, as its type names no script.

JS, first in the page's script, gives the report's root:
  r.ldiffUnpack(element)   the text of a packed element. Its own inflate, as the browser's (DecompressionStream) answers
                           later, and a page about to print waits for nobody (beforeprint)
  r.ldiffFill(section)     the drawing of an object put into its section, and set up as the page's other scripts ask
                           (ldiffSetUp, page.JS); nothing where it is there already. rail.js calls it for the object it
                           shows. Every object is filled for print and in ?all, which show them all
What does not unpack is said in place of the drawing."""
import base64
import zlib
from html import escape

LEVEL = 6
CLASS = 'pk'                # an object's drawing


def pack(text, kind=CLASS, **attrs):
    raw = text.encode('utf-8')
    c = zlib.compressobj(LEVEL, zlib.DEFLATED, -zlib.MAX_WBITS)
    more = ''.join(' data-%s="%s"' % (k.replace('_', '-'), escape(v, True)) for k, v in attrs.items())
    return '<script type="application/octet-stream" class="%s" data-n="%d"%s>%s</script>' % (
        kind, len(raw), more, base64.b64encode(c.compress(raw) + c.flush()).decode('ascii'))


JS = r"""
var ldiffInflate=(function(){
var LEN=[3,4,5,6,7,8,9,10,11,13,15,17,19,23,27,31,35,43,51,59,67,83,99,115,131,163,195,227,258],
 LENX=[0,0,0,0,0,0,0,0,1,1,1,1,2,2,2,2,3,3,3,3,4,4,4,4,5,5,5,5,0],
 DIST=[1,2,3,4,5,7,9,13,17,25,33,49,65,97,129,193,257,385,513,769,1025,1537,2049,3073,4097,6145,8193,12289,16385,24577],
 DISTX=[0,0,0,0,1,1,2,2,3,3,4,4,5,5,6,6,7,7,8,8,9,9,10,10,11,11,12,12,13,13],
 ORDER=[16,17,18,0,8,7,9,6,10,5,11,4,12,3,13,2,14,1,15],fixed;
// A code of these lengths: [its longest, the symbol and the length of its code (symbol*16+length) by the next bits]
function code(lens){var max=1,n=[],next=[0],i,j,c,k,at;for(i=0;i<16;i++)n[i]=0;
 for(i=0;i<lens.length;i++){n[lens[i]]++;if(lens[i]>max)max=lens[i]}n[0]=0;
 for(i=1,c=0;i<=max;i++)next[i]=c=(c+n[i-1])<<1;
 var by=new Uint16Array(1<<max);
 for(i=0;i<lens.length;i++){if(!(k=lens[i]))continue;c=next[k]++;for(at=0,j=0;j<k;j++){at=at<<1|c&1;c>>=1}
  for(;at<1<<max;at+=1<<k)by[at]=i<<4|k}
 return [max,by]}
function same(n,v){for(var a=[];n--;)a.push(v);return a}
// The bytes of a raw deflate stream (s, a character a byte) that gives n of them; throws where it does not
return function(s,n){var out=new Uint8Array(n),o=0,p=0,hold=0,have=0,last;
 // A code is looked up by as many bits as the longest has, so up to two bytes past the end are asked for
 function need(k){while(have<k){if(p>s.length+2)throw new Error('too short');hold|=(p<s.length?s.charCodeAt(p):0)<<have;p++;have+=8}}
 function bits(k){if(!k)return 0;need(k);var v=hold&(1<<k)-1;hold>>>=k;have-=k;return v}
 function symbol(t){need(t[0]);var e=t[1][hold&(1<<t[0])-1];if(!e)throw new Error('no such code');hold>>>=e&15;have-=e&15;return e>>4}
 do{last=bits(1);var kind=bits(2),lit,dist,i,k,v,from;
  if(kind==0){p-=have>>3;hold=have=0;k=s.charCodeAt(p)|s.charCodeAt(p+1)<<8;p+=4;
   if(p+k>s.length)throw new Error('too short');if(o+k>n)throw new Error('too long');
   for(;k--;p++)out[o++]=s.charCodeAt(p);continue}
  if(kind==1){if(!fixed)fixed=[code(same(144,8).concat(same(112,9),same(24,7),same(8,8))),code(same(30,5))];lit=fixed[0];dist=fixed[1]}
  else if(kind==2){var nl=bits(5)+257,nd=bits(5)+1,nc=bits(4)+4,cl=same(19,0),lens=[];
   for(i=0;i<nc;i++)cl[ORDER[i]]=bits(3);cl=code(cl);
   while(lens.length<nl+nd){v=symbol(cl);if(v<16){lens.push(v);continue}
    k=v==16?3+bits(2):v==17?3+bits(3):11+bits(7);v=v==16?lens[lens.length-1]:0;while(k--)lens.push(v)}
   lit=code(lens.slice(0,nl));dist=code(lens.slice(nl))}
  else throw new Error('no such block');
  while((v=symbol(lit))!=256){if(v<256){if(o>=n)throw new Error('too long');out[o++]=v;continue}
   k=LEN[v-=257]+bits(LENX[v]);v=symbol(dist);from=o-DIST[v]-bits(DISTX[v]);if(from<0||o+k>n)throw new Error('too long');
   while(k--)out[o++]=out[from++]}
 }while(!last);
 if(o!=n||p-(have>>3)>s.length)throw new Error('too short');return out}})();
(function(){var r=document.currentScript&&document.currentScript.closest('.ldiff');if(!r)return;
r.ldiffUnpack=function(e){return new TextDecoder().decode(ldiffInflate(atob(e.textContent),+e.getAttribute('data-n')))};
r.ldiffFill=function(s){var e=s.querySelector(':scope>script.pk'),h,d;if(!e)return;
 try{h=r.ldiffUnpack(e);e.insertAdjacentHTML('afterend',h)}
 catch(x){d=document.createElement('div');d.className='empty';
  d.textContent='This object could not be unpacked: '+x.message+'. The file may be damaged.';e.after(d)}
 e.remove();(r.ldiffSet||[]).forEach(function(f){f(s)})};
function every(){[].forEach.call(r.querySelectorAll('section.blk'),r.ldiffFill)}
if(r.classList.contains('flat'))every();else window.addEventListener('beforeprint',every)})();
"""
