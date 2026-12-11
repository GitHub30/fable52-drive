#!/usr/bin/env python3
"""Place every traffic signal at the far-left corner past its junction (Japanese placement): the first spot beyond
the whole junction that is off every road surface (cross roads and medians included), 0.6-5.1 m outside the
approach's kerb so the arm reaches over the lanes. Works only from the shipped assets (roads.bin, colliders.bin, props.json), rewriting props.json in place;
signals with no free spot (building or another road in the way) keep their position. Positions are visual only:
the simulation keys signals by node. Needs numpy + shapely.
"""
import os, struct, json, math, collections
import numpy as np
R=(os.environ.get('UMEDA_OUT') or os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'web', 'assets', 'map')) + os.sep
def load():
    b=open(R+'roads.bin','rb').read()
    mg,ver,nn,ne,npnt,_=struct.unpack_from('<6I',b,0); o=24
    nodes=[]; 
    for i in range(nn): x,z,f=struct.unpack_from('<ffI',b,o); o+=12; nodes.append((x,z,f))
    edges=[]
    for i in range(ne):
        a,bb,ps,pc,w,l,ow,ms,nm,kl=struct.unpack_from('<4IfIIfII',b,o); o+=40
        edges.append(dict(a=a,b=bb,ps=ps,pc=pc,width=w,lanes=l,oneway=ow,klass=kl))
    pts=np.frombuffer(b,dtype='<f4',count=npnt*2,offset=o).reshape(-1,2)
    for e in edges:
        e['pts']=pts[e['ps']:e['ps']+e['pc']]
        e['len']=float(np.sum(np.linalg.norm(np.diff(e['pts'],axis=0),axis=1)))
    import glob, gzip
    blobs=[open(R+'colliders.bin','rb').read()] if os.path.exists(R+'colliders.bin') else [gzip.open(f).read() for f in sorted(glob.glob(R+'tiles/col_*.bin.gz'))]
    polys=[]
    for c in blobs:
        _,_,pc,ptc=struct.unpack_from('<4I',c,0); o=16
        hdr=[]
        for i in range(pc): hdr.append(struct.unpack_from('<IIf4f',c,o)); o+=28
        cp=np.frombuffer(c,dtype='<f4',count=ptc*2,offset=o).reshape(-1,2)
        for s,n,h,*bb in hdr: polys.append((cp[s:s+n],bb))
    props=json.load(open(R+'props.json'))
    return nodes,edges,polys,props

from shapely.geometry import Point, Polygon
from shapely.strtree import STRtree
from shapely.geometry import LineString
from shapely.ops import unary_union
from shapely.prepared import prep
nodes,edges,polys,props=load()
bl=[Polygon(p).buffer(0.4) for p,_ in polys if len(p)>=3]; bld=STRtree(bl)
inb=lambda c: any(bl[j].contains(Point(*c)) for j in bld.query(Point(*c)))
inc=collections.defaultdict(list)
for k,e in enumerate(edges): inc[e['a']].append(k); inc[e['b']].append(k)
par=list(range(len(nodes)))
def find(x):
    while par[x]!=x: par[x]=par[par[x]]; x=par[x]
    return x
for e in edges:
    if nodes[e['a']][2]&1 and nodes[e['b']][2]&1 and e['len']<26: par[find(e['a'])]=find(e['b'])
cl=collections.defaultdict(list)
for i,n in enumerate(nodes):
    if n[2]&1: cl[find(i)].append(i)
rbuf=[LineString(e['pts']).buffer(e['width']/2+0.4) for e in edges if len(e['pts'])>1]; rtree=STRtree(rbuf)
onroad=lambda c: any(rbuf[j].contains(Point(*c)) for j in rtree.query(Point(*c)))
ok=lambda c: not onroad(c) and not inb(c)
out=json.loads(json.dumps(props)); moved=0; kept=[]
for si,s in enumerate(props['signals']):
    i,k=s['node'],s['edge']; e=edges[k]; P=e['pts'] if e['b']==i else e['pts'][::-1]
    d=P[-1]-P[-2]; d=d/np.linalg.norm(d); left=np.array([d[1],-d[0]])
    p=np.array(nodes[i][:2]); members=cl[find(i)]; mp=np.array([nodes[m][:2] for m in members])
    far=max(float(((mp-p)@d).max()),0)
    # first spot past the whole junction (every road surface, cross roads and medians included) on the kerb side
    pos=None
    for along in np.arange(far+2.0, far+16.0, 0.5):
        for lat in np.arange(e['width']/2+0.6, e['width']/2+5.1, 0.5):
            c=p+d*along+left*lat
            if ok(c): pos=c; break
        if pos is not None: break
    if pos is None:  # crowded corner: nearest free spot around the far-left corner
        c0=p+d*(far+2.0)+left*(e['width']/2+0.6)
        cand=[c0+np.array([dx,dz]) for dx in np.arange(-12,12.5,0.5) for dz in np.arange(-12,12.5,0.5)]
        cand=sorted(cand,key=lambda c: (float((c-p)@d)<far, float(np.sum((c-c0)**2))))  # past the junction first
        pos=next((c for c in cand if ok(c)),None)
    if pos is None: kept.append(si); continue
    nx,nz=round(float(pos[0]),2),round(float(pos[1]),2)
    if (nx,nz)!=(s['x'],s['z']): moved+=1
    out['signals'][si]['x']=nx; out['signals'][si]['z']=nz
print('moved',moved,'kept (no free spot)',kept)
from common import BOUNDS as _B   # a pole pushed past the map edge is dropped (its lights still run in the sim)
out['signals']=[q for q in out['signals'] if _B['minX']<=q['x']<=_B['maxX'] and _B['minZ']<=q['z']<=_B['maxZ']]
json.dump(out,open(R+'props.json','w'),ensure_ascii=False,separators=(',',':'))
