# Transparent 1024 layers for Icon Composer.
from PIL import Image, ImageDraw, ImageChops
import math
S=1024; N=S*3; C=N/2
OUT='/Users/shah/Desktop/Oris/Oris.icon/Assets/'
SYM='/private/tmp/claude-501/s/259925736023/scratchpad/brain/brain.fill.png'
t=Image.new('L',(N,N),0); d=ImageDraw.Draw(t); n=44; tw=N*0.022
for i in range(n):
    a=2*math.pi*(i+0.5)/n-math.pi/2; r0=N*0.25; ln=N*(0.055+0.03*(0.5+0.5*math.sin(i*1.7)))
    for k in range(31):
        r=r0+ln*k/30; x=C+r*math.cos(a); y=C+r*math.sin(a); d.ellipse([x-tw/2,y-tw/2,x+tw/2,y+tw/2],fill=255)
half=Image.new('L',(N,N),0); ImageDraw.Draw(half).rectangle([0,0,C,N],fill=255)
L=ImageChops.multiply(t,half); R=ImageChops.subtract(t,L)
a=Image.open(SYM).split()[3]; a=a.crop(a.getbbox()); s=N*0.32/max(a.size)
a=a.resize((int(a.width*s),int(a.height*s)),Image.LANCZOS); B=Image.new('L',(N,N),0); B.paste(a,(int(C-a.width/2),int(C-a.height/2)))
def lay(m,col,name):
    im=Image.new('RGBA',(N,N),col+(0,)); im.putalpha(m); im.resize((S,S),Image.LANCZOS).save(OUT+name)
lay(L,(17,17,22),'ticks-left-light.png'); lay(L,(255,255,255),'ticks-left-dark.png')
lay(R,(120,72,240),'ticks-right-light.png'); lay(R,(148,102,255),'ticks-right-dark.png')
lay(B,(17,17,22),'brain-light.png'); lay(B,(255,255,255),'brain-dark.png'); print('ok')
