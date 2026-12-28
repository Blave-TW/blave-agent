"""Drawings made up the way people draw them, on public bars, for check_drawings_alike and check_drawings_ask. Not a test itself.
Gen(df, rng, "careful" | "sloppy").make(kind) → (drawing as `parse` gives it, how it was made) or None when this scene has none."""
import os

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MARKETS = {k: g.drop(columns="market") for k, g in pd.read_csv(os.path.join(ROOT, "tests", "fixtures", "drawn_lines_bars.csv.gz"), comment="#", index_col=0, parse_dates=True).groupby("market")}
LINES = ["rise_lows", "fall_highs", "rise_highs", "fall_lows", "flat_highs", "flat_lows", "one_touch", "level", "zone"]
SHAPES = ["channel", "triangle", "fib_up", "fib_down", "double", "shoulders", "flag"]


def usual(df,a,b): return float(np.median((df["High"]-df["Low"]).to_numpy()[max(0,a):b+1]))
def zigzag(df,m):
    h,l=df["High"].to_numpy(float),df["Low"].to_numpy(float)
    u=pd.Series(h-l).rolling(100,min_periods=20).median().bfill().to_numpy()
    piv=[];up=None;hi=lo=0
    for i in range(1,len(h)):
        if h[i]>h[hi]: hi=i
        if l[i]<l[lo]: lo=i
        if up is not False and h[hi]-l[i]>m*u[i] and hi<i and (up or up is None):
            piv.append((hi,1,h[hi]));up=False;lo=i
        elif up is not True and h[i]-l[lo]>m*u[i] and lo<i and (up is False or up is None):
            piv.append((lo,-1,l[lo]));up=True;hi=i
    return piv
class Gen:
    def __init__(s,df,rng,noise): 
        s.df,s.rng,s.noise=df,rng,noise; s.h=df["High"].to_numpy(float);s.l=df["Low"].to_numpy(float);s.c=df["Close"].to_numpy(float)
        s.zz={m:zigzag(df,m) for m in (3,5,8)}
    def scene(s):
        n=len(s.df); r=s.rng
        T=int(r.integers(450,n-130)); W=int(r.integers(120,260)); m=int(r.choice([3,5,8]))
        s.u=usual(s.df,T-W,T); s.T,s.W=T,W
        s.vis=s.h[T-W:T+1].max()-s.l[T-W:T+1].min()
        return [p for p in s.zz[m] if T-W<=p[0]<=T-2]
    def jx(s,x): return int(round(x+s.rng.normal(0,1 if s.noise=="careful" else 2.5)))
    def jy(s): return float(s.rng.normal(0,0.2 if s.noise=="careful" else 0.5)*s.u)
    def pts(s,ps):
        out=[]
        for i,v in ps:
            i=int(i); ah=max(0,i-s.T); i=max(0,min(i,s.T))
            out.append({"time":str(s.df.index[i]),"price":float(v),"bars_ahead":ah})
        return out
    def line(s,p,q,ext=True):
        """the two ends of a line through two places, ends not on the places: dropped short, run past, run into the future"""
        r=s.rng; m=(q[1]-p[1])/(q[0]-p[0]); span=q[0]-p[0]
        a=s.jx(p[0]-(r.integers(0,6) if r.random()<.4 else 0)); kind=r.random()
        b=q[0] if (not ext or kind<.3) else q[0]+r.uniform(.1,.6)*span if kind<.7 else s.T+r.uniform(.05,.35)*span
        b=s.jx(b); b=min(b,s.T+200)
        if b-a<6: return None
        e1,e2=s.jy(),s.jy()
        return (a,p[1]+m*(a-p[0])+e1),(b,p[1]+m*(b-p[0])+e2)
    def pair(s,P,sg,cond):
        """two pivots of one side a person would join: closes hardly go past the line between them (up to 8% of the bars)"""
        c=[]
        q_=[p for p in P if p[1]==sg]
        for i,p in enumerate(q_):
            for q in q_[i+1:]:
                span=q[0]-p[0]
                if not 12<=span<=170: continue
                n=np.arange(p[0],q[0]+1); at=p[2]+(q[2]-p[2])*(n-p[0])/span
                if (sg*(s.c[n]-at)>0.25*s.u).mean()>.08: continue
                if cond((q[2]-p[2])/s.vis, q[2]-p[2]): c.append((p,q))
        return c[int(s.rng.integers(len(c)))] if c else None
    def make(s,kind):
        P=s.scene(); r=s.rng; T=s.T
        if len(P)<2: return None
        meta={"T":T,"u":s.u,"vis":s.vis}
        D=None
        if kind in("rise_lows","fall_highs","rise_highs","fall_lows","flat_highs","flat_lows"):
            sg=1 if kind.endswith("highs") else -1
            cond={"r":lambda f,d:f>.08,"f":lambda f,d:f<-.08}[kind[0]] if not kind.startswith("flat") else (lambda f,d:abs(f)<=.04)
            pq=s.pair(P,sg,cond)
            if not pq: return None
            L=s.line((pq[0][0],pq[0][2]),(pq[1][0],pq[1][2]))
            if not L: return None
            D=dict(kind="trend",points=s.pts(L)); meta.update(side="high" if sg>0 else "low",last=pq[1][0],seg=L)
        elif kind=="one_touch":          # from one turn to the right, level or a little tilted, touching nothing else
            p=P[int(r.integers(len(P)))]
            if T-p[0]<10: return None
            b=int(r.uniform(p[0]+10,T+30)); tilt=r.uniform(-.06,.06)*s.vis
            n=np.arange(p[0]+3,min(b,T)+1); at=p[2]+tilt*(n-p[0])/(b-p[0])
            if len(n)<5 or (p[1]*(s.c[n]-at)>0).mean()>.05: return None
            L=((s.jx(p[0]),p[2]+s.jy()),(b,p[2]+tilt+s.jy())); 
            if L[1][0]-L[0][0]<6: return None
            D=dict(kind="trend",points=s.pts(L)); meta.update(side="high" if p[1]>0 else "low",last=p[0],seg=L)
        elif kind in("level","zone"):
            p=P[int(r.integers(len(P)))]; y=p[2]+s.jy()
            if kind=="level": D=dict(kind="level",points=s.pts([(min(p[0],T),y)]))
            else:
                w=r.uniform(.6,2.5)*s.u; D=dict(kind="zone",points=s.pts([(p[0],y+w/2),(min(T,p[0]+30),y-w/2)])); meta["w"]=w
            meta.update(price=y,last=p[0],side="high" if s.c[T]<y else "low")
        elif kind=="channel":
            sg=int(r.choice([1,-1])); pq=s.pair(P,sg,lambda f,d:True)
            if not pq: return None
            p,q=pq; n=np.arange(p[0],q[0]+1); at=p[2]+(q[2]-p[2])*(n-p[0])/(q[0]-p[0])
            x=(s.l if sg>0 else s.h)[n]; j=int(np.argmax(sg*(at-x))); off=x[j]-at[j]
            if abs(off)<3*s.u: return None
            L=s.line((p[0],p[2]),(q[0],q[2])); 
            if not L: return None
            if r.random()<.5: pts=[*L,(p[0]+j,x[j]+s.jy())]; g=[L,tuple((i,v+pts[2][1]-(L[0][1]+(L[1][1]-L[0][1])*(pts[2][0]-L[0][0])/(L[1][0]-L[0][0]))) for i,v in L)]
            else:
                M=s.line((p[0],p[2]+off),(q[0],q[2]+off))
                if not M: return None
                pts=[*L,*M]; g=[L,M]
            lo,hi=(g[1],g[0]) if sg>0 else (g[0],g[1])
            D=dict(kind="channel",points=s.pts(pts)); meta.update(low=lo,high=hi,last=q[0],size=abs(off))
        elif kind=="triangle":
            best=[]
            for k in range(len(P)-3):
                z=P[k:k+4]; H=[p for p in z if p[1]>0]; L_=[p for p in z if p[1]<0]
                if len(H)!=2 or len(L_)!=2: continue
                f=lambda q,n:q[0][2]+(q[1][2]-q[0][2])*(n-q[0][0])/(q[1][0]-q[0][0])
                g0,g1=f(H,z[0][0])-f(L_,z[0][0]),f(H,z[3][0])-f(L_,z[3][0])
                if g0>4*s.u and 0<g1<.8*g0: best.append((H,L_))
            if not best: return None
            H,L_=best[int(r.integers(len(best)))]; end=max(H[1][0],L_[1][0])
            def ln(q):
                m=(q[1][2]-q[0][2])/(q[1][0]-q[0][0]); a=s.jx(q[0][0]); b=s.jx(end+r.uniform(0,.25)*(end-q[0][0]))
                return ((a,q[0][2]+m*(a-q[0][0])+s.jy()),(b,q[0][2]+m*(b-q[0][0])+s.jy()))
            u_,d_=ln(H),ln(L_)
            if min(u_[1][0]-u_[0][0],d_[1][0]-d_[0][0])<6: return None
            D=dict(kind="triangle",points=s.pts([*u_,*d_])); meta.update(low=d_,high=u_,last=end,size=max(u_[0][1]-d_[0][1],1e-9),a=min(u_[0][0],d_[0][0]))
        elif kind=="triangle_turns":     # both edges from turn to turn, with other turns on or inside them in between; any such pair, not the longest
            x=lambda q,n:q[0][2]+(q[1][2]-q[0][2])*(n-q[0][0])/(q[1][0]-q[0][0]); c=[]
            for m in (3,5):
                Z=[p for p in s.zz[m] if T-s.W<=p[0]<=T-4]
                E={sg:[(p,q) for i,p in enumerate(Z) for q in Z[i+1:] if p[1]==q[1]==sg and q[0]-p[0]>=15 and all(sg*(z[2]-x((p,q),z[0]))<=.4*s.u for z in Z if z[1]==sg and z[0]>=p[0])] for sg in (1,-1)}
                for H in E[1]:
                    for L_ in E[-1]:
                        a,b=min(H[0][0],L_[0][0]),max(H[1][0],L_[1][0]); w=b-a
                        if max(H[0][0],L_[0][0])-a>.35*w or b-min(H[1][0],L_[1][0])>.35*w or T-b>.4*w: continue
                        g0,g1=x(H,a)-x(L_,a),x(H,b)-x(L_,b)
                        if not (g0>4*s.u and 0<g1<.7*g0): continue
                        if sum(H[0][0]<z[0]<H[1][0] for z in Z if z[1]>0)+sum(L_[0][0]<z[0]<L_[1][0] for z in Z if z[1]<0): c.append((H,L_,g0))
            if not c: return None
            H,L_,g0=c[int(r.integers(len(c)))]
            D=dict(kind="triangle",points=s.pts([(p[0],p[2]) for p in (*H,*L_)])); meta.update(last=max(H[1][0],L_[1][0]),size=g0,a=min(H[0][0],L_[0][0]))
        elif kind in("fib_up","fib_down"):
            sg=1 if kind=="fib_up" else -1; c=[]
            for i,p in enumerate(P):
                for q in P[i+1:]:
                    if p[1]==-sg and q[1]==sg and sg*(q[2]-p[2])>6*s.u and q[0]-p[0]>=5:
                        n=slice(p[0],q[0]+1)      # a person draws from the bottom to the top of the move: both are its extremes
                        if (sg>0 and s.l[n].min()>=p[2]-.2*s.u and s.h[n].max()<=q[2]+.2*s.u) or (sg<0 and s.h[n].max()<=p[2]+.2*s.u and s.l[n].min()>=q[2]-.2*s.u): c.append((p,q))
            if not c: return None
            w=np.array([1+(q[0]-p[0])/50 for p,q in c]); p,q=c[int(r.choice(len(c),p=w/w.sum()))]
            pts=[(s.jx(p[0]),p[2]+s.jy()),(s.jx(q[0]),q[2]+s.jy())]
            if pts[1][0]<=pts[0][0]: return None
            before=s.h[max(0,p[0]-200):p[0]] if sg<0 else s.l[max(0,p[0]-200):p[0]]
            D=dict(kind="fib",points=s.pts(pts)); meta.update(start=pts[0][1],end=pts[1][1],size=abs(pts[1][1]-pts[0][1]),last=q[0],a=pts[0][0],b=pts[1][0],sg=sg)
        elif kind in("double","shoulders","flag"):
            nn={"double":3,"shoulders":5,"flag":5}[kind]; c=[]
            for i in range(len(P)-nn+1):
                z=P[i:i+nn]; sg=-z[0][1]; v=[sg*p[2] for p in z]      # sg=1: starts at a low
                if kind=="double":
                    ht=v[1]-min(v[0],v[2]); ok=abs(v[0]-v[2])<=.25*ht and ht>3*s.u
                elif kind=="shoulders":
                    ht=(v[1]+v[3])/2-v[2]; ok=v[2]<min(v[0],v[4])-.1*ht and abs(v[0]-v[4])<=.5*ht and abs(v[1]-v[3])<=.6*ht
                else: ht=v[1]-v[0]; ok=ht>5*s.u and v[3]<=v[1]+.05*ht and min(v[2],v[4])>=v[1]-.6*ht and z[4][0]-z[1][0]<=4*max(5,z[1][0]-z[0][0])
                if ok:
                    if kind=="double": st=abs(v[0]-v[2])<=.15*ht and (i==0 or sg*P[i-1][2]>v[1])
                    elif kind=="shoulders":
                        nk=v[1]+(v[3]-v[1])*(z[2][0]-z[1][0])/(z[3][0]-z[1][0]); h_=nk-v[2]; st=min(v[0],v[4])-v[2]>=.2*h_ and abs(v[0]-v[4])<=.35*h_ and abs(v[1]-v[3])<=.5*h_
                    else: st=v[3]<=v[1] and min(v[2],v[4])>=(v[0]+v[1])/2 and z[4][0]-z[1][0]<=3*max(z[1][0]-z[0][0],5)
                    c.append((z,sg,ht,bool(st)))
            if not c: return None
            z,sg,ht,st=c[int(r.integers(len(c)))]; meta["strict"]=st
            use=z if kind!="flag" else [z[0],z[1],z[4]]
            pts=[(s.jx(p[0]),p[2]+s.jy()) for p in use]
            if any(b[0]<=a[0] for a,b in zip(pts,pts[1:])): return None
            neck=(z[1][0],z[1][2],0.) if kind=="double" else (z[3][0],z[3][2],(z[3][2]-z[1][2])/(z[3][0]-z[1][0]))
            D=dict(kind=kind,points=s.pts(pts)); meta.update(size=ht,last=use[-1][0],a=pts[0][0],b=pts[-1][0],down=sg<0,neck=neck,stop=(min if sg>0 else max)([z[0][2],z[2][2]]) if kind=="double" else z[4][2],corners=pts)
        if D is None: return None
        D.update(symbol="X:Y",interval=None,tool="sim"); return D,meta
