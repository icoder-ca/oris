# Voice O enhanced: a voice-note waveform, broken cleanly around the brain.
from PIL import Image, ImageDraw, ImageFilter, ImageFont
import numpy as np, math
S=1024; N=S*3; C=N/2
OUT='/Users/shah/Desktop/Oris/Design/icons/voice-o/'
SYM='/private/tmp/claude-501/s/259925736023/scratchpad/brain/brain.fill.png'
# brain mask
a=Image.open(SYM).split()[3]; a=a.crop(a.getbbox()); s=N*0.30/max(a.size)
a=a.resize((int(a.width*s),int(a.height*s)),Image.LANCZOS)
B=Image.new('L',(N,N),0); B.paste(a,(int(C-a.width/2),int(C-a.height/2)))
# clearance: grow the brain by a small even gap
gap=N*0.028
G=B.filter(ImageFilter.GaussianBlur(gap*0.55)).point(lambda v:255 if v>6 else 0)
g=np.array(G)>0
# waveform heights: a real voice note, loud in the middle, uneven, quiet at the ends
n=27; pitch=N*0.025; w=N*0.0145; x0=C-pitch*(n-1)/2
rnd=[0.62,0.35,0.80,0.52,0.95,0.70,0.42,0.88,1.0,0.66,0.84,0.97,0.74,1.0,0.78,0.93,0.69,0.99,0.86,0.58,0.91,0.47,0.76,0.55,0.83,0.38,0.60]
H=[]
for i in range(n):
    t=(i-(n-1)/2)/((n-1)/2); env=0.20+0.80*math.cos(t*math.pi/2)**1.3
    H.append(N*0.30*env*rnd[i]+w*0.8)
bars=Image.new('L',(N,N),0); d=ImageDraw.Draw(bars)
for i,h in enumerate(H):
    x=x0+i*pitch; top,bot=int(C-h),int(C+h)
    col=g[:,int(x-w/2):int(x+w/2)+1].any(axis=1)
    y=top
    while y<bot:
        while y<bot and col[y]: y+=1
        y1=y
        while y<bot and not col[y]: y+=1
        if y-y1>w*1.1: d.rounded_rectangle([x-w/2,y1,x+w/2,y-1],radius=w/2,fill=255)
def grad(stops,horizontal=True):
    t=np.linspace(0,1,N); cols=np.zeros((N,3))
    for c in range(3):
        cols[:,c]=np.interp(t,[p for p,_ in stops],[col[c] for _,col in stops])
    arr=np.repeat(cols[None,:,:],N,0) if horizontal else np.repeat(cols[:,None,:],N,1)
    return Image.fromarray(arr.astype('uint8'))
def diag(c0,c1):
    yy,xx=np.mgrid[0:N,0:N]; t=((xx+yy)/(2*N))[...,None]
    return Image.fromarray((np.array(c0)*(1-t)+np.array(c1)*t).astype('uint8'))
def glow(img,mask,col,r,op):
    gl=mask.filter(ImageFilter.GaussianBlur(r)).point(lambda v:int(v*op))
    img.paste(Image.new('RGB',(N,N),col),(0,0),gl)
schemes=[
 ('Aurora',  ((20,14,46),(6,6,16)),  [(0,(80,214,255)),(0.5,(140,96,255)),(1,(255,92,176))], 'white'),
 ('Sunset',  ((34,12,30),(8,5,12)),  [(0,(255,150,64)),(0.5,(255,64,128)),(1,(132,82,255))], 'white'),
 ('Daylight',((255,255,255),(232,228,246)), [(0,(76,140,255)),(0.5,(132,80,250)),(1,(236,72,153))], 'grad'),
]
icons=[]
for name,(b0,b1),stops,brainc in schemes:
    im=diag(b0,b1); gr=grad(stops)
    if name!='Daylight': glow(im,bars,stops[1][1],N*0.03,0.35)
    im.paste(gr,(0,0),bars)
    if brainc=='white':
        glow(im,B,(255,255,255),N*0.02,0.18); im.paste(Image.new('RGB',(N,N),(255,255,255)),(0,0),B)
    else:
        im.paste(gr,(0,0),B)
    sm=im.resize((S,S),Image.LANCZOS); fn=name.lower(); sm.save(OUT+f'voice-o-{fn}.png'); icons.append((name,sm))
# preview
font=ImageFont.truetype('/System/Library/Fonts/HelveticaNeue.ttc',34,index=1)
big=400; pad=70; sheet=Image.new('RGB',(pad+3*(big+pad),big+240),(242,242,245)); sd=ImageDraw.Draw(sheet)
m=Image.new('L',(big*2,big*2),0); ImageDraw.Draw(m).rounded_rectangle([0,0,big*2-1,big*2-1],radius=int(big*2*0.225),fill=255); m=m.resize((big,big),Image.LANCZOS)
ms=m.resize((64,64),Image.LANCZOS)
for i,(nm,ic) in enumerate(icons):
    x=pad+i*(big+pad); sheet.paste(ic.resize((big,big),Image.LANCZOS),(x,50),m)
    sheet.paste(ic.resize((64,64),Image.LANCZOS),(x+big//2-32,50+big+84),ms)
    tw_=sd.textlength(nm,font=font); sd.text((x+(big-tw_)/2,50+big+22),nm,fill=(20,20,24),font=font)
sheet.save(OUT+'options.png'); print('ok')
