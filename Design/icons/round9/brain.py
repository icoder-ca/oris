# A mature brain, side view, front to the left. Smooth cerebrum with a
# defined temporal lobe, a ridged cerebellum and a tapering brainstem; folds
# drawn the way an anatomy plate simplifies them.
from PIL import Image, ImageDraw, ImageFilter, ImageChops
import math

def make(N):
    def M(fn):
        m=Image.new('L',(N,N),0); fn(ImageDraw.Draw(m)); return m
    def lowblur(m,r):
        s=4; return m.resize((N//s,N//s),Image.BILINEAR).filter(ImageFilter.GaussianBlur(max(0.1,r/s))).resize((N,N),Image.BICUBIC)
    def smooth(m,r): return lowblur(m,r).point(lambda v:255 if v>127 else 0).filter(ImageFilter.GaussianBlur(1.4))
    def stamp(d,pts,w):
        for x,y in pts: d.ellipse([x-w/2,y-w/2,x+w/2,y+w/2],fill=255)
    def bez(p0,p1,p2,p3,n=220):
        return [((1-t)**3*p0[0]+3*(1-t)**2*t*p1[0]+3*(1-t)*t*t*p2[0]+t**3*p3[0],
                 (1-t)**3*p0[1]+3*(1-t)**2*t*p1[1]+3*(1-t)*t*t*p2[1]+t**3*p3[1]) for t in [i/n for i in range(n+1)]]

    def brain(cx,cy,size,fold=1.0):
        u=lambda x,y:(cx+(x-0.5)*size, cy+(y-0.47)*size)
        pts=[]
        for i in range(900):
            t=2*math.pi*i/900
            s=math.sin(t); c=math.cos(t)
            rx=0.405; ry=0.285 if s<0 else 0.205
            # a forehead that's fuller than the back, and a gentle ripple of lobes
            rx*= 1.0 + 0.04*max(0,-c)
            wob=1+0.017*math.cos(9*t+0.5)*max(0,-s)+0.006*math.cos(17*t)
            pts.append(u(0.50+rx*wob*c, 0.42+ry*wob*s))
        def body(d):
            d.polygon(pts,fill=255)
            def e(x,y,rx,ry):
                px,py=u(x,y); d.ellipse([px-rx*size,py-ry*size,px+rx*size,py+ry*size],fill=255)
            e(0.42,0.585,0.235,0.115)        # temporal lobe
            e(0.725,0.655,0.140,0.088)       # cerebellum
            stem=[u(0.535,0.60),u(0.645,0.60),u(0.630,0.70),u(0.618,0.80),u(0.566,0.80),u(0.552,0.70)]
            d.polygon(stem,fill=255)
            a=u(0.566,0.80); b=u(0.618,0.80); d.ellipse([a[0],a[1]-0.02*size,b[0],b[1]+0.02*size],fill=255)
        shape=smooth(M(body),size*0.012)
        w=size*0.030*fold
        def folds(d):
            main=[
                bez(u(0.12,0.555),u(0.28,0.505),u(0.44,0.53),u(0.60,0.455)),  # lateral (Sylvian) fissure
                bez(u(0.52,0.13),u(0.47,0.23),u(0.58,0.29),u(0.50,0.41)),     # central sulcus
                bez(u(0.38,0.165),u(0.32,0.24),u(0.44,0.30),u(0.37,0.40)),    # precentral
                bez(u(0.645,0.16),u(0.60,0.21),u(0.71,0.29),u(0.63,0.385)),   # postcentral
                bez(u(0.70,0.30),u(0.745,0.32),u(0.735,0.385),u(0.685,0.40)), # parietal curl
                bez(u(0.15,0.305),u(0.21,0.245),u(0.29,0.255),u(0.31,0.335)),  # superior frontal
                bez(u(0.105,0.43),u(0.18,0.395),u(0.25,0.455),u(0.30,0.43)),   # inferior frontal
                bez(u(0.72,0.19),u(0.775,0.255),u(0.755,0.335),u(0.83,0.37)),  # parietal
                bez(u(0.875,0.465),u(0.80,0.46),u(0.755,0.405),u(0.69,0.455)), # occipital
                bez(u(0.23,0.615),u(0.33,0.595),u(0.43,0.64),u(0.54,0.585)),   # temporal
                bez(u(0.905,0.575),u(0.81,0.585),u(0.71,0.57),u(0.615,0.61)),  # cerebellum boundary
            ]
            for p in main: stamp(d,p,w)
            for k,y in enumerate((0.635,0.668,0.70)):
                stamp(d,bez(u(0.66,y),u(0.70,y-0.012),u(0.76,y-0.010),u(0.82,y-0.02+0.006*k)),w*0.55)
        return shape, ImageChops.subtract(shape,M(folds))
    return brain
