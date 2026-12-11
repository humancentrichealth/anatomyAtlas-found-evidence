"""Wave 70 F02 metrology, adapted from the Wave 62 adult and later joint golden producers.
Copyright (c) 2026 Timothy Charles Holborn
CC BY-NC-ND 4.0 https://creativecommons.org/licenses/by-nc-nd/4.0/
"""
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from math import sin, cos, pi, sqrt, exp, dist, acos, degrees
from pathlib import Path
from struct import unpack_from, iter_unpack
from importlib.util import spec_from_file_location, module_from_spec
import io
import json
import os
import re
import subprocess
import sys
sys.dont_write_bytecode=True


def sha(path):
    with Path(path).open("rb") as stream:
        from hashlib import file_digest
        return file_digest(stream,"sha256").hexdigest()

def native(args, log, check=True):
    if sha(SYNTH) != SYNTH_SHA:
        raise RuntimeError("Pinned Synth executable digest changed")
    env = dict(os.environ,SYNTH_INPUT_ROOT=r"C:\github",SYNTH_OUTPUT_ROOT=str(HERE))
    result = subprocess.run([str(SYNTH),*map(str,args)],cwd=HERE,env=env,
                            capture_output=True,encoding="utf-8",timeout=2400)
    log.write_text(result.stdout+"\n"+result.stderr,encoding="utf-8")
    if check and result.returncode:
        raise RuntimeError(f"Pinned Synth failed ({result.returncode}), see {log}")
    return result

def invoke(name, operation, args):
    return f'let {name} = capability.invoke("hypermedia.{operation}", {args});'

def source(blocks, resources, inputs=()):
    files=[f'{{key:"{filename}",resource:{resource}}}' for filename,resource in resources.items()]
    files += [f'{{key:"{name}",kind:"{kind}",input:"{name}"}}' for name,kind in inputs]
    return "\n".join([*blocks,"let mut asset = {files:["+",\n".join(files)+"]};",""])

def preflight(vibe):
    denied = r'boolean_3d"\s*,\s*\{[^}]*op\s*:\s*"union"|seal_leaf_assembly_10d|compile_vertebrate_anatomy_10d|import_mesh|fovea_cutter|scale\s*:\s*\[\s*-\d'
    if re.search(denied,vibe):
        raise RuntimeError("Generated Vibe contains a forbidden operation")

def execute_vibe(folder,vibe,out,inputs=()):
    folder.mkdir(parents=True,exist_ok=True)
    preflight(vibe)
    file=folder/"source.vibe"
    if file.exists() and file.read_text(encoding="utf-8") != vibe:
        raise RuntimeError(f"Retain existing source and use a new run: {file}")
    if (folder/out).exists():
        if not (folder/"export").is_dir():
            raise RuntimeError(f"Existing native bundle lacks its export: {folder/out}")
        return
    file.write_text(vibe,encoding="utf-8")
    args=["produce","--profile","files","--quality-profile","production16","--source",file]
    for key,kind,path in inputs:
        args.extend(["--input",key,kind,path])
    native([*args,"--out",folder/out,"--export-dir",folder/"export"],folder/"produce.log")

def inspect_leaf(path):
    raw = path.read_bytes()
    if raw[:6] != b"10d\0\2\0":
        raise RuntimeError(f"Expected v2 10D: {path}")
    table, count = unpack_from("<II", raw, 56)
    sections = {}
    for row in range(table, table + count*24, 24):
        offset, length = unpack_from("<II", raw, row+4)
        sections[raw[row]] = raw[offset:offset+length]
    identity = sections[15]
    typed = {unpack_from("<H", identity, row+8)[0]
             for row in range(112, len(identity), 48)}
    mesh = sections[1]
    flags, vertices, triangles = unpack_from("<HxxII", mesh)
    end = 40 + 6*vertices
    points = list(iter_unpack("<HHH", mesh[40:end]))
    faces = [tuple(points[index] for index in tri)
             for tri in iter_unpack("<HHH" if flags & 1 else "<III", mesh[end:])]
    edges = Counter()
    directed = Counter()
    incident = defaultdict(list)
    for index, (a, b, c) in enumerate(faces):
        for vertex in (a, b, c):
            incident[vertex].append(index)
        for edge in ((a,b), (b,c), (c,a)):
            edges[tuple(sorted(edge))] += 1
            directed[edge] += 1
    pending = set(range(len(faces)))
    shells = []
    while pending:
        active = [pending.pop()]
        six_volume = 0
        size = 0
        while active:
            i = active.pop()
            a, b, c = faces[i]
            size += 1
            six_volume += (a[0]*(b[1]*c[2]-b[2]*c[1])
                           - a[1]*(b[0]*c[2]-b[2]*c[0])
                           + a[2]*(b[0]*c[1]-b[1]*c[0]))
            for point in (a, b, c):
                for neighbor in incident[point]:
                    if neighbor in pending:
                        pending.remove(neighbor)
                        active.append(neighbor)
        shells.append({"triangles": size, "signedSixVolumeQuantized": six_volume})
    return {
        "meshTriangles": triangles, "meshVertices": vertices,
        "coordinateWeldedVertices": len(set(points)), "coordinateWeldedEdges": len(edges),
        "coordinateWeldedEulerCharacteristic": len(set(points))-len(edges)+triangles,
        "hasHolo": 0x306 in typed, "hasSdfb": 0x307 in typed and 0x18 in sections,
        "hasCbld": 0x305 in typed, "hasSkl2": 0x10 in sections, "hasAref": 0x301 in typed,
        "boundaryEdges": sum(n == 1 for n in edges.values()),
        "nonmanifoldEdges": sum(n > 2 for n in edges.values()),
        "unbalancedEdges": sum(directed[a,b] != directed[b,a] for a,b in edges),
        "degenerateFaces": sum(len(set(face)) < 3 for face in faces),
        "shells": sorted(shells, key=lambda shell: abs(shell["signedSixVolumeQuantized"]), reverse=True),
    }

def save(path, data):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps({**RIGHTS,**data},indent=2)+"\n",encoding="utf-8")

def sha_mesh(path):
    raw=path.read_bytes()
    table,count=unpack_from("<II",raw,56)
    for row in range(table,table+count*24,24):
        if raw[row]==1:
            offset,length=unpack_from("<II",raw,row+4)
            return sha256(raw[offset:offset+length]).hexdigest()
    raise RuntimeError(f"No inline mesh in {path}")

def decode_geometry(path):
    raw=path.read_bytes()
    table,count=unpack_from("<II",raw,56)
    entry=next(row for row in range(table,table+count*24,24) if raw[row]==1)
    offset,length=unpack_from("<II",raw,entry+4)
    mesh=raw[offset:offset+length]
    flags,_,nv,nt,*bounds=unpack_from("<HHII6f",mesh)
    end=40+nv*6
    coords=[tuple(lo+(hi-lo)*k/65535 for lo,hi,k in zip(bounds[:3],bounds[3:],vertex))
            for vertex in iter_unpack("<HHH",mesh[40:end])]
    faces=list(iter_unpack("<HHH" if flags&1 else "<III",mesh[end:]))
    if len(faces)!=nt:
        raise RuntimeError(f"Unexpected section mesh layout for {path}")
    return coords,faces

def section_contours(mesh, plane):
    points, faces = mesh
    distances=[sum(a*b for a,b in zip(p,plane))+plane[3] for p in points]
    pivot=max(range(3),key=lambda i:abs(plane[i]))
    u,v=[i for i in range(3) if i != pivot]
    links=defaultdict(set)
    for a,b,c in faces:
        cross=[]
        for i,j in ((a,b),(b,c),(c,a)):
            di,dj=distances[i],distances[j]
            if (di < 0)==(dj < 0):
                continue
            t=di/(di-dj)
            cross.append(tuple(round(points[i][k]+t*(points[j][k]-points[i][k]),8) for k in (u,v)))
        if len(cross)==2 and cross[0] != cross[1]:
            a,b=cross
            links[a].add(b)
            links[b].add(a)
    if any(len(adj)!=2 for adj in links.values()):
        raise ValueError("Non-closed section intersection")
    unseen=set(links)
    rings=[]
    while unseen:
        first=unseen.pop()
        ring=[first]
        prev,current=first,min(links[first])
        while current != first:
            unseen.remove(current)
            ring.append(current)
            prev,current=current,next(p for p in links[current] if p!=prev)
        rings.append(ring)
    def inside(point, ring):
        x,y=point
        return sum((a[1]>y)!=(b[1]>y) and x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0]
                   for a,b in zip(ring,ring[1:]+ring[:1]))%2
    results=[]
    for ring in rings:
        nested=sum(inside(ring[0],other) for other in rings if other is not ring)%2==1
        area=abs(sum(a[0]*b[1]-b[0]*a[1] for a,b in zip(ring,ring[1:]+ring[:1])))/(2*abs(plane[pivot]))
        mins=[min(p[k] for p in ring) for k in range(2)]
        maxs=[max(p[k] for p in ring) for k in range(2)]
        results.append(dict(enclosedPositiveContour=nested,areaM2=area,
                            axes=[u,v],boundsM=[mins,maxs],vertices=len(ring)))
    return sorted(results,key=lambda row:-row["areaM2"])

def pin(path):
    return {"path":path.resolve().as_posix(),"sha256":sha(path),"bytes":path.stat().st_size}

def write_doc(run, name, content):
    path=run/name
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(content,encoding="utf-8")

def read_cbor(stream):
    # QBDL v1 writes a definite-length CBOR footer.
    def take(count):
        data = stream.read(count)
        if len(data) != count:
            raise ValueError("Truncated CBOR footer")
        return data

    header = take(1)[0]
    kind, extra = divmod(header, 32)
    if extra >= 28:
        raise ValueError("Unsupported CBOR header")
    value = extra if extra < 24 else int.from_bytes(take(1 << (extra - 24)), "big")
    if kind == 0:
        return value
    if kind == 1:
        return -1 - value
    if kind == 2:
        return take(value)
    if kind == 3:
        return take(value).decode("utf-8")
    if kind == 4:
        return [read_cbor(stream) for _ in range(value)]
    if kind == 5:
        return {read_cbor(stream): read_cbor(stream) for _ in range(value)}
    if kind == 7 and extra in (20, 21, 22):
        return {20: False, 21: True, 22: None}[extra]
    raise ValueError("Unsupported CBOR type in package index")

def verify_hmc_members(bundle, export, names):
    """Verify native bundle contents against their indexed and exported bytes."""
    verified = {}
    with bundle.open("rb") as stream:
        header = stream.read(64)
        version, flags, count, start, size, total = unpack_from("<HHIQQQ", header, 4)
        if header[:4] != b"QBDL" or version != 1 or total != bundle.stat().st_size or start+size != total:
            raise RuntimeError(f"Invalid QBDL bundle structure: {bundle}")
        stream.seek(start)
        index = io.BytesIO(stream.read(size))
        rows = read_cbor(index)
        entries = {row["key"]:row for row in rows}
        if count != len(entries) or index.tell() != size:
            raise RuntimeError(f"Invalid QBDL member index: {bundle}")
        for name in names:
            key = "outputs/" + name
            row = entries[key]
            offset,length = row["offset"],row["length"]
            if offset < 64 or offset%(4096 if flags & 1 else 64) or offset+length > start:
                raise RuntimeError(f"Invalid QBDL member extent: {key}")
            stream.seek(offset)
            data = stream.read(length)
            digest = sha256(data).hexdigest()
            if digest != bytes(row["sha256"]).hex() or digest != sha(export/name):
                raise RuntimeError(f"QBDL member digest mismatch: {key}")
            verified[key] = digest
    return verified

def vibe_data(obj):
    return re.sub(r'"([A-Za-z_][A-Za-z_0-9]*)":', r'\1:', json.dumps(obj,separators=(",",":")))

def sq(value):
    return json.dumps(value,ensure_ascii=False)

def claim(iri, predicate, obj):
    return f"<{iri}> {predicate} {obj} .\n"

def q_hash(iri):
    value=0xcbf29ce484222325
    for char in iri.encode("utf-8"):
        value=((value^char)*0x100000001b3)&0xffffffffffffffff
    return value&0x0fffffffffffffff

def decode_field(field):
    from itertools import product
    from functools import lru_cache
    raw=field.read_bytes()
    version,encoding,count=unpack_from("<HBxI",raw,4)
    if raw[:4]!=b"SDFB" or version not in (2,3) or encoding!=1:
        raise ValueError("Unrecognized native sparse signed field")
    origin=unpack_from("<3f",raw,12)
    basis=unpack_from("<3f",raw,24)
    scale=unpack_from("<f",raw,36)[0]
    stride=(len(raw)-64)//count
    bricks={}
    for byte in range(64,len(raw),stride):
        x,y,z,level=unpack_from("<IIIB",raw,byte)
        bricks[(level,x,y,z)]=byte+64
    top=max(row[0] for row in bricks)
    shape=tuple((n*8-1)*2**top+1 for n in unpack_from("<3I",raw,40))
    spacing=tuple(d/2**top for d in basis)
    @lru_cache(maxsize=180000)
    def sdf(index,level=top):
        x,y,z=index
        key=(level,x//8,y//8,z//8)
        if key in bricks:
            return unpack_from("<h",raw,bricks[key]+2*(x%8+8*(y%8)+64*(z%8)))[0]*scale
        if level==0:
            return 32767*scale
        axes=[[(v//2,1.)] if not v%2 else [(v//2,.5),(v//2+1,.5)] for v in index]
        return sum(wx*wy*wz*sdf((i,j,k),level-1) for (i,wx),(j,wy),(k,wz) in product(*axes))
    def metres(p):
        return tuple(o+i*d for i,o,d in zip(p,origin,spacing))
    def index(p):
        return tuple(max(0,min(n-1,round((w-o)/d))) for w,o,d,n in zip(p,origin,spacing,shape))
    return shape, spacing, sdf, metres, index

def flood_14(start, shape, signed, metres, permitted=lambda p:True, target=None):
    from collections import deque
    from itertools import product
    if signed(start)<=0:
        raise RuntimeError(f"Signed flood seed is not positive: {metres(start)}")
    axial=[tuple(sign*j for j in edge) for edge in product((0,1),repeat=3) if any(edge) for sign in (-1,1)]
    queued=deque((start,)); prev={start:None}
    boundary=False
    while queued:
        point=queued.popleft()
        boundary|=any(i in (0,n-1) for i,n in zip(point,shape))
        if point==target:
            path=[point]
            while prev[path[-1]] is not None:
                path.append(prev[path[-1]])
            return dict(reachedTarget=True,visited=len(prev),pathM=[metres(p) for p in path[::-1]])
        for edge in axial:
            candidate=tuple(i+d for i,d in zip(point,edge))
            if (candidate not in prev and all(0<=i<n for i,n in zip(candidate,shape))
                    and permitted(metres(candidate)) and signed(candidate)>0):
                prev[candidate]=point
                queued.append(candidate)
    pts=[metres(p) for p in prev]
    extrema=[tuple(f(p[c] for p in pts) for c in range(3)) for f in (min,max)]
    return dict(reachedTarget=False,visited=len(prev),boundaryEscape=boundary,boundsM=extrema)

def bind(run, pairs):
    bindings=[]
    for key,kind,path in pairs:
        alias=f"bound-{len(bindings)}"+Path(key).suffix
        bindings.append((key,kind,alias,path))
    blocks=HEADER.copy()
    files=[f'{{key:{sq(key)},kind:{sq(kind)},input:{sq(alias)}}}' for key,kind,alias,_ in bindings]
    vibe="\n".join([*blocks, "let mut asset = {files:["+",\n".join(files)+"]};",""])
    execute_vibe(run,vibe,SLUG+".hmc",[(a,k,p) for _,k,a,p in bindings])
    return [row[0] for row in bindings]

HERE=Path(__file__).resolve().parent
REPO=Path('C:/github/anatomy')
SYNTH=Path('C:/github/synth/target-prod/debug/synth.exe')
SYNTH_SHA='8f482ddbda9bf10644d927b88e6f6a25159f6f4ace2f8bcd087a06382a177e04'
SLUG='f02-evidentiary-provenance-reference-coordinate-frames-and-metrological-uncertainty-calibration-envelope-skl2'
ASSET='urn:qualia:anatomy:medical-atlas:foundation:adult-reference:'+SLUG+':r2'
JOB='FOUND-EVIDENCE'
PRODUCER='w70-p8-found-evidence-rights-frames'
WALL=ASSET+'#fixture-wall'
CAVITIES={name:ASSET+f'#metrological-{name}-reference-datum-cavity' for name in ('cranial','pelvic')}
SEEDS={'cranial':(0.,0.090,0.031),'pelvic':(0.058,-0.086,-0.017)}
SECTIONS={
 'midsagittal-metrological-datum':('cranial',(1.,0.,0.,0.)),
 'coronal-affine-calibration-plane':('pelvic',(0.,0.,1.,0.)),
 'axial-uncertainty-envelope':('cranial',(0.,1.,0.,-0.090)),
}
RIGHTS={'copyright':'Copyright (c) 2026 Timothy Charles Holborn','license':'CC BY-NC-ND 4.0','licenseUrl':'https://creativecommons.org/licenses/by-nc-nd/4.0/'}
HEADER=['// '+RIGHTS['copyright'],'// '+RIGHTS['license']+' '+RIGHTS['licenseUrl'],'requires [capability("capability.invoke")];']
F02=REPO/'working/medical-atlas/packet-receipts/F02.json'
LAW='https://www.legislation.gov.au/C2004A04858/latest/text'
MEMBER='outputs/'+SLUG+'.10d'

def ring(y,rx,rz,cx=0.,cz=0.,exponent=1.,key=0.):
    def power(t):
        return (1 if t>=0 else -1)*abs(t)**exponent
    points=[]
    for step in range(96):
        t=2*pi*step/96
        scale=1+key*(cos(4*t)+.48*sin(3*t))
        points.append([round(cx+rx*power(cos(t))*scale,8),y,round(cz+rz*power(sin(t))*scale,8)])
    return points

def body_geometry():
    rows=HEADER.copy()
    stations=[
     (-.184,.100,.072,0.,-.005,.56,.014),(-.178,.118,.085,0.,-.005,.55,.014),
     (-.164,.120,.087,0.,-.005,.55,.014),(-.153,.115,.081,0.,-.004,.55,.016),
     (-.139,.110,.079,0.,-.003,.58,.012),(-.115,.111,.076,0.,-.002,.59,.012),
     (-.084,.108,.077,0.,-.002,.61,.013),(-.055,.107,.077,0.,-.001,.63,.012),
     (-.029,.099,.070,0.,0.,.61,.016),(-.011,.089,.058,-.006,0.,.66,.016),
     (.010,.089,.058,-.006,0.,.66,.016),(.026,.098,.067,-.004,0.,.62,.016),
     (.052,.112,.074,-.003,.001,.58,.014),(.079,.117,.077,0.,.002,.58,.017),
     (.110,.117,.078,0.,.003,.57,.015),(.137,.117,.079,0.,.004,.57,.015),
     (.151,.124,.087,0.,.004,.55,.012),(.165,.124,.088,0.,.004,.55,.012),
     (.179,.119,.086,0.,.004,.55,.013),(.185,.103,.073,0.,.004,.56,.013)]
    rows.append(invoke("housing","manifold.loft","{sections:"+json.dumps([ring(*r) for r in stations])+
                      ',interpolation:"linear",caps:true}'))
    for name,(cx,cy,cz) in SEEDS.items():
        rx,rz,half=(.062,.025,.043) if name=="cranial" else (.042,.031,.043)
        levels=[(-1.,.61),(-.92,.78),(-.77,.95),(-.57,1.),(-.2,1.),(.2,1.),(.57,1.),(.77,.95),(.92,.78),(1.,.61)]
        rings=[ring(round(cy+half*d,8),round(rx*f,8),round(rz*f,8),cx,cz,.76) for d,f in levels]
        rows.append(invoke(name+"_void","manifold.loft","{sections:"+json.dumps(rings)+',interpolation:"linear",caps:true}'))
    rows.append(invoke("cranial_cut","manifold.boolean_3d",'{a:housing,b:cranial_void,op:"difference"}'))
    rows.append(invoke("wall_mesh","manifold.boolean_3d",'{a:cranial_cut,b:pelvic_void,op:"difference"}'))
    return rows

def rig_entries():
    addresses=[(ASSET,None),(ASSET+'#voxel-lattice',0),(ASSET+'#fixture-metre-frame',0),
               (ASSET+'#cranial-reference-frame',2),(ASSET+'#pelvic-reference-frame',2),
               (CAVITIES['cranial'],3),(CAVITIES['pelvic'],4),(ASSET+'#uncertainty-model',2)]
    return [dict(iri=iri,swing_twist_rad=[0,0,0,0],**({'parent':parent} if parent is not None else {}))
            for iri,parent in addresses]

def leaf(name):
    return HERE/("seal-"+name)/"export"/(name+"-section-source.10d")

def seal(name):
    rows=body_geometry()
    dims=56 if name=='cranial' else 48
    refinement=',refinement_bounds:[[0.009,-0.135,-0.051],[0.105,-0.035,0.017]]' if name=='pelvic' else ''
    rows.append(invoke("sealed","manifold.seal_sdf_brick_10d",
      f'{{mesh:wall_mesh,entity_iri:"{ASSET}",wall_iri:"{WALL}",lumen_iri:"{CAVITIES[name]}",resolution:{dims},padding:0.004,narrow_band_voxels:4.0{refinement}}}'))
    results={name+"-section-source.10d":"sealed.asset",name+".sdfb":"sealed.field"}
    if name=="cranial":
        rows.append(invoke("rigged","kinetics.compile_skl2_rig","{source:sealed.asset,joints:"+vibe_data(rig_entries())+"}"))
        results.update({SLUG+".10d":"rigged.container_10d",SLUG+".sdfb":"sealed.field"})
    execute_vibe(HERE/("seal-"+name),source(rows,results),name+".hmc")

if __name__=="__main__" and sys.argv[1]=="seal":
    with ThreadPoolExecutor() as pool:
        list(pool.map(seal,CAVITIES))

F02_ROOT=REPO/'working/medical-atlas/packet-work/F02'
UDHR='https://www.un.org/en/about-us/universal-declaration-of-human-rights'
ICESCR='https://2covenants.ohchr.org/About-ICESCR.html'
NS='https://schema.qualiadb.org/medical-atlas#'
NOTICE="# "+RIGHTS['copyright']+"\n# "+RIGHTS['license']+" "+RIGHTS['licenseUrl']+"\n"
MODEL=ASSET+'#fixture-voxel-metrology'
RECEIPT=ASSET+'#F02-reference-intake'
def cuts():
    blocks=HEADER.copy()
    pairs=[]
    outputs={}
    for name,(scope,plane) in SECTIONS.items():
        v=name.replace('-','_')
        blocks.append(invoke(v,"manifold.configure_interactive_cutaway",
                     "{source:"+sq(scope+".10d")+",plane_abcd:"+json.dumps(plane)+"}"))
        outputs["sections/"+name+".json"]=v+".descriptor"
    pairs=[(scope+".10d","10d",leaf(scope)) for scope in CAVITIES]
    execute_vibe(HERE/"native-cuts",source(blocks,outputs),"sections.hmc",pairs)

def inspect_cuts():
    result={}
    for name,(scope,plane) in SECTIONS.items():
        path=HERE/"native-cuts/export/sections"/(name+".json")
        doc=json.loads(path.read_bytes())
        contours=section_contours(decode_geometry(leaf(scope)),plane)
        positive=[row for row in contours if row["enclosedPositiveContour"]]
        group={str(row["surface_region"]):row["iri"] for row in doc["pick_groups"]}
        if len(positive)!=1 or doc["cut_wall_triangles"]<200 or doc["lumen_triangles"]<350 or group.get("1")!=WALL or group.get("2")!=CAVITIES[scope] or doc["source_sha256"]!=sha(leaf(scope)):
            raise ValueError(f"Native cut does not identify a single datum cavity: {name}; {doc}; {positive}")
        result[name]=dict(registeredSource=pin(leaf(scope)),plane=plane,descriptor=pin(path),
           wallTriangles=doc["cut_wall_triangles"],lumenTriangles=doc["lumen_triangles"],pickIRIs=group,
           positiveContour=positive[0],otherContours=[row for row in contours if row not in positive])
    return result

def f02_provenance():
    receipt=json.loads(F02.read_bytes())
    if receipt["status"]!="passed" or receipt["packet"]!="F02":
        raise RuntimeError("The retained F02 reference-intake decision changed")
    refs={}
    for row in (*receipt["outputs"],*receipt["checks"].values()):
        path=REPO/row["path"]
        if sha(path)!=row["sha256"]:
            raise RuntimeError(f"F02 intake witness changed: {path}")
        refs[path.name]=pin(path)
    scope=json.loads((F02_ROOT/"reference-intake-v2.json").read_bytes())
    observations=json.loads((F02_ROOT/"frame-evidence-v2/frame-observations.json").read_bytes())
    for data in observations["boneArtifacts"].values():
        if sha(REPO/data["cachedPath"])!=data["sha256"]:
            raise RuntimeError("Original cached anatomical comparison bytes changed")
    if len(scope["sources"])!=7:
        raise RuntimeError("F02 seven reference artifact decisions changed")
    for row in scope["sources"]:
        attribution=row["attributionEvidence"]
        path=REPO/attribution["path"]
        if sha(path)!=attribution["sha256"] or row["productionInputsAllowed"] or row["disposition"]!="reference-only":
            raise RuntimeError("F02 attribution or reference eligibility mismatch")
        refs[path.name]=pin(path)
    return {"intakeReceipt":pin(F02),"verifiedReviewedRecords":refs,"sourceEntries":scope["sources"],
            "comparisonScope":scope["purpose"],"noThirdPartyGeometryInFixture":True},observations

def model_metadata(run,measurements,provenance,sections):
    run.mkdir(parents=True,exist_ok=True)
    fixture=measurements["syntheticAffine"]
    prefix=NOTICE+f"@prefix a: <{NS}> .\n@prefix dct: <http://purl.org/dc/terms/> .\n"
    triples=[prefix,claim(ASSET,"a","a:MetrologicalFixture"),claim(ASSET,"dct:creator",sq("Timothy Charles Holborn")),
        claim(ASSET,"dct:rights",sq(RIGHTS["copyright"])),claim(ASSET,"dct:license","<"+RIGHTS["licenseUrl"]+">"),
        claim(ASSET,"a:legalContext","<"+LAW+">"),claim(ASSET,"a:authorRightsContext","<"+UDHR+">"),
        claim(ASSET,"a:authorRightsContext","<"+ICESCR+">"),
        claim(ASSET,"a:evidenceScope",sq("Engineering process provenance and rights attribution. Admissibility and clinical registration are independently governed.")),
        claim(ASSET,"a:hasCalibration","<"+MODEL+">"),claim(ASSET,"a:referenceIntake","<"+RECEIPT+">"),
        claim(RECEIPT,"a:intakeReceiptDigest",sq(provenance["intakeReceipt"]["sha256"])),
        claim(RECEIPT,"a:intakeScope",sq(provenance["comparisonScope"])),
        claim(RECEIPT,"a:assemblyUse",sq("Reference comparison only. Third-party volumes, geometry and tracing excluded from the phantom.")),
        claim(MODEL,"a","a:VoxelToMetreCalibration"),claim(MODEL,"a:metreUnit","<http://qudt.org/vocab/unit/M>"),
        claim(MODEL,"a:voxelConvention",sq(fixture["voxelIndexConvention"]))]
    for index,row in enumerate(fixture["voxelToFixtureMetres"]):
        triples.append(claim(MODEL,"a:affineRow"+str(index),sq(json.dumps(row,separators=(",",":")))))
    for index,row in enumerate(fixture["propagatedCovarianceM2"]):
        triples.append(claim(MODEL,"a:covarianceRow"+str(index),sq(json.dumps(row,separators=(",",":")))))
    for k in ('expandedComponentUncertaintyM','halfVoxelDeterministicAxisEnvelopeM','coverageScope'):
        triples.append(claim(MODEL,"a:"+k,sq(json.dumps(fixture[k],ensure_ascii=False))))
    for ref,item in provenance["verifiedReviewedRecords"].items():
        subject=RECEIPT+'-'+ref.rsplit('.',1)[0]
        triples.extend((claim(RECEIPT,"a:reviewedRecord","<"+subject+">"),claim(subject,"a:sha256",sq(item["sha256"]))))
    for row in provenance["sourceEntries"]:
        iri=row["graphId"]
        source=row.get("verifiedFileRecord",{}).get("source",row["source"])
        digest=row.get("sha256") or row["verifiedFileRecord"]["sha256"]
        triples.extend((claim(RECEIPT,"a:referenceArtifact","<"+iri+">"),
          claim(iri,"dct:source","<"+source+">"),claim(iri,"a:sha256",sq(digest)),
          claim(iri,"a:sourceSPDX",sq(row["spdxLicense"])),claim(iri,"a:permittedUse",sq(row["permittedAtlasUse"])),
          claim(iri,"a:attributionEvidenceDigest",sq(row["attributionEvidence"]["sha256"])),
          claim(iri,"a:productionInputsAllowed","false"),claim(iri,"a:nativeFrameDescription",sq(row["nativeFrame"]))))
    for key,datum in measurements["originalF02SourceFrames"].items():
        iri=ASSET+"#f02-"+key.lower().replace('_','-')
        triples.extend((claim(RECEIPT,"a:sourceLocalFrame","<"+iri+">"),claim(iri,"a:sourceEvidence","<"+datum["sourceId"]+">"),
           claim(iri,"a:sha256",sq(datum["sourceSha256"])),claim(iri,"a:registrationStatus",sq("Source-local LPS replay only")),
           claim(iri,"a:sourceVoxelToLPSMetres",sq(json.dumps(datum["voxelToLpsMetres"],separators=(",",":"))))))
    labels={"cranial":("fma9644","UBERON_0013411"),"pelvic":("fma9738","UBERON_0008203")}
    for key,iri in CAVITIES.items():
        fma,uberon=labels[key]
        measured=measurements["nativeDatums"][key]
        triples.extend((claim(iri,"a","a:PhysicalPhantomVoid"),claim(ASSET,"a:datumCavity","<"+iri+">"),
           claim(iri,"a:anatomicalReferenceAnalogue","<http://purl.org/sig/ont/fma/"+fma+">"),
           claim(iri,"a:anatomicalReferenceAnalogue","<http://purl.obolibrary.org/obo/"+uberon+">"),
           claim(iri,"a:metreFrameCentre",sq(json.dumps(SEEDS[key],separators=(",",":")))),
           claim(iri,"a:physicallyMeasuredAxisSpansMetres",sq(json.dumps([r["measuredSpanM"] for r in measured["spanMeasurements"]])))))
    for slot,node in enumerate(rig_entries()):
        triples.append(claim(node["iri"],"a:skl2Slot",str(slot)))
    for key,data in sections.items():
        iri=ASSET+"#"+key
        triples.extend((claim(iri,"a:planeCoefficients",sq(json.dumps(data["plane"]))),
           claim(iri,"a:sourceDigest",sq(data["registeredSource"]["sha256"])),
           claim(iri,"a:pickCavity","<"+data["pickIRIs"]["2"]+">")))
    write_doc(run,"element.n3","\n".join(triples))
    write_doc(run,"authorship.n3",prefix+claim(ASSET,"dct:creator",sq("Timothy Charles Holborn"))+
              claim(ASSET,"dct:license","<"+RIGHTS["licenseUrl"]+">"))
    write_doc(run,"element.shacl.ttl",prefix+'''@prefix sh: <http://www.w3.org/ns/shacl#> .
a:CalibrationShape a sh:NodeShape ; sh:targetClass a:VoxelToMetreCalibration ; sh:property a:AffineRow, a:Uncertainty .
a:AffineRow a sh:PropertyShape ; sh:path a:affineRow0 ; sh:minCount 1 ; sh:maxCount 1 .
a:Uncertainty a sh:PropertyShape ; sh:path a:expandedComponentUncertaintyM ; sh:minCount 1 ; sh:maxCount 1 .
''')
    write_doc(run,"element.shex",NOTICE+f"""PREFIX a: <{NS}>
PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
a:Calibration {{ a:metreUnit IRI ; a:affineRow0 xsd:string ; a:affineRow1 xsd:string ; a:affineRow2 xsd:string ; a:affineRow3 xsd:string ; a:expandedComponentUncertaintyM xsd:string }}
""")
    manifest=[NOTICE.rstrip(),"schema: yaml-ld-q42/v2",f"id: {sq(ASSET)}","strata:"]
    for name,label in zip(("L0","L1","L2","L3","L4","L5","L6QuantumPhysics"),
       ("Measured synthetic datum-solid geometry","Native SKL2 frame identities","Closed phantom compartments and SDFB witnesses",
        "Molecular modeling outside fixture scope","Biology confined to reference labels","F02 public source-intake provenance","Quantum modeling outside fixture scope")):
        manifest.append(f"  {name}: {sq(label)}")
    write_doc(run,"manifest.q42.yaml","\n".join(manifest)+"\n")
    write_doc(run,"species.md",NOTICE.replace("# ","")+f"""
# F02 metrological reference solid

The closed cranial and pelvic voids are engineered calibration chambers in an original synthetic fixture. The sealed source measures the cavity bounds and centre-line intercepts in metres. The names identify the reference roles. FMA and UBERON are anatomical comparison labels. The actual third-party CT grids, meshes, and atlas templates remain reference-intake evidence with the original rights and scope.

The fixture's anisotropic voxel-to-metre transform includes a 15-degree in-plane rotation and two small Z-to-plane shears. The runtime propagates the declared independent index/frame uncertainties using the full covariance and checks the deterministic half-voxel envelope. That uncertainty is a teaching model. The raster and triangle-level native measurements have separate resolution and numerical errors.

The F02 observations supply source-local RAS/LPS conversions and occupied-label bounds only. Their provenance reveals what was accepted for isolated reference comparison. This package establishes no patient, population, or cross-source registration, clinical calibration, or legal admissibility decision.

The Evidence Act 1995 (Cth), sections 146 and 147, is recorded as provenance context for process-produced evidence. Its conditions apply independently of the technical hash tests. Human-rights attribution follows UDHR Article 27(2) and ICESCR Article 15(1)(c).

- [Federal Register of Legislation]({LAW})
- [United Nations Universal Declaration of Human Rights]({UDHR})
- [OHCHR International Covenant on Economic, Social and Cultural Rights]({ICESCR})
""")
    for stem in ("element",SLUG):
        if not (run/(stem+".q42")).exists():
            native(["compile","--source",run/"element.n3","--out",run/(stem+".q42"),"--format","n3"],run/("compile-"+stem+".log"))

def ontology(run):
    refs=[("cranial-fma","FMA/fma.q42","http://purl.org/sig/ont/fma/fma9644","cranial"),
      ("pelvic-fma","FMA/fma.q42","http://purl.org/sig/ont/fma/fma9738","pelvic"),
      ("cranial-uberon","uberon/uberon.q42","http://purl.obolibrary.org/obo/UBERON_0013411","cranial"),
      ("pelvic-uberon","uberon/uberon.q42","http://purl.obolibrary.org/obo/UBERON_0008203","pelvic")]
    checked={}
    for name,path,iri,term in refs:
        vault=Path("C:/github/ontology/biomedical")/path
        query=f"SELECT ?label WHERE {{ <{iri}> <http://www.w3.org/2000/01/rdf-schema#label> ?label }}"
        report=native(["sparql","--vault",vault,"--query",query,"--format","json","--limit",8],run/("ontology-"+name+".log"))
        labels=[row["?label"] for row in json.loads(report.stdout)["bindings"]]
        if not any(term in label.lower() for label in labels):
            raise ValueError(f"Failed comparison ontology: {name} {labels}")
        checked[name]=dict(iri=iri,labels=labels,vault=pin(vault))
    return checked

def context():
    rows=body_geometry()
    outputs={}
    for name,(scope,plane) in SECTIONS.items():
        normal=plane[:3]; origin=[-plane[3]*v for v in normal]
        key=name.replace("-","_")
        args="{mesh:wall_mesh,plane_origin:"+json.dumps(origin)+",plane_normal:"+json.dumps(normal)+",clear_outer:true,fill_cap:false}"
        rows.append(invoke("clipped_"+key,"manifold.bisect_plane",args))
        rows.append(invoke("render_"+key,"manifold.compile_10d",f'{{mesh:clipped_{key},entity_iri:"{ASSET}#{name}-open-display"}}'))
        outputs[name+".10d"]="render_"+key
    execute_vibe(HERE/"section-views",source(rows,outputs),"section-views.hmc")
    for name in SECTIONS:
        p=HERE/"section-views"
        if not (p/name).exists():
            native(["preview","--asset",p/"export"/(name+".10d"),"--out",p/name],p/(name+".log"))

def rig_and_queries(run,primary,measurements,provenance):
    data=primary.read_bytes()
    base,count=unpack_from("<II",data,56)
    chunks={}
    for off in range(base,base+count*24,24):
        begin,size=unpack_from("<II",data,off+4)
        chunks[data[off]]=data[begin:begin+size]
    skl2=chunks[16]
    major,_,count=unpack_from("<HHH",skl2,4)
    entries=rig_entries()
    if skl2[:4]!=b"SKL2" or major!=2 or count!=len(entries):
        raise RuntimeError("Invalid native coordinate rig")
    relations=[]
    for block in chunks.values():
        for match in re.finditer(b"CBLD",block):
            pos=match.start()
            if pos+16>len(block):
                continue
            version,_,length=unpack_from("<HHI",block,pos+4)
            if version==1 and pos+16+length<=len(block):
                value=read_cbor(io.BytesIO(block[pos+16:pos+16+length]))
                if isinstance(value,dict):
                    relations.extend(value.get("nquins",[]))
    parent_iri=q_hash("https://qualiadb.org/ontology/kinematics#parentJoint")
    slots={}
    for slot,node in enumerate(entries):
        name=node["iri"]
        ident,parent=unpack_from("<QH",skl2,32+slot*64)
        if ident!=q_hash(name) or parent!=node.get("parent",65535) or name.encode() not in chunks[8]:
            raise RuntimeError(f"Physical native rig binding differs at slot {slot}")
        if parent!=65535 and not any(row[:3]==[ident,parent_iri,q_hash(entries[parent]["iri"])] for row in relations):
            raise RuntimeError(f"Missing native CBLD parent fact for {name}")
        slots[name]=slot
    def ask(vault,query,tag):
        out=native(["sparql","--vault",vault,"--query",query,"--format","json","--limit",64],run/(tag+".log"))
        return json.loads(out.stdout)["bindings"]
    p=lambda key:"<"+NS+key+">"
    readback={}
    for stem in ("element",SLUG):
        vault=run/(stem+".q42")
        def single(iri,key):
            out=ask(vault,f"SELECT ?value WHERE {{ <{iri}> {p(key)} ?value }}",f"{stem}-query-{key}-{q_hash(iri):x}")
            if len(out)!=1:
                raise RuntimeError(f"Expected one scalar in native vault {stem}/{key}: {out}")
            return out[0]["?value"]
        affine=[json.loads(single(MODEL,"affineRow"+str(i))) for i in range(4)]
        covariance=[json.loads(single(MODEL,"covarianceRow"+str(i))) for i in range(3)]
        fixture=measurements["syntheticAffine"]
        if affine!=fixture["voxelToFixtureMetres"] or covariance!=fixture["propagatedCovarianceM2"]:
            raise RuntimeError("Native vault did not preserve exact affine/covariance")
        if json.loads(single(MODEL,"expandedComponentUncertaintyM"))!=fixture["expandedComponentUncertaintyM"]:
            raise RuntimeError("Native vault uncertainty differs")
        if single(ASSET,"legalContext")!=LAW or single(RECEIPT,"intakeReceiptDigest")!=provenance["intakeReceipt"]["sha256"]:
            raise RuntimeError("Native law context or provenance differs")
        records=ask(vault,f"SELECT ?source WHERE {{ <{RECEIPT}> {p('referenceArtifact')} ?source }}",stem+"-query-f02-all")
        if {r["?source"] for r in records}!={row["graphId"] for row in provenance["sourceEntries"]}:
            raise RuntimeError("Native vault reference intake returned a different artifact set")
        rig_rows=ask(vault,f"SELECT ?iri ?slot WHERE {{ ?iri {p('skl2Slot')} ?slot }}",stem+"-query-rig")
        if {row["?iri"]:int(row["?slot"]) for row in rig_rows}!=slots:
            raise RuntimeError("Native SKL2 and Q42 slot tables differ")
        for key,iri in CAVITIES.items():
            actual=json.loads(single(iri,"physicallyMeasuredAxisSpansMetres"))
            if actual!=[item["measuredSpanM"] for item in measurements["nativeDatums"][key]["spanMeasurements"]]:
                raise RuntimeError(f"Native source span differs from vault: {key}")
        readback[stem]=dict(vault=pin(vault),affine=affine,covariance=covariance,slotCount=len(slots))
    return dict(nativeSlots=slots,cbldNQuinCount=len(relations),readback=readback,
                coordinateStorage="SKL2 carries frame IDs and parents; matrix, covariance and exact coordinates are separately bound in both Q42 vaults.")

def native_validation(run,primary):
    payload={"subject_class":"HumanAnatomy","asset_10d_path":str(primary),
      "fields":[{"name":key,"value":value,"claim_basis":basis} for key,value,basis in [
         ("height_or_length_m",.369,"Derived"),("body_mass_kg","Unknown","Unknown"),("cortical_bmd_g_cm3","Unknown","Unknown"),
         ("kinematic_solver_regime","Static calibration datum rig","ModelAssumption"),
         ("joint_swing_twist_limits",[0.,0.,0.,0.],"ModelAssumption"),
         ("musculotendon_actuation_pathways","Unknown","Unknown"),
         ("multiscale_strata_l0_l6",["L0","L1","L2","L3","L4","L5","L6QuantumPhysics"],"Derived")]],
      "data_ttl":(run/"element.n3").read_text(encoding="utf-8"),"shapes_ttl":(run/"element.shacl.ttl").read_text(encoding="utf-8")}
    def request(n,args):
        return dict(jsonrpc="2.0",id=n,method="tools/call",params={"name":"synth_validate_model","arguments":args})
    mutated=dict(payload,data_ttl="\n".join(line for line in payload["data_ttl"].splitlines() if " a:affineRow0 " not in line))
    messages=[
     {"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":PRODUCER,"version":"1"}}},
     {"jsonrpc":"2.0","method":"notifications/initialized"},request(2,payload),request(3,mutated)]
    env=dict(os.environ,SYNTH_INPUT_ROOT=r"C:\github",SYNTH_OUTPUT_ROOT=str(HERE))
    proc=subprocess.run([str(SYNTH),"mcp"],cwd=HERE,env=env,input="".join(json.dumps(m)+"\n" for m in messages),
       capture_output=True,encoding="utf-8",check=True,timeout=180)
    write_doc(run,"validate.log",proc.stdout+proc.stderr)
    records={}
    for ln in proc.stdout.splitlines():
        if ln.startswith("{"):
            packet=json.loads(ln)
            if packet.get("id") in (2,3):
                reply=packet["result"]
                records[packet["id"]]=reply.get("structuredContent") or json.loads(reply["content"][0]["text"])
    if records[2]["status"]!="pass" or not records[2]["shacl_extension_validation"]["conforms"] or records[3]["shacl_extension_validation"]["conforms"]:
        raise RuntimeError("Native model validation and required affine negative control failed")
    return dict(nativeModel=records[2],missingAffineControl=records[3]["shacl_extension_validation"])

def final():
    import metrology
    run=HERE/"canonical"
    run.mkdir(exist_ok=True)
    cuts()
    cut_report=inspect_cuts()
    save(HERE/"native-section-audit.json",cut_report)
    f02,_=f02_provenance()
    save(HERE/"reference-intake-verification.json",f02)
    tests={"nativeDatums":metrology.test_native(None),"syntheticAffine":metrology.simulate(),
           "originalF02SourceFrames":metrology.test_frames(F02_ROOT/"frame-evidence-v2/frame-observations.json")}
    save(HERE/"native-metrology-verification.json",tests)
    save(run/"ontology-verification.json",ontology(run))
    model_metadata(run,tests,f02,cut_report)
    source0=leaf("cranial").parent
    files=[(SLUG+ext,ext[1:],source0/(SLUG+ext)) for ext in (".10d",".sdfb")]
    for name in CAVITIES:
        p=leaf(name)
        files.extend(((p.name,"10d",p),(name+".sdfb","sdfb",p.parent/(name+".sdfb")),
                      ("authoring/"+name+".vibe","vibe",p.parent.parent/"source.vibe")))
    files.append(("authoring/native-cuts.vibe","vibe",HERE/"native-cuts/source.vibe"))
    for name in SECTIONS:
        relative="sections/"+name+".json"
        files.append((relative,"json",HERE/"native-cuts/export"/relative))
    for name in ("element.n3","element.shacl.ttl","element.shex","authorship.n3","manifest.q42.yaml","element.q42",SLUG+".q42","ontology-verification.json","species.md"):
        files.append((name,"text" if name.endswith(".md") else name.rsplit(".",1)[1],run/name))
    for name in ("native-section-audit.json","reference-intake-verification.json","native-metrology-verification.json"):
        files.append(("verification/"+name,"json",HERE/name))
    for name in ("author.py","metrology.py"):
        files.append(("verification/"+name,"text",HERE/name))
    context_root=HERE/"section-views"
    if (context_root/"context.hmc").exists():
        raise RuntimeError("Unexpected legacy presentation")
    if (context_root/"export").is_dir():
        files.append(("authoring/section-views.vibe","vibe",context_root/"source.vibe"))
        for key in SECTIONS:
            p=context_root/"export"/(key+".10d")
            files.append(("supplementary/open/"+p.name,"10d",p))
            for image in (context_root/key).glob("*-view-assumed.png"):
                files.append(("supplementary/open/"+key+"/"+image.name,"png",image))
    names=bind(run,files)
    package=run/(SLUG+".hmc")
    packed=verify_hmc_members(package,run/"export",names)
    save(run/"member-verification.json",packed)
    strict=run/"strict"
    strict.mkdir(exist_ok=True)
    replay=strict/package.name
    if not replay.exists():
        native(["produce","--reopen",package,"--out",replay,"--export-dir",strict/"export"],run/"reopen.log")
    if sha(replay)!=sha(package):
        raise RuntimeError("Native strict replay differs")
    primary=run/"export"/(SLUG+".10d")
    if not (run/"preview").exists():
        native(["preview","--asset",primary,"--out",run/"preview","--hmc",package,"--asset-key",MEMBER],run/"preview.log")
    images={key:pin(run/"preview"/(stem+"-view-assumed.png")) for key,stem in
            (("front","front"),("side","side"),("threeQuarter","three-quarter"))}
    ver=native(["verify-outputs",run/"export"],run/"verify.log")
    if json.loads(ver.stdout)["overall_technical_status"]!="pass":
        raise RuntimeError("Native output technical matrix failed")
    save(run/"native-validation.json",native_validation(run,primary))
    save(run/"native-rig-q42-parity.json",rig_and_queries(run,primary,tests,f02))
    body=inspect_leaf(primary)
    if not all(body[k] for k in ("hasHolo","hasSdfb","hasCbld","hasSkl2")) or any(body[k] for k in ("boundaryEdges","nonmanifoldEdges","unbalancedEdges","degenerateFaces")) or len(body["shells"])!=3:
        raise RuntimeError("Primary native section or topology gate failed")
    scope="F02 source-intake provenance, source-local CT frame replay, measured two-cavity native calibration phantom and executable voxel-to-metre uncertainty checks."
    open_scope="Original F02 source coordinates support isolated reference comparison. Patient and cross-source registration, physical instrument traceability and external experimental uncertainty calibration, clinical review and legal admissibility remain open."
    selection_files={k:pin(p) for k,p in {"leaf":primary,"field":primary.with_suffix(".sdfb"),"bundle":package,
                        "elementVault":run/"element.q42","structureVault":run/(SLUG+".q42")}.items()}
    evidence=[pin(p) for p in (HERE/"native-section-audit.json",HERE/"native-metrology-verification.json",
              HERE/"reference-intake-verification.json",run/"native-validation.json",run/"native-rig-q42-parity.json",
              run/"ontology-verification.json",run/"member-verification.json")]
    selection=HERE/"selection.json"
    save(selection,dict(rows=[dict(job=JOB,assetId=ASSET,producer=PRODUCER,mode="repaired",packageRoot=HERE.as_posix(),
          scope=scope,openScope=open_scope,files=selection_files,threeViews=images,strictHmc=pin(replay),reviewEvidence=evidence)]))
    paths={path for path in run.rglob("*") if path.is_file() and "strict/export" not in path.as_posix() and not path.name.endswith(".lock")}
    paths.update(Path(item["path"]) for item in evidence)
    paths.update((selection,HERE/"author.py",HERE/"metrology.py"))
    save(HERE/"producer-handoff.json",dict(job=JOB,assetId=ASSET,producer=PRODUCER,scope=scope,openScope=open_scope,
      canonicalSlug=SLUG,candidateRun=run.as_posix(),package=pin(package),strict=pin(replay),reopenMatch=True,
      primary=body,cutaways=cut_report,cavityIriGate={"pass":True},artifacts=[pin(path) for path in sorted(paths)]))

if __name__=="__main__" and sys.argv[1]!="seal":
    {"context":context,"cuts":cuts,"final":final}[sys.argv[1]]()
