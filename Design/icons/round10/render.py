# Round 10: Fable's favourites with Apple's brain symbol, fixed and polished.
from PIL import Image, ImageDraw, ImageChops, ImageFont
import math
S=1024; N=S*3; C=N/2
OUT='/Users/shah/Desktop/Oris/Design/icons/round10/'
SYM='/private/tmp/claude-501/s/259925736023/scratchpad/brain/brain.fill.png'
W=(255,255,255); INK=(17,17,22); V=(148,102,255); VL=(180,150,255)
def M(fn):
    m=Image.new('L',(N,N),0); fn(ImageDraw.Draw(m)); return m
def bg(c0,c1):
    g=Image.linear_gradient('L').resize((N*2,N*2)).rotate(-35,resample=Image.BICUBIC).crop((N//2,N//2,N//2+N,N//2+N))
    lo,hi=g.getextrema(); g=g.point(lambda v:int((v-lo)*255/max(1,hi-lo)))
    return Image.composite(Image.new('RGB',(N,N),c1),Image.new('RGB',(N,N),c0),g)
def vg(c0,c1):
    g=Image.linear_gradient('L').resize((N,N)); return Image.composite(Image.new('RGB',(N,N),c1),Image.new('RGB',(N,N),c0),g)
def paint(img,col,m): img.paste(col if isinstance(col,Image.Image) else Image.new('RGB',(N,N),col),(0,0),m)
def brain(size,cy=C):
    a=Image.open(SYM).split()[3]; a=a.crop(a.getbbox())
    s=size/max(a.size); a=a.resize((int(a.width*s),int(a.height*s)),Image.LANCZOS)
    m=Image.new('L',(N,N),0); m.paste(a,(int(C-a.width/2),int(cy-a.height/2))); return m
def bars(n,R,wf):
    w=N*wf; gap=(2*R-w)/(n-1); m=Image.new('L',(N,N),0); d=ImageDraw.Draw(m)
    for i in range(n):
        x=C-R+w/2+i*gap; dx=x-C; h=max(math.sqrt(max(0,R*R-dx*dx)),w*0.9)
        d.rounded_rectangle([x-w/2,C-h,x+w/2,C+h],radius=w/2,fill=255)
    return m
def halves(m):
    L=ImageChops.multiply(m,M(lambda d:d.rectangle([0,0,C,N],fill=255))); return L,ImageChops.subtract(m,L)
def finish(im,name):
    im=im.resize((S,S),Image.LANCZOS); im.save(OUT+name+'-square.png')
    m=Image.new('L',(S*2,S*2),0); ImageDraw.Draw(m).rounded_rectangle([0,0,S*2-1,S*2-1],radius=int(S*2*0.225),fill=255); m=m.resize((S,S),Image.LANCZOS)
    out=Image.new('RGBA',(S,S),(0,0,0,0)); out.paste(im,(0,0),m); out.save(OUT+name+'.png'); return out
clear=M(lambda d:d.ellipse([C-N*0.20,C-N*0.20,C+N*0.20,C+N*0.20],fill=255))
icons=[]
# 1 · Voice O, dark: 12 bars split cleanly, violet brain in the clearing.
im=bg((38,38,46),(10,10,13)); L,R=halves(ImageChops.subtract(bars(12,N*0.37,0.040),clear))
paint(im,vg((255,255,255),(214,214,226)),L); paint(im,vg((172,136,255),(124,80,248)),R)
paint(im,vg((198,176,255),(150,110,255)),brain(N*0.27))
icons.append(('Voice O',finish(im,'1-voice-o')))
# 2 · Radiant: even ring of ticks, white then violet, white brain.
im=bg((38,38,46),(10,10,13)); t=Image.new('L',(N,N),0); d=ImageDraw.Draw(t); n=44; tw=N*0.022
for i in range(n):
    a=2*math.pi*(i+0.5)/n-math.pi/2; r0=N*0.25; ln=N*(0.055+0.03*(0.5+0.5*math.sin(i*1.7)))
    for k in range(31):
        r=r0+ln*k/30; x=C+r*math.cos(a); y=C+r*math.sin(a); d.ellipse([x-tw/2,y-tw/2,x+tw/2,y+tw/2],fill=255)
L,R=halves(t); paint(im,W,L); paint(im,V,R); paint(im,W,brain(N*0.32))
icons.append(('Radiant',finish(im,'2-radiant')))
# 3 · Voice O, light: ink and violet bars, violet brain.
im=bg((252,252,254),(222,222,234)); L,R=halves(ImageChops.subtract(bars(12,N*0.37,0.040),clear))
paint(im,INK,L); paint(im,vg((172,136,255),(118,72,246)),R); paint(im,vg((160,118,255),(112,66,240)),brain(N*0.27))
icons.append(('Voice O, light',finish(im,'3-voice-o-light')))
font=ImageFont.truetype('/System/Library/Fonts/HelveticaNeue.ttc',34,index=1)
big=380; pad=70; sw=pad+3*(big+pad); sh=big+250
sheet=Image.new('RGB',(sw,sh),(242,242,245)); sd=ImageDraw.Draw(sheet)
for i,(nm,ic) in enumerate(icons):
    x=pad+i*(big+pad); b=ic.resize((big,big),Image.LANCZOS); sheet.paste(b,(x,50),b)
    sm=ic.resize((60,60),Image.LANCZOS); sheet.paste(sm,(x+big//2-30,50+big+80),sm)
    tt=f'{i+1}  {nm}'; w_=sd.textlength(tt,font=font); sd.text((x+(big-w_)/2,50+big+22),tt,fill=(20,20,24),font=font)
sheet.save('/Users/shah/Desktop/Oris/Design/icons/options-10.png'); print('done')
