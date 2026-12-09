# Voice O, red: symmetric voice-note dome, white brain, dark and light.
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageChops
import numpy as np, math
S=1024; N=S*3; C=N/2
OUT='/Users/shah/Desktop/Oris/Design/icons/voice-o/'
SYM='/private/tmp/claude-501/s/259925736023/scratchpad/brain/brain.fill.png'
a=Image.open(SYM).split()[3]; a=a.crop(a.getbbox()); s=N*0.25/max(a.size)
a=a.resize((int(a.width*s),int(a.height*s)),Image.LANCZOS)
B=Image.new('L',(N,N),0); B.paste(a,(int(C-a.width/2),int(C-a.height/2)))
gap=N*0.022
g=np.array(B.filter(ImageFilter.GaussianBlur(gap*0.55)).point(lambda v:255 if v>6 else 0))>0
# symmetric dome: tallest in the middle, stepping down evenly to both sides
# "Oris" spoken: soft onset, the long O swell, a dip, the "ri" peak, then the "s" hiss trailing off
AMP=[0.08,0.16,0.10,0.24,0.15,0.33,0.22,0.46,0.36,0.62,0.50,0.86,0.72,1.00,0.80,0.92,0.58,0.70,0.42,0.52,0.30,0.38,0.20,0.27,0.13,0.18,0.08]
n=len(AMP); pitch=N*0.0262; w=N*0.0148; x0=C-pitch*(n-1)/2
hmax=N*0.335; hmin=N*0.0085
H=[hmin+(hmax-hmin)*v for v in AMP]
bars=Image.new('L',(N,N),0); d=ImageDraw.Draw(bars)
for i,h in enumerate(H):
    x=x0+i*pitch; top,bot=int(round(C-h)),int(round(C+h))
    col=g[:,int(x-w/2):int(x+w/2)+1].any(axis=1)
    y=top
    while y<bot:
        while y<bot and col[y]: y+=1
        y1=y
        while y<bot and not col[y]: y+=1
        if y-y1>w*2.4 or (y1==top and y==bot): d.rounded_rectangle([x-w/2,y1,x+w/2,y-1],radius=w/2,fill=255)
def vgrad(stops):
    t=np.linspace(0,1,N); col=np.stack([np.interp(t,[p for p,_ in stops],[c[k] for _,c in stops]) for k in range(3)],1)
    return Image.fromarray(np.repeat(col[:,None,:],N,1).astype('uint8'))
def diag(c0,c1):
    yy,xx=np.mgrid[0:N,0:N]; t=((xx*0.35+yy)/(1.35*N))[...,None]
    return Image.fromarray((np.array(c0)*(1-t)+np.array(c1)*t).astype('uint8'))
def glow(img,mask,col,r,op):
    img.paste(Image.new('RGB',(N,N),col),(0,0),mask.filter(ImageFilter.GaussianBlur(r)).point(lambda v:int(v*op)))
def shade(img,mask,col,r,op,dy):
    m=ImageChops.offset(mask,0,int(dy)).filter(ImageFilter.GaussianBlur(r)).point(lambda v:int(v*op))
    img.paste(Image.new('RGB',(N,N),col),(0,0),m)
RED=[(0.20,(255,138,92)),(0.50,(255,45,85)),(0.80,(200,22,80))]
W=(255,255,255)
# dark
im=diag((40,10,18),(8,3,6)); gr=vgrad(RED)
glow(im,bars,(255,45,85),N*0.035,0.30); im.paste(gr,(0,0),bars)
glow(im,B,W,N*0.02,0.15); im.paste(Image.new('RGB',(N,N),W),(0,0),B)
dark=im.resize((S,S),Image.LANCZOS); dark.save(OUT+'voice-o-red-dark.png')
# light: warm red ground, white waveform, white brain
im=diag((255,120,86),(206,18,70))
shade(im,bars,(120,0,30),N*0.010,0.25,N*0.006); im.paste(Image.new('RGB',(N,N),W),(0,0),bars)
shade(im,B,(120,0,30),N*0.016,0.30,N*0.009); im.paste(Image.new('RGB',(N,N),W),(0,0),B)
light=im.resize((S,S),Image.LANCZOS); light.save(OUT+'voice-o-red-light.png')
font=ImageFont.truetype('/System/Library/Fonts/HelveticaNeue.ttc',34,index=1)
big=460; pad=80; sheet=Image.new('RGB',(pad+2*(big+pad),big+250),(242,242,245)); sd=ImageDraw.Draw(sheet)
m=Image.new('L',(big*2,big*2),0); ImageDraw.Draw(m).rounded_rectangle([0,0,big*2-1,big*2-1],radius=int(big*2*0.225),fill=255); m=m.resize((big,big),Image.LANCZOS); ms=m.resize((64,64),Image.LANCZOS)
for i,(nm,ic) in enumerate([('Dark',dark),('Light',light)]):
    x=pad+i*(big+pad); sheet.paste(ic.resize((big,big),Image.LANCZOS),(x,50),m)
    sheet.paste(ic.resize((64,64),Image.LANCZOS),(x+big//2-32,50+big+90),ms)
    tw_=sd.textlength(nm,font=font); sd.text((x+(big-tw_)/2,50+big+24),nm,fill=(20,20,24),font=font)
sheet.save(OUT+'options-red.png'); print('ok')
# Icon Composer layers
import os, glob
A='/Users/shah/Desktop/Oris/Oris/Resources/Oris.icon/Assets/'
for f in glob.glob(A+'*'): os.remove(f)
ZOOM=1.15  # artwork 15% larger than first drawn
def layer(mask,fill,name):
    im=(fill if isinstance(fill,Image.Image) else Image.new('RGB',(N,N),fill)).convert('RGBA'); im.putalpha(mask)
    c=N/ZOOM; o=(N-c)/2  # crop in, so the artwork grows without losing sharpness
    im.resize((S,S),Image.LANCZOS,box=(o,o,o+c,o+c)).save(A+name)
layer(bars,gr,'waveform.png'); layer(B,W,'brain-white.png'); print('layers')
# pink brain: its own top-to-bottom gradient across the brain's height
bx=B.getbbox(); hgt=bx[3]-bx[1]
t=np.clip((np.arange(N)-bx[1])/hgt,0,1)
top=np.array((255,150,190)); bot=np.array((236,56,138))
col=top[None,:]*(1-t[:,None])+bot[None,:]*t[:,None]
pink=Image.fromarray(np.repeat(col[:,None,:],N,1).astype('uint8'))
layer(B,pink,'brain-pink.png'); print('pink')
layer(bars,(170,170,170),'waveform-grey.png'); print('grey')
