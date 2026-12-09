# Round 7: Fable's voice-and-brain icons, refined. The bars stop at the
# brain's own outline instead of a circle. Original brain drawing (side view).
from PIL import Image, ImageDraw, ImageFilter, ImageChops, ImageFont
import math
S=1024; N=S*3; C=N/2
OUT='/Users/shah/Desktop/Oris/Design/icons/round7/'
W=(255,255,255); INK=(18,17,24); V=(150,104,255); VD=(96,52,232); VL=(206,188,255)

def M(fn):
    m=Image.new('L',(N,N),0); fn(ImageDraw.Draw(m)); return m
def lowblur(m,r):
    s=4; return m.resize((N//s,N//s),Image.BILINEAR).filter(ImageFilter.GaussianBlur(r/s)).resize((N,N),Image.BICUBIC)
def smooth(m,r): return lowblur(m,r).point(lambda v:255 if v>127 else 0).filter(ImageFilter.GaussianBlur(1.6))
def grow(m,px): return lowblur(m,px).point(lambda v:255 if v>30 else 0).filter(ImageFilter.GaussianBlur(1.6))
def shrink(m,px): return lowblur(m,px*0.8).point(lambda v:255 if v>247 else 0).filter(ImageFilter.GaussianBlur(1.6))
def vgrad(c0,c1,y0=0,y1=1):
    g=Image.linear_gradient('L').resize((N,N)); lo,hi=int(255*y0),int(255*y1)
    g=g.point(lambda v:max(0,min(255,int((v-lo)*255/max(1,hi-lo)))))
    return Image.composite(Image.new('RGB',(N,N),c1),Image.new('RGB',(N,N),c0),g)
def diag(c0,c1):
    base=Image.linear_gradient('L').resize((N*2,N*2)).rotate(-35,resample=Image.BICUBIC).crop((N//2,N//2,N//2+N,N//2+N))
    lo,hi=base.getextrema(); base=base.point(lambda v:int((v-lo)*255/max(1,hi-lo)))
    return Image.composite(Image.new('RGB',(N,N),c1),Image.new('RGB',(N,N),c0),base)
def paint(img,src,mask,alpha=255):
    if alpha<255: mask=mask.point(lambda v:v*alpha//255)
    if isinstance(src,tuple): src=Image.new('RGB',(N,N),src)
    img.paste(src,(0,0),mask)
def glow(img,center,radius,color,alpha):
    m=M(lambda d:d.ellipse([center[0]-radius,center[1]-radius,center[0]+radius,center[1]+radius],fill=255))
    paint(img,color,lowblur(m,radius*0.6),alpha)
def finish(im,name):
    im=im.convert('RGB').resize((S,S),Image.LANCZOS); im.save(OUT+name+'-square.png')
    m=Image.new('L',(S*2,S*2),0); ImageDraw.Draw(m).rounded_rectangle([0,0,S*2-1,S*2-1],radius=int(S*2*0.225),fill=255); m=m.resize((S,S),Image.LANCZOS)
    out=Image.new('RGBA',(S,S),(0,0,0,0)); out.paste(im,(0,0),m); out.save(OUT+name+'.png'); return out
def stamp(d,pts,w):
    for x,y in pts: d.ellipse([x-w/2,y-w/2,x+w/2,y+w/2],fill=255)
def bez(p0,p1,p2,p3,n=200):
    return [((1-t)**3*p0[0]+3*(1-t)**2*t*p1[0]+3*(1-t)*t*t*p2[0]+t**3*p3[0],
             (1-t)**3*p0[1]+3*(1-t)**2*t*p1[1]+3*(1-t)*t*t*p2[1]+t**3*p3[1]) for t in [i/n for i in range(n+1)]]

# An original brain, seen from the side: frontal, parietal, occipital and
# temporal lobes, cerebellum and stem, with bold folds cut through.
def brain(cx,cy,size):
    # Round lobes like a cloud along the top and front, a calmer underside,
    # the cerebellum tucked behind, a short stem. Folds start in the valleys.
    u=lambda x,y:(cx+(x-0.5)*size, cy+(y-0.45)*size)
    def body(d):
        def e(x,y,rx,ry=None):
            ry=ry or rx; px,py=u(x,y); d.ellipse([px-rx*size,py-ry*size,px+rx*size,py+ry*size],fill=255)
        for x,y,r in [(0.20,0.44,0.125),(0.29,0.29,0.135),(0.45,0.21,0.145),(0.62,0.22,0.14),(0.76,0.32,0.13),(0.81,0.47,0.115)]:
            e(x,y,r)
        e(0.50,0.44,0.31,0.19)
        e(0.36,0.57,0.17,0.105); e(0.58,0.57,0.16,0.10)
        e(0.74,0.62,0.105,0.072)
    shape=smooth(M(body),size*0.008)
    w=size*0.046
    def folds(d):
        for p in [
            bez(u(0.17,0.33),u(0.27,0.30),u(0.33,0.35),u(0.33,0.43)),   # frontal fold, from the front valley
            bez(u(0.54,0.08),u(0.53,0.19),u(0.57,0.27),u(0.51,0.38)),   # central sulcus
            bez(u(0.91,0.39),u(0.81,0.37),u(0.75,0.29),u(0.68,0.33)),   # occipital fold, from the back
            bez(u(0.08,0.53),u(0.22,0.50),u(0.34,0.53),u(0.48,0.48)),   # lateral fissure
            bez(u(0.90,0.55),u(0.80,0.56),u(0.72,0.54),u(0.64,0.58)),   # cerebellum set apart
        ]: stamp(d,p,w)
    return shape, ImageChops.subtract(shape,M(folds))

def bars_mask(cx,cy,R,n,wf,brain_keepout):
    w=N*wf; gap=(2*R-w)/(n-1); m=Image.new('L',(N,N),0); d=ImageDraw.Draw(m); xs=[]
    for i in range(n):
        x=cx-R+w/2+i*gap; dx=x-cx; h=max(math.sqrt(max(0,R*R-dx*dx)),w*0.9)
        d.rounded_rectangle([x-w/2,cy-h,x+w/2,cy+h],radius=w/2,fill=255); xs.append((x,h))
    # The bars stop short of the brain; rounded ends where they break.
    cut=ImageChops.subtract(m,brain_keepout)
    ends=Image.new('L',(N,N),0)
    return cut, xs, w

def render_waveform(name,light):
    bg=diag((250,250,253),(214,214,228)) if light else diag((30,28,40),(6,6,10))
    im=bg.copy()
    cx,cy=C,C
    glow(im,(cx,cy),N*0.36,(150,104,255) if not light else (190,170,255),90 if not light else 70)
    full,brainm=brain(cx,cy+N*0.02,N*0.50)
    keep=grow(full,N*0.020)
    bm,xs,w=bars_mask(cx,cy,N*0.40,16,0.034,keep)
    left=ImageChops.multiply(bm,M(lambda d:d.rectangle([0,0,cx,N],fill=255)))
    right=ImageChops.subtract(bm,left)
    if light:
        paint(im,vgrad((44,42,56),(14,13,20)),left); paint(im,vgrad((176,140,255),(110,64,240)),right)
    else:
        paint(im,vgrad((255,255,255),(196,194,214)),left); paint(im,vgrad((186,152,255),(110,64,240)),right)
    # Tiny detail: a lit cap at the top of every bar.
    for x,h in xs:
        cap=M(lambda d:d.ellipse([x-w*0.16,cy-h+w*0.18,x+w*0.16,cy-h+w*0.50],fill=255))
        paint(im,W,ImageChops.multiply(cap,bm),140 if not light else 90)
    # Brain: violet glass with depth.
    paint(im,vgrad((214,196,255),(112,66,242),0.30,0.72),brainm)
    spec=ImageChops.multiply(lowblur(M(lambda d:d.ellipse([cx-N*0.20,cy-N*0.21,cx+N*0.05,cy-N*0.06],fill=255)),N*0.03),brainm)
    paint(im,W,spec,120)
    rim=ImageChops.subtract(full,shrink(full,N*0.005))
    paint(im,W,ImageChops.multiply(rim,vgrad((255,255,255),(0,0,0),0.25,0.62).convert('L')),200)
    return finish(im,name)

def render_radiant(name):
    im=diag((30,28,40),(6,6,10)); cx,cy=C,C
    glow(im,(cx,cy),N*0.30,(150,104,255),80)
    full,brainm=brain(cx,cy+N*0.02,N*0.40)
    keep=grow(full,N*0.016)
    # Rays start where the brain ends, and rise and fall like a voice.
    rays=Image.new('L',(N,N),0); d=ImageDraw.Draw(rays); n=52; w=N*0.019
    kp=keep.load()
    for i in range(n):
        a=2*math.pi*i/n-math.pi/2
        r=N*0.05
        while r<N*0.45:
            x=int(cx+r*math.cos(a)); y=int(cy+r*math.sin(a))
            if 0<=x<N and 0<=y<N and kp[x,y]>0: r+=N*0.004
            else: break
        start=r
        level=0.35+0.65*abs(math.sin(i*0.61))*abs(math.cos(i*0.23+0.7))
        length=N*(0.035+0.10*level)
        end=min(start+length,N*0.44)
        stamp(d,[(cx+t*math.cos(a),cy+t*math.sin(a)) for t in [start+(end-start)*k/40 for k in range(41)]],w)
    left=ImageChops.multiply(rays,M(lambda d:d.rectangle([0,0,cx,N],fill=255))); right=ImageChops.subtract(rays,left)
    paint(im,vgrad((255,255,255),(200,198,218)),left); paint(im,vgrad((190,156,255),(112,66,240)),right)
    paint(im,vgrad((255,255,255),(214,210,232),0.3,0.72),brainm)
    spec=ImageChops.multiply(lowblur(M(lambda d:d.ellipse([cx-N*0.16,cy-N*0.17,cx+N*0.04,cy-N*0.05],fill=255)),N*0.025),brainm); paint(im,W,spec,140)
    return finish(im,name)

icons=[('Voice, dark',render_waveform('1-voice-dark',False)),('Radiant',render_radiant('2-radiant')),('Voice, light',render_waveform('3-voice-light',True))]
font=ImageFont.truetype('/System/Library/Fonts/HelveticaNeue.ttc',34,index=1)
big=400; pad=80; sw=pad+len(icons)*(big+pad); sh=big+250
sheet=Image.new('RGB',(sw,sh),(240,240,244)); sd=ImageDraw.Draw(sheet)
for i,(nm,ic) in enumerate(icons):
    x=pad+i*(big+pad); b=ic.resize((big,big),Image.LANCZOS); sheet.paste(b,(x,50),b)
    sm=ic.resize((60,60),Image.LANCZOS); sheet.paste(sm,(x+big//2-30,50+big+80),sm)
    t=f'{i+1}  {nm}'; tw=sd.textlength(t,font=font); sd.text((x+(big-tw)/2,50+big+22),t,fill=(20,20,24),font=font)
sheet.save('/Users/shah/Desktop/Oris/Design/icons/options-7.png'); print('done')
