# Regenerates brand assets. From the repo root:
#   npm i @fontsource/rethink-sans && pip install cairosvg fonttools pillow && python3 brand/generate.py
import io, json
from fontTools.ttLib import TTFont
from fontTools.pens.svgPathPen import SVGPathPen
import cairosvg
from PIL import Image
F='node_modules/@fontsource/rethink-sans/files/rethink-sans-latin-%d-normal.woff'
fonts={w:TTFont(F%w) for w in (400,700,800)}
def text(s,x,y,size,w=800,track=-0.02):
    f=fonts[w];gs=f.getGlyphSet();cm=f.getBestCmap();k=size/f['head'].unitsPerEm;out=[]
    for ch in s:
        g=cm[ord(ch)];p=SVGPathPen(gs);gs[g].draw(p)
        if p.getCommands(): out.append(f'<path transform="translate({x:.2f} {y}) scale({k:.5f} {-k:.5f})" d="{p.getCommands()}"/>')
        x+=gs[g].width*k+track*size
    return ''.join(out),x
BG,FG,AC,ACS='#0d1117','#c9d1d9','#34d399','#059669'
def mark(fg,ac,fill='none'):
    # soundwave that ends in the brand full stop
    bars=[(120,60),(176,150),(232,232),(288,108)]
    b=''.join(f'<line x1="{x}" y1="{256-h/2}" x2="{x}" y2="{256+h/2}"/>' for x,h in bars)
    return (f'<rect x="28" y="28" width="456" height="456" rx="96" fill="{fill}" stroke="{fg}" stroke-width="28"/>'
            f'<g stroke="{fg}" stroke-width="30" stroke-linecap="round">{b}</g><circle cx="374" cy="326" r="42" fill="{ac}"/>')
def svg(w,h,body): return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">{body}</svg>'
def save(name,s,png=None):
    open(f'brand/{name}.svg','w').write(s)
    if png: cairosvg.svg2png(bytestring=s.encode(),write_to=f'brand/{png}.png',output_width=None)
for n,fg,ac in (('dark',FG,AC),('light',BG,ACS)):
    save(f'mark-{n}',svg(512,512,mark(fg,ac)),f'mark-{n}')
    t,x=text('lectern',220,132,124)
    save(f'wordmark-{n}',svg(int(x+56),200,f'<g transform="translate(20 20) scale(0.3125)">{mark(fg,ac)}</g><g fill="{fg}">{t}</g><circle cx="{x+20:.1f}" cy="119" r="13" fill="{ac}"/>'),f'wordmark-{n}')
save('icon',svg(512,512,mark(FG,AC,BG)))
fav=svg(512,512,f'<rect width="512" height="512" rx="112" fill="{BG}"/><g stroke="{FG}" stroke-width="44" stroke-linecap="round"><line x1="96" y1="216" x2="96" y2="296"/><line x1="180" y1="160" x2="180" y2="352"/><line x1="264" y1="108" x2="264" y2="404"/></g><circle cx="390" cy="344" r="60" fill="{AC}"/>')
save('favicon',fav)
def png(s,n): return Image.open(io.BytesIO(cairosvg.svg2png(bytestring=s.encode(),output_width=n,output_height=n))).convert('RGBA')
png(open('brand/icon.svg').read(),512).save('brand/icon-512.png')
png(fav,180).save('brand/apple-touch-icon.png')
png(fav,48).save('brand/favicon.ico',sizes=[(16,16),(32,32),(48,48)])
t,x=text('lectern',330,306,120)
tag,_=text('it listens, so you can think.',334,368,38,700,-0.01)
dom,dx=text('jgkd.dev',968,570,30,800)
og=svg(1200,630,f'<defs><pattern id="g" width="32" height="32" patternUnits="userSpaceOnUse"><circle cx="1.5" cy="1.5" r="1.5" fill="{FG}" fill-opacity="0.09"/></pattern><radialGradient id="a" cx="12%" cy="88%" r="60%"><stop offset="0" stop-color="{AC}" stop-opacity="0.22"/><stop offset="1" stop-color="{AC}" stop-opacity="0"/></radialGradient><radialGradient id="b" cx="92%" cy="6%" r="45%"><stop offset="0" stop-color="#3b82f6" stop-opacity="0.12"/><stop offset="1" stop-color="#3b82f6" stop-opacity="0"/></radialGradient></defs>'
 +''.join(f'<rect width="1200" height="630" fill="{c}"/>' for c in (BG,'url(#g)','url(#a)','url(#b)'))
 +f'<g transform="translate(90 185) scale(0.3906)">{mark(FG,AC,BG)}</g><g fill="{FG}">{t}</g><circle cx="{x+20:.1f}" cy="293" r="13" fill="{AC}"/><g fill="{FG}" fill-opacity="0.6">{tag}</g><g fill="{FG}" fill-opacity="0.35">{dom}</g><circle cx="{dx+10:.1f}" cy="566" r="4.5" fill="{AC}"/>')
save('og-image',og,'og-image')
