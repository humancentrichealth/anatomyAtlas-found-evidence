"""Executable F02 frame replay and native phantom metrology.
Copyright (c) 2026 Timothy Charles Holborn
CC BY-NC-ND 4.0 https://creativecommons.org/licenses/by-nc-nd/4.0/
"""
from itertools import product
from math import cos, sin, sqrt, pi, dist
from pathlib import Path
import json
import sys

A=((0.0012*cos(pi/12),-0.00095*sin(pi/12),0.00006),
   (0.0012*sin(pi/12),0.00095*cos(pi/12),-0.000025),
   (0.0000,0.0000,0.0016))
T=(-0.220,-0.315,-0.130)
INDEX_SIGMA=(0.18,0.22,0.31)
FRAME_SIGMA=(0.00013,0.00013,0.00018)
TEST_DIMS=(512,684,256)

def dot(a,b):
    return sum(x*y for x,y in zip(a,b))

def sub(a,b):
    return tuple(x-y for x,y in zip(a,b))

def cross(a,b):
    return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])

def determinant(m):
    return dot(m[0],cross(m[1],m[2]))

def invert(m):
    det=determinant(m)
    if abs(det)<1e-17:
        raise ValueError("Non-invertible calibration matrix")
    cofactors=[cross(m[(i+1)%3],m[(i+2)%3]) for i in range(3)]
    return tuple(tuple(value/det for value in row) for row in zip(*cofactors))

def affine(m,t,ijk):
    return tuple(dot(row,ijk)+offset for row,offset in zip(m,t))

def cov(m):
    return [[sum(a*b*s*s for a,b,s in zip(x,y,INDEX_SIGMA))+(FRAME_SIGMA[i]**2 if i==j else 0.)
             for j,y in enumerate(m)] for i,x in enumerate(m)]

def admissible(m,t,points,threshold_m=.000001):
    linear=determinant(m)
    if not (0.0<linear<0.00000002):
        return False
    return all(dist(affine(m,t,i),xyz)<=threshold_m for i,xyz in points)

def intersect(origin,axis,mesh):
    direction=tuple(float(i==axis) for i in range(3))
    xyz,faces=mesh
    hits=[]
    for ia,ib,ic in faces:
        a,b,c=xyz[ia],xyz[ib],xyz[ic]
        edge1,edge2=sub(b,a),sub(c,a)
        h=cross(direction,edge2); det=dot(edge1,h)
        if abs(det)<1e-15:
            continue
        delta=sub(origin,a); u=dot(delta,h)/det
        if not -1e-8<=u<=1+1e-8:
            continue
        q=cross(delta,edge1); v=dot(direction,q)/det
        if v>=-1e-8 and u+v<=1+1e-8:
            hits.append(dot(edge2,q)/det)
    hits.sort()
    unique=[]
    for item in hits:
        if not unique or item-unique[-1] > 1e-7:
            unique.append(item)
    return unique

def test_native(root):
    import author
    result={}
    for name,seed in author.SEEDS.items():
        source=author.leaf(name) if root is None else root/(name+"-section-source.10d")
        mesh=author.decode_geometry(source)
        inverted=invert(A)
        occupied_voxels=[affine(inverted,(0.,0.,0.),sub(point,T)) for point in mesh[0]]
        bounds=[[fn(p[axis] for p in occupied_voxels) for axis in range(3)] for fn in (min,max)]
        if any(lo<0 or hi>count-1 for lo,hi,count in zip(*bounds,TEST_DIMS)):
            raise RuntimeError("Native phantom extends outside the declared synthetic affine grid")
        measurements=[]
        expected=(.124,.086,.050) if name=="cranial" else (.084,.086,.062)
        for axis in range(3):
            roots=intersect(seed,axis,mesh)
            negatives=[x for x in roots if x<0]; positives=[x for x in roots if x>0]
            if not negatives or not positives:
                raise RuntimeError("Source cut failed to bound physical cavity")
            start,end=negatives[-1],positives[0]
            width=end-start
            if abs(width-expected[axis])>0.0001:
                raise RuntimeError(f"{name} native bore span differs on axis {axis}: {width}")
            measurements.append(dict(axis=axis,surfaceIntersectionsAlongRayM=roots,
              cavityInterceptM=[start,end],nominalSpanM=expected[axis],measuredSpanM=width,absoluteErrorM=abs(width-expected[axis])))
        field=source.parent/(name+".sdfb")
        dims,spacing,signed,metres,index=author.decode_field(field)
        sample=index(seed); other=index(author.SEEDS["pelvic" if name=="cranial" else "cranial"])
        inside=author.flood_14(sample,dims,signed,metres,target=other)
        if inside["reachedTarget"] or inside["boundaryEscape"]:
            raise RuntimeError(f"Native cavity not independently closed: {name}")
        signs={"cavitySeed":signed(sample),"wallAtMidBridge":signed(index((0.,0.,0.)))}
        if not signs["cavitySeed"]>0 or not signs["wallAtMidBridge"]<0:
            raise RuntimeError(f"Signed datum witness failed: {name}")
        if name=="cranial":
            primary_second=author.flood_14(other,dims,signed,metres,target=sample)
            if primary_second["reachedTarget"] or primary_second["boundaryEscape"]:
                raise RuntimeError("The whole primary 56 lattice does not preserve the separate pelvic component")
            result["samePrimaryPelvicComponent"]=primary_second
        result[name]={"source":author.pin(source),"field":author.pin(field),"nominalSeedM":seed,
            "gridSeedM":metres(sample),"dimensions":dims,"spacingM":spacing,"signedWitnessM":signs,
            "component":inside,"spanMeasurements":measurements,"wholeNativeMeshVoxelBounds":bounds,
            "nominalCentreVoxel":affine(inverted,(0.,0.,0.),sub(seed,T))}
    return result

def test_frames(origin):
    source=json.loads(origin.read_bytes())
    observations={}
    for name,artifact in source["boneArtifacts"].items():
        header=artifact["imageHeader"]
        ras=header["sformRAS"]
        lps=[[v*(-1 if row<2 else 1) for v in values] for row,values in enumerate(ras)]
        if lps != artifact["imageLabelAgreement"]["indexToLPS"] or header["spatialUnitCode"]!=2:
            raise RuntimeError(f"F02 RAS/LPS measurement does not replay for {name}")
        matrix=[row[:3] for row in lps]
        offset=[row[3] for row in lps]
        observed=artifact["labelVolume"]["c1OccupiedCoordinateBounds"]
        bounds={k:affine(matrix,offset,artifact["labelVolume"]["c1OccupiedIndexBounds"][k]) for k in ('min','max')}
        if max(dist(bounds[k],observed[k]) for k in ('min','max'))>1e-8:
            raise RuntimeError(f"F02 published occupied coordinate witness fails for {name}")
        nearest_grid_bound=sqrt(sum(dot(col,col) for col in zip(*matrix)))*0.0005
        observations[name]={"sourceId":artifact["source"],"sourceSha256":artifact["sha256"],
                "niftiHeaderSha256":header["niftiHeaderSha256"],"labelVolumeSha256":artifact["labelVolume"]["sha256"],
                "frame":"Source-local LPS, metres exposed by 0.001 × source millimetre values",
                "voxelToLpsMetres":[[v*.001 for v in row] for row in lps]+[[0.,0.,0.,1.]],
                "strictObservedBoundsMm":bounds,"voxelCentreHalfDiagonalM":nearest_grid_bound,
                "scope":"Original frame arithmetic and occupied-label bounds; segmentation accuracy and registration uncertainty were not measured."}
    return observations

def simulate():
    voxels=((0.,0.,0.),(511.,0.,0.),(0.,683.,0.),(0.,0.,255.),(511.,683.,255.),(83.5,194.25,41.125))
    def expected(ijk):
        i,j,k=ijk
        x,y=i*.0012,j*.00095
        angle=pi/12
        return (x*cos(angle)-y*sin(angle)+k*.00006-.220,
                x*sin(angle)+y*cos(angle)-k*.000025-.315, k*.0016-.130)
    truth=[(point,expected(point)) for point in voxels]
    inverse=invert(A)
    max_inverse=max(dist(p,affine(inverse,(0.,0.,0.),sub(q,T))) for p,q in truth)
    wrong_sign=(tuple(-v for v in A[0]),A[1],A[2])
    wrong_axis=tuple((row[1],row[0],row[2]) for row in A)
    cases={"reference":admissible(A,T,truth),"millimetre-as-metre":admissible(tuple(tuple(v*1000 for v in r) for r in A),T,truth),
           "x-reflection":admissible(wrong_sign,T,truth),"xy-axis-swap":admissible(wrong_axis,T,truth),
           "shifted-datum":admissible(A,(T[0]+.002,T[1],T[2]),truth)}
    if max_inverse>1e-10 or cases!={"reference":True,"millimetre-as-metre":False,"x-reflection":False,"xy-axis-swap":False,"shifted-datum":False}:
        raise RuntimeError("Affine admission control differs from expected behavior")
    try:
        invert((A[0],A[0],A[2]))
    except ValueError:
        singular=True
    else:
        raise RuntimeError("Singular matrix was accepted")
    covariance=cov(A)
    if determinant(covariance)<=0 or min(covariance[i][i] for i in range(3))<=0:
        raise RuntimeError("Invalid fixture covariance")
    bounds=[sum(abs(v)*.5 for v in row) for row in A]
    corners=[affine(A,(0.,0.,0.),corner) for corner in product((-0.5,0.5),repeat=3)]
    if any(any(abs(v)>t+1e-14 for v,t in zip(corner,bounds)) for corner in corners):
        raise RuntimeError("Voxel envelope missed a half-grid corner")
    uncertainty=[2*sqrt(covariance[i][i]) for i in range(3)]
    from random import Random
    rng=Random(71383)
    draws=[]
    for _ in range(12000):
        input_noise=[rng.gauss(0.,s) for s in INDEX_SIGMA]
        frame_noise=[rng.gauss(0.,s) for s in FRAME_SIGMA]
        draws.append(affine(A,frame_noise,input_noise))
    means=[sum(row[i] for row in draws)/len(draws) for i in range(3)]
    empirical=[[sum((row[i]-means[i])*(row[j]-means[j]) for row in draws)/(len(draws)-1)
        for j in range(3)] for i in range(3)]
    if any(abs(empirical[i][j]-covariance[i][j])>0.05*sqrt(covariance[i][i]*covariance[j][j])
           for i in range(3) for j in range(3)):
        raise RuntimeError("Monte Carlo covariance differs from the analytic fixture propagation")
    return {"voxelToFixtureMetres":[[*row,t] for row,t in zip(A,T)]+[[0.,0.,0.,1.]],
      "voxelDimensions":TEST_DIMS,"voxelIndexConvention":"Continuous i,j,k voxel centres; no LPS/RAS claim for phantom",
      "matrixDeterminantM3PerVoxel3":determinant(A),"independentIndexStandardDeviationVoxels":INDEX_SIGMA,
      "independentFrameStandardDeviationM":FRAME_SIGMA,"propagatedCovarianceM2":covariance,
      "simulatedCovarianceM2":empirical,"simulationDraws":len(draws),"expandedComponentUncertaintyM":uncertainty,"coverageFactor":2,"coverageScope":"Synthetic per-axis k = 2; no empirical coverage probability",
      "halfVoxelDeterministicAxisEnvelopeM":bounds,"cornerVectorsM":corners,
      "roundTripWorstResidualVoxels":max_inverse,"controlsAccepted":cases,"singularDenied":singular,
      "phantomControlPoints":[{"voxelIndex":i,"fixtureM":q} for i,q in truth]}

if __name__=="__main__":
    import author
    root=Path(sys.argv[1])
    original=author.REPO/"working/medical-atlas/packet-work/F02/frame-evidence-v2/frame-observations.json"
    author.save(Path(sys.argv[2]),{"nativeDatums":test_native(root),"syntheticAffine":simulate(),"originalF02SourceFrames":test_frames(original)})
