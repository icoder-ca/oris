from PIL import Image, ImageDraw, ImageFilter, ImageChops, ImageFont
import math, sys
S=1024; N=S*3; C=N/2
OUT='/Users/shah/Desktop/Oris/Design/icons/round5/'
V=(150,104,255); VD=(92,52,226); VL=(206,186,255); W=(255,255,255); INK=(14,13,20)

def lin(c0,c1,angle=-35,size=N):
    base=Image.linear_gradient('L').resize((size*2,size*2)).rotate(angle,resample=Image.BICUBIC).crop((size//2,size//2,size//2+size,size//2+size))
    lo,hi=base.getextrema(); base=base.point(lambda v:int((v-lo)*255/max(1,hi-lo)))
    return Image.composite(Image.new('RGB',(size,size),c1),Image.new('RGB',(size,size),c0),base)
def vgrad(stops):  # vertical gradient through colour stops [(pos,col),...]
    im=Image.new('RGB',(1,N)); px=im.load()
    for y in range(N):
        t=y/(N-1)
        for i in range(len(stops)-1):
            (p0,c0),(p1,c1)=stops[i],stops[i+1]
            if p0<=t<=p1:
                u=(t-p0)/max(1e-6,p1-p0); px[0,y]=tuple(int(c0[k]+(c1[k]-c0[k])*u) for k in range(3)); break
    return im.resize((N,N))
def hgrad(stops):
    return vgrad(stops).rotate(90).transpose(Image.FLIP_LEFT_RIGHT)
def glow(img,center,radius,color,alpha):
    s=8; small=Image.new('RGBA',(N//s,N//s),(0,0,0,0)); d=ImageDraw.Draw(small)
    cx,cy=center[0]/s,center[1]/s; r=radius/s
    d.ellipse([cx-r,cy-r,cx+r,cy+r],fill=color+(alpha,)); small=small.filter(ImageFilter.GaussianBlur(r*0.55))
    img.alpha_composite(small.resize((N,N),Image.BICUBIC))
def mask_draw(fn):
    m=Image.new('L',(N,N),0); fn(ImageDraw.Draw(m)); return m
def paint(img,src,mask,alpha=255):
    if alpha<255: mask=mask.point(lambda v:v*alpha//255)
    if isinstance(src,tuple): src=Image.new('RGB',(N,N),src)
    img.paste(src.convert('RGB'),(0,0),mask) if img.mode=='RGB' else img.alpha_composite(Image.merge('RGBA',(*src.convert('RGB').split(),mask)))
def blurred(mask,r):
    s=4; return mask.resize((N//s,N//s),Image.BILINEAR).filter(ImageFilter.GaussianBlur(r/s)).resize((N,N),Image.BICUBIC)
def finish(im,name):
    im=im.convert('RGB').resize((S,S),Image.LANCZOS); im.save(OUT+name+'-square.png')
    m=Image.new('L',(S*2,S*2),0); ImageDraw.Draw(m).rounded_rectangle([0,0,S*2-1,S*2-1],radius=int(S*2*0.225),fill=255); m=m.resize((S,S),Image.LANCZOS)
    out=Image.new('RGBA',(S,S),(0,0,0,0)); out.paste(im,(0,0),m); out.save(OUT+name+'.png'); return out

# ---- The Mind Mic: a mic whose head is a brain seen from above, two hemispheres = two languages.
def mind_mic(img,cx,cy,scale,light_bg=False,stand=True):
    hw=N*0.155*scale; hh=N*0.235*scale; gap=N*0.014*scale   # head half-width/height
    top=cy-hh; bot=cy+hh
    rb=hw*0.27
    def lobes(d):
        d.rounded_rectangle([cx-hw*0.82,top+hh*0.12,cx+hw*0.82,bot-hh*0.12],radius=hw*0.8,fill=255)
        for i in range(22):
            t=2*math.pi*i/22
            x=cx+hw*0.80*math.cos(t); y=cy+hh*0.86*math.sin(t)
            r=rb*(1.0+0.12*math.sin(3*t+1))
            d.ellipse([x-r,y-r,x+r,y+r],fill=255)
    head=mask_draw(lobes).filter(ImageFilter.GaussianBlur(rb*0.18)).point(lambda v:255 if v>128 else 0)
    head=head.filter(ImageFilter.GaussianBlur(2))
    left=ImageChops.multiply(head,mask_draw(lambda d:d.rectangle([0,0,cx-gap,N],fill=255)))
    right=ImageChops.multiply(head,mask_draw(lambda d:d.rectangle([cx+gap,0,N,N],fill=255)))
    # Stand: cradle, stem, base in polished metal.
    if stand:
        cw=hw*1.42; ct=cy-hh*0.05; cb=bot+hh*0.32; lw=int(N*0.030*scale)
        stem_top=cb-lw*0.5; stem_bot=cb+hh*0.42; base_w=hw*1.05; base_h=N*0.032*scale
        metal=mask_draw(lambda d:(d.arc([cx-cw,ct-(cb-ct),cx+cw,cb],start=0,end=180,width=lw,fill=255),
                                     d.rounded_rectangle([cx-lw*0.55,stem_top,cx+lw*0.55,stem_bot],radius=lw*0.4,fill=255),
                                     d.rounded_rectangle([cx-base_w,stem_bot-base_h*0.2,cx+base_w,stem_bot+base_h],radius=base_h*0.55,fill=255)))
        # round ends of the cradle arms
        ends=mask_draw(lambda d:[d.ellipse([x-lw/2,ct+(cb-ct)/2*0-lw/2+ (cb-ct)*0.0 + (0),x+lw/2,ct+lw/2]) for x in []])
        for x in (cx-cw+lw/2,cx+cw-lw/2):
            yy=ct+(cb-ct)/2-(cb-ct)/2+ (cb-ct)/2  # arc centre line y at angle 0/180
            ImageDraw.Draw(metal).ellipse([x-lw/2,(ct-(cb-ct)+cb)/2-lw/2,x+lw/2,(ct-(cb-ct)+cb)/2+lw/2],fill=255)
        chrome=hgrad([(0,(120,122,135)),(0.35,(235,236,242)),(0.5,(160,162,176)),(0.68,(250,250,255)),(1,(110,112,126))]) if not light_bg else hgrad([(0,(70,70,82)),(0.4,(180,182,194)),(0.55,(90,92,104)),(0.75,(200,202,212)),(1,(60,60,72))])
        paint(img,chrome,metal)
        # tiny detail: a highlight line on the base
        hl=mask_draw(lambda d:d.rounded_rectangle([cx-base_w*0.8,stem_bot,cx+base_w*0.8,stem_bot+base_h*0.22],radius=base_h*0.1,fill=255))
        paint(img,W,hl,110)
    # Glass shadow under the head
    sh=blurred(head,N*0.03*scale); sh=ImageChops.offset(sh,0,int(N*0.02*scale)); paint(img,(0,0,0),sh,90 if not light_bg else 45)
    # Hemispheres: white glass left, violet glass right.
    paint(img,vgrad([(0,(255,255,255)),(0.5,(236,234,246)),(1,(196,192,214))]),left)
    paint(img,vgrad([(0,(204,180,255)),(0.45,V),(1,VD)]),right)
    # Sulci: the folds of the brain, etched finely into each half.
    def folds(side,col,alpha):
        m=Image.new('L',(N,N),0); d=ImageDraw.Draw(m); w=max(4,int(N*0.012*scale))
        def stamp(pts):
            for (x,y) in pts: d.ellipse([x-w/2,y-w/2,x+w/2,y+w/2],fill=255)
        # Long gyri: gentle S-curves from the midline toward the edge.
        rows=[(0.20,0.70,0.9,0.0),(0.38,0.86,0.75,1.4),(0.56,0.80,0.85,2.6),(0.74,0.66,0.8,0.7)]
        for k,(f,length,per,ph) in enumerate(rows):
            y0=top+(bot-top)*f
            stamp([(cx+side*(gap+N*0.012*scale+hw*length*u), y0+math.sin(u*math.pi*2*per+ph)*hh*0.07) for u in [i/179 for i in range(180)]])
        # One fold running down the outer edge, the way the cortex curves.
        stamp([(cx+side*hw*(0.40+0.30*math.cos(t)), cy+hh*0.70*math.sin(t)) for t in [(-0.40+0.80*i/179)*math.pi for i in range(180)]])
        return ImageChops.multiply(m,left if side<0 else right)
    paint(img,(160,150,200),folds(-1,None,0),210)
    paint(img,(232,220,255),folds(1,None,0),175)
    # Liquid Glass: specular highlight top-left of each half, rim light, inner shade.
    for half,alpha in ((left,175),(right,120)):
        spec=mask_draw(lambda d:d.ellipse([cx-hw*0.95,top+hh*0.06,cx+hw*0.25,top+hh*0.62],fill=255))
        spec=ImageChops.multiply(blurred(spec,N*0.03*scale),half); paint(img,W,spec,alpha)
    rim=ImageChops.subtract(head,head.filter(ImageFilter.MinFilter(int(N*0.006)*2+1)))
    rimtop=ImageChops.multiply(rim,vgrad([(0,(255,255,255)),(0.5,(90,90,90)),(1,(40,40,40))]).convert('L'))
    paint(img,W,rimtop,230)
    # the seam between hemispheres glows faintly
    seam=mask_draw(lambda d:d.rectangle([cx-gap,top+hh*0.1,cx+gap,bot-hh*0.1],fill=255))
    paint(img,VL,blurred(ImageChops.multiply(seam,head),N*0.01),120)
    return (top,bot,hw,hh)

def voice_bars(img,cx,cy,R,n,wf,clear_r=0,alpha=255,colors=(W,V),light=False):
    w=N*wf; gap=(2*R-w)/(n-1)
    for i in range(n):
        x=cx-R+w/2+i*gap; dx=x-cx; h=max(math.sqrt(max(0,R*R-dx*dx)),w*0.8)
        m=mask_draw(lambda d:d.rounded_rectangle([x-w/2,cy-h,x+w/2,cy+h],radius=w/2,fill=255))
        if clear_r: m=ImageChops.multiply(m,mask_draw(lambda d:d.rectangle([0,0,N,N],fill=255)) if False else ImageChops.invert(mask_draw(lambda d:d.ellipse([cx-clear_r,cy-clear_r,cx+clear_r,cy+clear_r],fill=255))))
        col=colors[0] if x<cx else colors[1]
        paint(img,col,m,alpha)
        # tiny detail: a lit cap on each bar
        cap=mask_draw(lambda d:d.ellipse([x-w*0.18,cy-h+w*0.18,x+w*0.18,cy-h+w*0.54],fill=255))
        paint(img,W,cap,int(alpha*0.5))

icons=[]
# 1 · Mind Mic: the hero. Dark, violet glow, faint voice O behind.
im=Image.new('RGBA',(N,N),(0,0,0,255)); im.paste(lin((34,30,48),(6,6,10)),(0,0)); glow(im,(C,C*0.92),N*0.42,(120,72,255),120)
voice_bars(im,C,C*0.93,N*0.40,16,0.026,alpha=40)
mind_mic(im,C,C*0.84,1.18)
icons.append(('Mind Mic',finish(im,'1-mind-mic')))
# 2 · Voice O, with the Mind Mic in its clearing. Big.
im=Image.new('RGBA',(N,N),(0,0,0,255)); im.paste(lin((36,34,44),(6,6,9)),(0,0)); glow(im,(C,C),N*0.30,(120,72,255),90)
voice_bars(im,C,C,N*0.44,14,0.040,clear_r=N*0.245)
mind_mic(im,C,C*0.97,0.74)
icons.append(('Voice O',finish(im,'2-voice-o-mic')))
# 3 · Glass Orb: a Liquid Glass sphere, the brain inside, standing as a mic.
im=Image.new('RGBA',(N,N),(0,0,0,255)); im.paste(lin((70,40,170),(14,8,40)),(0,0)); glow(im,(C,C*0.86),N*0.38,(170,130,255),120)
R=N*0.29; oc=(C,C*0.86)
# stand
lw=int(N*0.032); stem_top=oc[1]+R*0.98; stem_bot=oc[1]+R*1.42
metal=mask_draw(lambda d:(d.arc([C-R*1.12,oc[1]-R*0.55,C+R*1.12,oc[1]+R*1.13],start=15,end=165,width=lw,fill=255),
                         d.rounded_rectangle([C-lw*0.55,stem_top,C+lw*0.55,stem_bot],radius=lw*0.4,fill=255),
                         d.rounded_rectangle([C-R*0.55,stem_bot-N*0.006,C+R*0.55,stem_bot+N*0.032],radius=N*0.018,fill=255)))
paint(im,hgrad([(0,(120,110,160)),(0.35,(236,232,250)),(0.5,(150,140,190)),(0.7,(250,248,255)),(1,(110,100,150))]),metal)
orb=mask_draw(lambda d:d.ellipse([C-R,oc[1]-R,C+R,oc[1]+R],fill=255))
paint(im,(255,255,255),orb,38)
# refracted bars inside (magnified voice O)
inner=Image.new('RGBA',(N,N),(0,0,0,0)); voice_bars(inner,C,oc[1],R*0.86,12,0.034,alpha=255,colors=((255,255,255),(196,170,255)))
inner.putalpha(ImageChops.multiply(inner.split()[3],orb).point(lambda v:v*170//255)); im.alpha_composite(inner)
# brain in the middle of the orb
mind_mic(im,C,oc[1],0.70,stand=False)
spec=ImageChops.multiply(blurred(mask_draw(lambda d:d.ellipse([C-R*0.85,oc[1]-R*0.92,C+R*0.15,oc[1]-R*0.25],fill=255)),N*0.03),orb); paint(im,W,spec,150)
rim=ImageChops.subtract(orb,mask_draw(lambda d:d.ellipse([C-R+N*0.007,oc[1]-R+N*0.007,C+R-N*0.007,oc[1]+R-N*0.007],fill=255))); paint(im,W,rim,190)
bounce=ImageChops.multiply(blurred(mask_draw(lambda d:d.ellipse([C-R*0.6,oc[1]+R*0.55,C+R*0.6,oc[1]+R*0.98],fill=255)),N*0.025),orb); paint(im,(200,170,255),bounce,90)
icons.append(('Glass Orb',finish(im,'3-glass-orb')))
# 4 · Pearl: the Mind Mic on light, with sound arcs either side.
im=Image.new('RGBA',(N,N),(0,0,0,255)); im.paste(lin((255,255,255),(214,214,228)),(0,0)); glow(im,(C,C*0.88),N*0.30,(170,140,255),70)
for side,col in ((-1,INK),(1,V)):
    for k,r in enumerate((0.27,0.35)):
        rr=N*r; w=int(N*0.024)
        m=mask_draw(lambda d:d.arc([C-rr,C*0.86-rr,C+rr,C*0.86+rr],start=(140 if side<0 else -40),end=(220 if side<0 else 40),width=w,fill=255))
        paint(im,col,m,230-k*70)
mind_mic(im,C,C*0.86,1.08,light_bg=True)
icons.append(('Pearl',finish(im,'4-pearl')))

font=ImageFont.truetype('/System/Library/Fonts/HelveticaNeue.ttc',34,index=1)
big=380; pad=70; sw=pad+len(icons)*(big+pad); sh=big+250
sheet=Image.new('RGB',(sw,sh),(244,244,246)); sd=ImageDraw.Draw(sheet)
for i,(name,ic) in enumerate(icons):
    x=pad+i*(big+pad); b=ic.resize((big,big),Image.LANCZOS); sheet.paste(b,(x,50),b)
    sm=ic.resize((60,60),Image.LANCZOS); sheet.paste(sm,(x+big//2-30,50+big+80),sm)
    t=f'{i+1}  {name}'; tw=sd.textlength(t,font=font); sd.text((x+(big-tw)/2,50+big+22),t,fill=(20,20,24),font=font)
sheet.save('/Users/shah/Desktop/Oris/Design/icons/options-5.png'); print('done')
