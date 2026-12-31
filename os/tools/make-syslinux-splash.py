#!/usr/bin/env python3
# Usage: python3 make-syslinux-splash.py ../archiso/syslinux/splash.png
# Original Yutu syslinux splash (640x480): night sky, moon with craters,
# two layers of karst towers. Pure python, no dependencies.
import zlib, struct, math, sys
W,H=640,480; SS=2
def hexc(h): h=h.lstrip('#'); return tuple(int(h[i:i+2],16) for i in (0,2,4))
ink=hexc('0E1420'); cobalt=hexc('1F4E8C'); blue=hexc('6E9BD1'); silver=hexc('C9CED6')
white=hexc('F4F1EA'); jdeep=hexc('2F6B4F'); jade=hexc('5FA37E')
def mix(a,b,t): return tuple(a[i]+(b[i]-a[i])*t for i in range(3))
MX,MY,MR=520,96,50
craters=[(505,80,11),(538,112,8),(530,74,5),(500,116,6),(548,90,4)]
far=[(30,26,95),(95,20,70),(150,30,105),(240,22,80),(300,28,100),(395,24,88),(455,30,110),(545,22,78),(610,26,96)]
near=[(0,30,70),(60,22,55),(120,34,78),(205,24,48),(350,30,66),(430,22,50),(500,34,80),(585,26,58),(640,30,66)]
def ridge(x,peaks,base):
    h=0
    for c,w,a in peaks:
        d=abs(x-c)/w
        h=max(h,a*math.exp(-d**3.2))
    return base-h
def px(x,y):
    # sky gradient
    t=y/H
    col=mix(ink,mix(ink,cobalt,0.55),t**1.6)
    # faint stars (deterministic)
    hsh=(int(x)*73856093 ^ int(y)*19349663) & 0xffffff
    if hsh % 1201 == 0 and y<340: col=mix(col,white,0.7)
    # moon halo + disc
    d=math.hypot(x-MX,y-MY)
    if MR<d<MR*2.2: col=mix(col,blue,0.10*max(0,1-(d-MR)/(MR*1.2)))
    if d<=MR:
        col=silver
        for cx,cy,r in craters:
            dc=math.hypot(x-cx,y-cy)
            if dc<=r: col=mix(silver,ink,0.18+0.08*(dc/r))
            elif dc<=r+1.5: col=mix(silver,white,0.35)
        # soft terminator shading on the left
        col=mix(col,blue,0.25*max(0,(MX-x)/MR)**2)
    # far karst (porcelain cobalt), near karst (jade deep)
    if y>=ridge(x,far,462): col=mix(cobalt,ink,0.35)
    if y>=ridge(x,near,472): col=mix(jdeep,ink,0.25)
    # water line
    if y>=470: col=mix(ink,cobalt,0.3)
    return col
rows=[]
for y in range(H):
    row=bytearray([0])
    for x in range(W):
        acc=[0,0,0]
        for sy in range(SS):
            for sx in range(SS):
                c=px(x+(sx+0.5)/SS,y+(sy+0.5)/SS)
                for i in range(3): acc[i]+=c[i]
        row+=bytes(int(round(v/(SS*SS))) for v in acc)+b'\xff'
    rows.append(bytes(row))
def chunk(t,d): return struct.pack('>I',len(d))+t+d+struct.pack('>I',zlib.crc32(t+d)&0xffffffff)
png=b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',W,H,8,6,0,0,0))+chunk(b'IDAT',zlib.compress(b''.join(rows),9))+chunk(b'IEND',b'')
open(sys.argv[1],'wb').write(png)
