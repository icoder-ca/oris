# Radiant app icon: light, dark and tinted, 1024 square (iOS applies the mask).
from PIL import Image, ImageDraw, ImageChops
import math
S=1024; N=S*3; C=N/2
OUT='/Users/shah/Desktop/Oris/Design/icons/radiant/'
SYM='/private/tmp/claude-501/s/259925736023/scratchpad/brain/brain.fill.png'
INK=(17,17,22); V=(148,102,255); VD=(120,72,240)
def bg(c0,c1):
    g=Image.linear_gradient('L').resize((N*2,N*2)).rotate(-35,resample=Image.BICUBIC).crop((N//2,N//2,N//2+N,N//2+N))
    lo,hi=g.getextrema(); g=g.point(lambda v:int((v-lo)*255/max(1,hi-lo)))
    return Image.composite(Image.new('RGB',(N,N),c1),Image.new('RGB',(N,N),c0),g)
def paint(img,col,m): img.paste(Image.new(img.mode,(N,N),col),(0,0),m)
def brain(size):
    a=Image.open(SYM).split()[3]; a=a.crop(a.getbbox())
    s=size/max(a.size); a=a.resize((int(a.width*s),int(a.height*s)),Image.LANCZOS)
    m=Image.new('L',(N,N),0); m.paste(a,(int(C-a.width/2),int(C-a.height/2))); return m
t=Image.new('L',(N,N),0); d=ImageDraw.Draw(t); n=44; tw=N*0.022
for i in range(n):
    a=2*math.pi*(i+0.5)/n-math.pi/2; r0=N*0.25; ln=N*(0.055+0.03*(0.5+0.5*math.sin(i*1.7)))
    for k in range(31):
        r=r0+ln*k/30; x=C+r*math.cos(a); y=C+r*math.sin(a); d.ellipse([x-tw/2,y-tw/2,x+tw/2,y+tw/2],fill=255)
half=Image.new('L',(N,N),0); ImageDraw.Draw(half).rectangle([0,0,C,N],fill=255)
L=ImageChops.multiply(t,half); R=ImageChops.subtract(t,L); B=brain(N*0.32)
def save(im,name): im.resize((S,S),Image.LANCZOS).save(OUT+name)
im=bg((38,38,46),(10,10,13)); paint(im,(255,255,255),L); paint(im,V,R); paint(im,(255,255,255),B); save(im,'radiant-dark.png')
im=bg((255,255,255),(226,226,236)); paint(im,INK,L); paint(im,VD,R); paint(im,INK,B); save(im,'radiant-light.png')
im=Image.new('RGB',(N,N),(0,0,0)); paint(im,(255,255,255),L); paint(im,(150,150,150),R); paint(im,(255,255,255),B); save(im,'radiant-tinted.png')
# preview sheet
sheet=Image.new('RGB',(3*420+80,500),(242,242,245))
m=Image.new('L',(760,760),0); ImageDraw.Draw(m).rounded_rectangle([0,0,759,759],radius=171,fill=255); m=m.resize((380,380),Image.LANCZOS)
for i,f in enumerate(['radiant-light.png','radiant-dark.png','radiant-tinted.png']):
    ic=Image.open(OUT+f).resize((380,380),Image.LANCZOS); sheet.paste(ic,(40+i*420,60),m)
sheet.save(OUT+'preview.png'); print('ok')
