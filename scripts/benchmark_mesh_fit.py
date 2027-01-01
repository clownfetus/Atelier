# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Development-only hold-out benchmark. Does not modify an Atelier project.

Requires the MIT weightxfer reference checkout on PYTHONPATH (see the guide).
The candidate is a topology-constrained harmonic solve, not the reference
package's robust-Laplacian transfer. Both paths use the same exact triangle
correspondences and barycentric weights so only the fit policy changes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

import numpy as np
from scipy import sparse
from scipy.sparse.csgraph import connected_components, laplacian
from scipy.sparse.linalg import splu

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atelier.handlers.mesh_gltf import gltf_accessor, load_glb
from weightxfer import closest_points, vertex_normals


def edges(faces):
    return np.unique(np.sort(np.vstack((faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [0, 2]])), axis=1), axis=0)


def normalise(weights):
    totals = weights.sum(axis=1, keepdims=True)
    if not np.all(np.isfinite(weights)) or np.any(weights < 0) or np.any(totals <= 0):
        raise ValueError('Invalid weights')
    return weights / totals


def fit_region(positions, faces, nearest, trusted, authored, authored_mask):
    """Keep trusted rows. Solve only anchored islands; never bridge separate pieces."""
    result = nearest.copy()
    result[authored_mask] = authored[authored_mask]
    fixed = trusted | authored_mask
    links = edges(faces)
    links = links[links[:, 0] != links[:, 1]]
    a, b = links.T
    w = 1 / np.maximum(np.linalg.norm(positions[a] - positions[b], axis=1), 1e-7)
    graph = sparse.csr_matrix((np.r_[w, w], (np.r_[a,b], np.r_[b,a])), shape=(len(positions),)*2)
    count, labels = connected_components(graph)
    mat = laplacian(graph).tocsc()
    solved = np.zeros(len(positions), dtype=bool)
    for part in range(count):
        members = labels == part
        unknown = np.flatnonzero(members & ~fixed)
        anchors = np.flatnonzero(members & fixed)
        # A single match cannot establish deformation for a floating region.
        if len(unknown) == 0 or len(anchors) < 2:
            continue
        dominant = np.flatnonzero(np.any(result[anchors] > 0, axis=0))
        if len(dominant) == 0:
            continue
        values = splu(mat[unknown][:, unknown].tocsc()).solve(
            -(mat[unknown][:, anchors] @ result[np.ix_(anchors, dominant)]))
        result[unknown] = 0
        result[np.ix_(unknown, dominant)] = normalise(np.maximum(values, 0))
        solved[unknown] = True
    return result, solved, ~(fixed | solved)


def transfer(source, faces, weights, donor, triangles, authored, authored_mask, distance=.035, angle=35):
    sq, face, bary = closest_points(donor, source, faces)
    corner = faces[face]
    nearest = normalise(np.einsum('nk,nkb->nb', bary, weights[corner]))
    normals = vertex_normals(source, faces)
    donor_normals = vertex_normals(donor, triangles)
    normal = np.einsum('nk,nkd->nd', bary, normals[corner])
    length = np.linalg.norm(normal, axis=1)
    agreement = np.einsum('nd,nd->n', normal, donor_normals) / np.maximum(length, 1e-12)
    trusted = (sq <= distance**2) & (length > 0) & (agreement >= np.cos(np.deg2rad(angle)))
    before = nearest.copy()
    before[authored_mask] = authored[authored_mask]
    after, solved, unresolved = fit_region(donor, triangles, nearest, trusted, authored, authored_mask)
    return before, after, trusted, solved, unresolved


def grid(x, y):
    px, py = np.meshgrid(x, y, indexing='ij')
    vertices = np.column_stack((px.ravel(), py.ravel(), np.zeros(px.size)))
    i = (np.arange(len(x)-1)[:,None]*len(y)+np.arange(len(y)-1)).ravel()
    j, k = i + len(y), i + 1
    f = np.vstack((np.column_stack((i,j,k)),np.column_stack((k,j,j+1))))
    return vertices, f


def sleeve(orphan=False):
    sleeve, f = grid(np.linspace(0,.6,31), np.linspace(-.06,.06,9))
    hip, h = grid(np.linspace(.16,.44,15), np.linspace(-.09,.09,11))
    hip[:, [1,2]] = hip[:, [2,1]]
    # A separate perpendicular surface passes closer to the lifted sleeve midspan.
    hip[:, 1] = .005
    src = np.vstack((sleeve,hip))
    faces = np.vstack((f, h+len(sleeve)))
    oracle = np.column_stack((1-sleeve[:,0]/.6,sleeve[:,0]/.6,np.zeros(len(sleeve))))
    weights = np.vstack((oracle,np.tile([0,0,1],(len(hip),1))))
    donor = sleeve.copy()
    donor[:,2] = .05 * np.sin(np.pi * donor[:,0]/.6)**2
    if orphan:
        offset = np.array([0.,0., .32])
        donor = np.vstack((donor,sleeve+offset))
        f = np.vstack((f,f+len(sleeve)))
        oracle = np.vstack((oracle,oracle))
    return src, faces, weights, donor, f, oracle


def glb_fixture(path, slot, lift):
    doc, data = load_glb(path)
    prims = []
    vi = fi = 0
    bone_count = len(doc['skins'][0]['joints'])
    selections = []
    for m in doc['meshes']:
        for p in m['primitives']:
            a = p['attributes']
            if 'JOINTS_0' not in a or 'WEIGHTS_0' not in a or 'indices' not in p or p.get('mode',4) != 4:
                continue
            v = gltf_accessor(doc,data,a['POSITION']).astype(float)
            f = gltf_accessor(doc,data,p['indices']).reshape((-1,3)).astype(int)
            w = np.zeros((len(v),bone_count))
            for suffix in ('0','1'):
                if 'JOINTS_'+suffix in a and 'WEIGHTS_'+suffix in a:
                    j = gltf_accessor(doc,data,a['JOINTS_'+suffix])
                    g = gltf_accessor(doc,data,a['WEIGHTS_'+suffix])
                    np.add.at(w, (np.arange(len(v))[:, None], j), g)
            if np.any(w.sum(axis=1) <= 0):
                continue
            w = normalise(w)
            name = doc['materials'][p['material']].get('name','')
            prims.append((v,f+vi,w))
            vi += len(v)
            if slot.casefold() in name.casefold():
                selections.append((v,f,w,name,fi))
            fi+=len(f)
    if not selections:
        raise ValueError('No skinned primitive matching '+slot)
    donor, f, oracle, name, face_offset = max(selections, key=lambda x:len(x[0]))
    source, sf, weights = map(np.concatenate,zip(*prims))
    # Simulate a donor outer layer while retaining the original weights as the
    # hold-out answer. These are not separate real donor models.
    axis = np.argmax(np.ptp(donor,axis=0))
    extent = (donor[:,axis]-donor[:,axis].min()) / np.ptp(donor[:,axis])
    target = donor + lift * np.sin(np.pi * extent[:,None])**2 * vertex_normals(donor,f)
    return (source,sf,weights,target,f,oracle),(donor,f,oracle,target,f,oracle),name,face_offset


def guarded_section(fixture, scoped, face_offset):
    """Mirror the Blender experiment on a section with known identity."""
    source,faces,weights,target,tf,truth=fixture
    section,section_faces,section_weights,*_=scoped
    dg,fg,bg=closest_points(target,source,faces)
    ds,fs,bs=closest_points(target,section,section_faces)
    points=section[section_faces[fs]]
    normals=np.cross(points[:,1]-points[:,0],points[:,2]-points[:,0])
    agreement=np.einsum('nd,nd->n',normals,vertex_normals(target,tf))/np.maximum(np.linalg.norm(normals,axis=1),1e-12)
    change=((fg<face_offset)|(fg>=face_offset+len(section_faces))) & (ds<=.05**2)
    change &= (np.sqrt(ds)<=np.sqrt(dg)+.035) & (agreement>=.65)
    result=normalise(np.einsum('nk,nkb->nb',bg,weights[faces[fg]]))
    result[change]=normalise(np.einsum('nk,nkb->nb',bs[change],section_weights[section_faces[fs[change]]]))
    return {'changed':int(change.sum()),'metrics':metrics(target,tf,result,truth)}


def metrics(positions, faces, weights, truth):
    """Evaluate posed vertex error in independent control poses, not rest alone."""
    links = edges(faces)
    a,b = links.T
    transforms = (
        np.stack((np.sin(np.arange(truth.shape[1])),np.cos(np.arange(truth.shape[1])),
                  np.sin(np.arange(truth.shape[1])*1.7)),axis=1)*.075
    )
    if truth.shape[1] == 3:
        transforms = np.array([[0.,0.,0.],[0.,.11,0.],[0.,-.10,.16]])
    peak = np.zeros(len(positions))
    for direction in (transforms, np.roll(transforms,1,axis=1)*-.8):
        expected = positions + truth @ direction
        posed = positions + weights @ direction
        peak = np.maximum(peak,np.linalg.norm(posed-expected,axis=1))
    return dict(weight_l1_mean=float(np.mean(np.abs(weights-truth).sum(axis=1))),
                wrong_dominant=int(np.count_nonzero(weights.argmax(axis=1)!=truth.argmax(axis=1))),
                pose_error_p95_mm=float(np.quantile(peak,.95)*1000),
                pose_error_max_mm=float(peak.max()*1000),
                edges=int(np.count_nonzero(a!=b)))


def compare(case, arrays, clean=False):
    src, faces, weights, donor, df, truth = arrays
    have = np.full(len(donor), clean, dtype=bool)
    t = time.perf_counter()
    before,after,anchors,solved,unresolved = transfer(src,faces,weights,donor,df,truth,have)
    assert np.array_equal(after[have],truth[have])
    assert np.array_equal(after[unresolved],before[unresolved])
    assert np.allclose(after.sum(axis=1),1)
    return dict(case=case, vertices=len(donor), trusted_matches=int(anchors.sum()), interpolated=int(solved.sum()),
                unresolved=int(unresolved.sum()), seconds=time.perf_counter()-t,
                nearest=metrics(donor,df,before,truth), candidate=metrics(donor,df,after,truth))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--glb',nargs=2,action='append',default=[],metavar=('FILE','MATERIAL'))
    parser.add_argument('--output',type=Path)
    parser.add_argument('--reference-inpaint',action='store_true',help='Run the separate upstream solver; requires robust-laplacian')
    args=parser.parse_args()
    case=sleeve()
    cross=compare('sleeve near hip',case)
    clean=compare('verified authored weights',case,clean=True)
    orphan=compare('disconnected unanchored island',sleeve(orphan=True))
    assert cross['candidate']['pose_error_p95_mm'] < .25*cross['nearest']['pose_error_p95_mm'],cross
    assert clean['candidate']['pose_error_max_mm'] == clean['nearest']['pose_error_max_mm'] == 0,clean
    assert orphan['unresolved'] == len(case[3]),orphan
    reports=[cross,clean,orphan]
    for path,slot in args.glb:
        fixture,scoped,name,face_offset=glb_fixture(path,slot,.045)
        report=compare(name,fixture)
        report['known_section']=compare(name,scoped)
        report['guarded_section']=guarded_section(fixture,scoped,face_offset)
        if args.reference_inpaint:
            from weightxfer import transfer as reference_transfer
            source,sf,sw,target,tf,truth=fixture
            fitted,_,details=reference_transfer(source,sf,sw,target,tf,max_dist=.035,max_angle_deg=35,
                                               flip_normals=False,laplacian_kind='mesh',max_influences=None)
            report['reference_inpaint']={'metrics':metrics(target,tf,fitted,truth),'fallback':details['fallback']}
        report['source_sha256']=hashlib.sha256(Path(path).read_bytes()).hexdigest()
        reports.append(report)
    result=json.dumps(reports,indent=2)
    print(result)
    if args.output: args.output.write_text(result+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
