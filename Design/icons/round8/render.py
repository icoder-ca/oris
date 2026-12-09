# Round 8: Fable's four, fixed. Flat and bold, as he drew them.
from PIL import Image, ImageDraw, ImageFilter, ImageChops, ImageFont
import math
src=open('/Users/shah/Desktop/Oris/Design/icons/round7/render.py').read().split("def bars_mask(")[0]
ns={}; exec(src,ns)
S,N,C=ns['S'],ns['N'],ns['C']; M=ns['M']; lowblur=ns['lowblur']; stamp=ns['stamp']; bez=ns['bez']; smooth=ns['smooth']
OUT='/Users/shah/Desktop/Oris/Design/icons/round8/'
W=(255,255,255); INK=(17,17,22); V=(148,102,255); VL=(178,148,255)

def bg_dark():
    g=Image.linear_gradient('L').resize((N*2,N*2)).rotate(-35,resample=Image.BICUBIC).crop((N//2,N//2,N//2+N,N//2+N))
    lo,hi=g.getextrema(); g=g.point(lambda v:int((v-lo)*255/max(1,hi-lo)))
    return Image.composite(Image.new('RGB',(N,N),(10,10,13)),Image.new('RGB',(N,N),(38,38,46)),g)
def bg_light():
    g=Image.linear_gradient('L').resize((N*2,N*2)).rotate(-35,resample=Image.BICUBIC).crop((N//2,N//2,N//2+N,N//2+N))
    lo,hi=g.getextrema(); g=g.point(lambda v:int((v-lo)*255/max(1,hi-lo)))
    return Image.composite(Image.new('RGB',(N,N),(222,222,234)),Image.new('RGB',(N,N),(252,252,254)),g)
def paint(img,col,m): img.paste(Image.new('RGB',(N,N),col),(0,0),m)
def finish(im,name):
    im=im.resize((S,S),Image.LANCZOS); im.save(OUT+name+'-square.png')
    m=Image.new('L',(S*2,S*2),0); ImageDraw.Draw(m).rounded_rectangle([0,0,S*2-1,S*2-1],radius=int(S*2*0.225),fill=255); m=m.resize((S,S),Image.LANCZOS)
    out=Image.new('RGBA',(S,S),(0,0,0,0)); out.paste(im,(0,0),m); out.save(OUT+name+'.png'); return out

# The brain, flat and chunky: bolder folds than round 7.
def flat_brain(cx,cy,size):
    full,_=ns['brain'](cx,cy,size)
    u=lambda x,y:(cx+(x-0.5)*size, cy+(y-0.45)*size); w=size*0.058
    def folds(d):
        for p in [
            bez(u(0.10,0.55),u(0.22,0.52),u(0.32,0.55),u(0.40,0.48)),   # lateral fissure, short, opens at the front
            bez(u(0.50,0.10),u(0.50,0.20),u(0.56,0.28),u(0.54,0.38)),   # central sulcus, from the top
            bez(u(0.33,0.22),u(0.23,0.25),u(0.24,0.38),u(0.35,0.38)),   # frontal curl, inside
            bez(u(0.68,0.14),u(0.67,0.24),u(0.74,0.31),u(0.84,0.33)),   # parietal fold, from the top, sweeping back
            bez(u(0.90,0.58),u(0.83,0.60),u(0.77,0.59),u(0.71,0.61)),   # cerebellum, short from the back
        ]: stamp(d,p,w)
    cut=M(folds)
    return full, ImageChops.subtract(full,cut), cut

def waveform(n,R,wf,cy=C):
    w=N*wf; gap=(2*R-w)/(n-1); m=Image.new('L',(N,N),0); d=ImageDraw.Draw(m)
    for i in range(n):
        x=C-R+w/2+i*gap; dx=x-C; h=max(math.sqrt(max(0,R*R-dx*dx)),w*0.9)
        d.rounded_rectangle([x-w/2,cy-h,x+w/2,cy+h],radius=w/2,fill=255)
    return m
def halves(m):
    L=ImageChops.multiply(m,M(lambda d:d.rectangle([0,0,C,N],fill=255))); return L, ImageChops.subtract(m,L)

icons=[]
# 1 · Even bars split cleanly down the middle; a round clearing; violet brain.
im=bg_dark(); bars=waveform(12,N*0.36,0.040)
clear=M(lambda d:d.ellipse([C-N*0.19,C-N*0.19,C+N*0.19,C+N*0.19],fill=255))
L,R=halves(ImageChops.subtract(bars,clear)); paint(im,W,L); paint(im,V,R)
_,b,_=flat_brain(C,C+N*0.01,N*0.335); paint(im,VL,b)
icons.append(('Voice O',finish(im,'1-voice-o')))

# 2 · The brain itself, carved out of the waveform. Centred, whole.
im=bg_dark(); full,b,cut=flat_brain(C,C,N*0.78)
w=N*0.040; n=12; x0=C-N*0.33; x1=C+N*0.33; gap=(x1-x0-w)/(n-1)
stripes=M(lambda d:[d.rounded_rectangle([x0+i*gap,0,x0+i*gap+w,N],radius=w/2,fill=255) for i in range(n)])
inside=ImageChops.multiply(stripes,b)
L,R=halves(inside); paint(im,W,L); paint(im,V,R)
icons.append(('Brain of Sound',finish(im,'2-brain-of-sound')))

# 3 · Radiant: an even ring of ticks, white then violet, brain at the centre.
im=bg_dark(); d=ImageDraw.Draw(ticks:=Image.new('L',(N,N),0)); n=44; tw=N*0.022
for i in range(n):
    a=2*math.pi*i/n-math.pi/2; r0=N*0.255; ln=N*(0.055+0.030*(0.5+0.5*math.sin(i*1.7)))
    stamp(d,[(C+(r0+ln*k/30)*math.cos(a),C+(r0+ln*k/30)*math.sin(a)) for k in range(31)],tw)
L,R=halves(ticks); paint(im,W,L); paint(im,V,R)
_,b,_=flat_brain(C,C+N*0.01,N*0.44); paint(im,W,b)
icons.append(('Radiant',finish(im,'3-radiant')))

# 4 · Light: ink and violet bars, a pale clearing, violet brain.
im=bg_light(); bars=waveform(12,N*0.36,0.040)
L,R=halves(ImageChops.subtract(bars,clear)); paint(im,INK,L); paint(im,V,R)
_,b,_=flat_brain(C,C+N*0.01,N*0.335); paint(im,(126,80,250),b)
icons.append(('Voice O, light',finish(im,'4-voice-o-light')))

font=ImageFont.truetype('/System/Library/Fonts/HelveticaNeue.ttc',34,index=1)
big=380; pad=70; sw=pad+len(icons)*(big+pad); sh=big+250
sheet=Image.new('RGB',(sw,sh),(242,242,245)); sd=ImageDraw.Draw(sheet)
for i,(nm,ic) in enumerate(icons):
    x=pad+i*(big+pad); bb=ic.resize((big,big),Image.LANCZOS); sheet.paste(bb,(x,50),bb)
    sm=ic.resize((60,60),Image.LANCZOS); sheet.paste(sm,(x+big//2-30,50+big+80),sm)
    t=f'{i+1}  {nm}'; tw_=sd.textlength(t,font=font); sd.text((x+(big-tw_)/2,50+big+22),t,fill=(20,20,24),font=font)
sheet.save('/Users/shah/Desktop/Oris/Design/icons/options-8.png'); print('done')
