# Pearl family, round 6: a bold, top-down brain that is also a microphone.
from PIL import Image, ImageDraw, ImageFilter, ImageChops, ImageFont
import math
S=1024; N=S*3; C=N/2
OUT='/Users/shah/Desktop/Oris/Design/icons/round6/'
INK=(17,17,24); V=(138,88,255); VD=(96,52,232); VL=(212,196,255); W=(255,255,255)

def lin(c0,c1,angle=-35):
    base=Image.linear_gradient('L').resize((N*2,N*2)).rotate(angle,resample=Image.BICUBIC).crop((N//2,N//2,N//2+N,N//2+N))
    lo,hi=base.getextrema(); base=base.point(lambda v:int((v-lo)*255/max(1,hi-lo)))
    return Image.composite(Image.new('RGB',(N,N),c1),Image.new('RGB',(N,N),c0),base)
def vgrad(c0,c1):
    g=Image.linear_gradient('L').resize((N,N)); return Image.composite(Image.new('RGB',(N,N),c1),Image.new('RGB',(N,N),c0),g)
def M(fn):
    m=Image.new('L',(N,N),0); fn(ImageDraw.Draw(m)); return m
def smooth(m,r): return m.filter(ImageFilter.GaussianBlur(r)).point(lambda v:255 if v>127 else 0).filter(ImageFilter.GaussianBlur(1.5))
def blur(m,r):
    s=4; return m.resize((N//s,N//s),Image.BILINEAR).filter(ImageFilter.GaussianBlur(r/s)).resize((N,N),Image.BICUBIC)
def paint(img,src,mask,alpha=255):
    if alpha<255: mask=mask.point(lambda v:v*alpha//255)
    if isinstance(src,tuple): src=Image.new('RGB',(N,N),src)
    img.paste(src,(0,0),mask)
def erode(m,px):
    # Shrink a mask by px: blur at low resolution, keep only the solid core.
    s=4; b=m.resize((N//s,N//s),Image.BILINEAR).filter(ImageFilter.GaussianBlur(px/s*0.75)).resize((N,N),Image.BICUBIC)
    return b.point(lambda v:255 if v>245 else 0).filter(ImageFilter.GaussianBlur(1.5))
def stroke_path(d,pts,w):
    for x,y in pts: d.ellipse([x-w/2,y-w/2,x+w/2,y+w/2],fill=255)
def bez(p0,p1,p2,p3,n=160):
    out=[]
    for i in range(n+1):
        t=i/n; a=(1-t)**3; b=3*(1-t)**2*t; c=3*(1-t)*t*t; e=t**3
        out.append((a*p0[0]+b*p1[0]+c*p2[0]+e*p3[0], a*p0[1]+b*p1[1]+c*p2[1]+e*p3[1]))
    return out
def finish(im,name):
    im=im.convert('RGB').resize((S,S),Image.LANCZOS); im.save(OUT+name+'-square.png')
    m=Image.new('L',(S*2,S*2),0); ImageDraw.Draw(m).rounded_rectangle([0,0,S*2-1,S*2-1],radius=int(S*2*0.225),fill=255); m=m.resize((S,S),Image.LANCZOS)
    out=Image.new('RGBA',(S,S),(0,0,0,0)); out.paste(im,(0,0),m); out.save(OUT+name+'.png'); return out

# Geometry shared by all four: the brain sits high, the stand below.
cx, cy = C, N*0.415
hw, hh = N*0.188, N*0.236      # half width / height of the brain
gap = N*0.016                  # the fissure between hemispheres

def brain_outline():
    # Few, bold lobes: a brain read from across the room.
    def f(d):
        d.ellipse([cx-hw*0.86,cy-hh*0.88,cx+hw*0.86,cy+hh*0.88],fill=255)
        n=12
        for i in range(n):
            t=2*math.pi*(i+0.5)/n
            r=hw*(0.33 if abs(math.sin(t))<0.5 else 0.30)
            x=cx+hw*0.70*math.cos(t); y=cy+hh*0.74*math.sin(t)
            d.ellipse([x-r,y-r*1.05,x+r,y+r*1.05],fill=255)
    return smooth(M(f),hw*0.05)
def halves(head):
    L=ImageChops.multiply(head,M(lambda d:d.rectangle([0,0,cx-gap,N],fill=255)))
    R=ImageChops.multiply(head,M(lambda d:d.rectangle([cx+gap,0,N,N],fill=255)))
    return L,R
def mirror(pts): return [(2*cx-x,y) for x,y in pts]

# Bold folds: three thick channels per hemisphere, ending inside the brain.
def channels(width):
    def f(d):
        Y=lambda t: cy-hh+2*hh*t; X=lambda u: cx-gap-hw*u
        paths=[
            # central sulcus: from the midline, down and out
            bez((X(0.03),Y(0.36)),(X(0.30),Y(0.40)),(X(0.46),Y(0.56)),(X(0.70),Y(0.66))),
            # frontal fold, arcing under the top lobes
            bez((X(0.10),Y(0.13)),(X(0.30),Y(0.24)),(X(0.52),Y(0.18)),(X(0.66),Y(0.30))),
            # branch off the central sulcus
            bez((X(0.36),Y(0.49)),(X(0.44),Y(0.40)),(X(0.56),Y(0.38)),(X(0.66),Y(0.44))),
            # rear fold
            bez((X(0.08),Y(0.66)),(X(0.26),Y(0.70)),(X(0.34),Y(0.86)),(X(0.56),Y(0.86))),
        ]
        for p in paths:
            stroke_path(d,p,width); stroke_path(d,mirror(p),width)
    return M(f)

def stand(img,col,light=False,chrome=False):
    lw=int(N*0.036); cw=hw*1.42; ct=cy-hh*0.35; cb=cy+hh*1.20
    yb=N*0.835; base_w=hw*0.78; base_h=N*0.040
    m=M(lambda d:(d.arc([cx-cw,ct-(cb-ct),cx+cw,cb],start=0,end=180,width=lw,fill=255),
                  d.rounded_rectangle([cx-lw*0.5,cb-lw*0.6,cx+lw*0.5,yb],radius=lw*0.2,fill=255),
                  d.rounded_rectangle([cx-base_w,yb-base_h*0.5,cx+base_w,yb+base_h*0.5],radius=base_h*0.5,fill=255)))
    yarm=(ct-(cb-ct)+cb)/2
    ImageDraw.Draw(m).ellipse([cx-cw-0,yarm-lw/2,cx-cw+lw,yarm+lw/2],fill=255); ImageDraw.Draw(m).ellipse([cx+cw-lw,yarm-lw/2,cx+cw,yarm+lw/2],fill=255)
    if chrome:
        g=Image.linear_gradient('L').rotate(90).resize((N,N))
        src=Image.composite(Image.new('RGB',(N,N),(214,214,226)),Image.new('RGB',(N,N),(120,120,138)),g)
        paint(img,src,m)
    else:
        paint(img,col,m)

def pearl_bg():
    im=lin((255,255,255),(222,222,234)); return im
def arcs(img,left_col,right_col):
    for side,col in ((-1,left_col),(1,right_col)):
        for k,r in enumerate((0.345,0.425)):
            rr=N*r; w=int(N*0.026)
            m=M(lambda d:d.arc([cx-rr,cy-rr,cx+rr,cy+rr],start=(148 if side<0 else -32),end=(212 if side<0 else 32),width=w,fill=255))
            ends=[]
            for a in ((148,212) if side<0 else (-32,32)):
                x=cx+(rr-w/2)*math.cos(math.radians(a)); y=cy+(rr-w/2)*math.sin(math.radians(a))
                ImageDraw.Draw(m).ellipse([x-w/2,y-w/2,x+w/2,y+w/2],fill=255)
            paint(img,col,m,255-k*90)

icons=[]
head=brain_outline(); L,R=halves(head); ch=channels(N*0.034)

# A · Solid: ink and violet halves, thick channels cut clean through. Flat, bold.
im=pearl_bg(); arcs(im,INK,V); stand(im,INK)
paint(im,INK,ImageChops.subtract(L,ch)); paint(im,V,ImageChops.subtract(R,ch))
icons.append(('Solid',finish(im,'a-solid')))

# B · Waves: each hemisphere is three nested crescents: the folds of a brain
# and the rings of sound at once. No arcs needed; the brain is the sound.
im=pearl_bg(); stand(im,INK)
def crescents(side,col):
    half=M(lambda d:d.rectangle([0,0,cx-gap,N] if side<0 else [cx+gap,0,N,N],fill=255))
    t=N*0.042
    outer=ImageChops.subtract(head,erode(head,t))
    rings=[outer]
    for rx,ry in ((0.58,0.62),(0.24,0.30)):
        o=M(lambda d:d.ellipse([cx-hw*rx,cy-hh*ry,cx+hw*rx,cy+hh*ry],fill=255))
        inn=M(lambda d:d.ellipse([cx-hw*rx+t,cy-hh*ry+t,cx+hw*rx-t,cy+hh*ry-t],fill=255)) if rx>0.3 else Image.new('L',(N,N),0)
        rings.append(ImageChops.subtract(o,inn))
    for r in rings: paint(im,col,ImageChops.multiply(r,half))
crescents(-1,INK); crescents(1,V)
icons.append(('Waves',finish(im,'b-waves')))

# C · Glass: the solid brain as Liquid Glass, white and violet, with a lit rim
# and the channels reading as engraved light.
im=pearl_bg(); arcs(im,(70,70,84),V)
glowm=blur(head,N*0.05); paint(im,(150,110,255),ImageChops.offset(glowm,0,int(N*0.02)),70)
stand(im,None,chrome=True)
paint(im,vgrad((255,255,255),(214,212,228)),L); paint(im,vgrad((190,160,255),VD),R)
paint(im,(150,142,186),ImageChops.multiply(ch,L),255); paint(im,(92,48,220),ImageChops.multiply(ch,R),255)
spec=ImageChops.multiply(blur(M(lambda d:d.ellipse([cx-hw*0.95,cy-hh*0.95,cx+hw*0.2,cy-hh*0.25],fill=255)),N*0.03),head); paint(im,W,spec,150)
rim=ImageChops.subtract(head,erode(head,N*0.005)); paint(im,W,rim,220)
icons.append(('Glass',finish(im,'c-glass')))

# D · Mono: one colour, all ink, the fissure lit violet. The boldest read.
im=pearl_bg(); stand(im,INK)
paint(im,INK,ImageChops.subtract(head,ch))
paint(im,V,M(lambda d:d.rounded_rectangle([cx-gap,cy-hh*0.86,cx+gap,cy+hh*0.86],radius=gap,fill=255)))
icons.append(('Mono',finish(im,'d-mono')))

font=ImageFont.truetype('/System/Library/Fonts/HelveticaNeue.ttc',34,index=1)
big=380; pad=70; sw=pad+len(icons)*(big+pad); sh=big+250
sheet=Image.new('RGB',(sw,sh),(236,236,240)); sd=ImageDraw.Draw(sheet)
for i,(name,ic) in enumerate(icons):
    x=pad+i*(big+pad); b=ic.resize((big,big),Image.LANCZOS); sheet.paste(b,(x,50),b)
    sm=ic.resize((60,60),Image.LANCZOS); sheet.paste(sm,(x+big//2-30,50+big+80),sm)
    t=f'{chr(65+i)}  {name}'; tw=sd.textlength(t,font=font); sd.text((x+(big-tw)/2,50+big+22),t,fill=(20,20,24),font=font)
sheet.save('/Users/shah/Desktop/Oris/Design/icons/options-6.png'); print('done')
