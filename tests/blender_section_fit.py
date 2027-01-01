# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Run the real Blender replacement script on a deterministic two-part mesh.

blender -b --factory-startup --python-exit-code 1 --python tests/blender_section_fit.py
No game files, game installs or saved projects are involved.
"""
import json
import os
from pathlib import Path
import subprocess
import tempfile

import bpy

ROOT=Path(__file__).resolve().parents[1]


def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def mesh(points,faces,materials):
    data=bpy.data.meshes.new('Geometry')
    data.from_pydata(points,[],faces)
    data.update()
    obj=bpy.data.objects.new('SkeletalMesh',data)
    bpy.context.scene.collection.objects.link(obj)
    for material in materials:
        data.materials.append(bpy.data.materials.new(material))
    return obj


def quad(z):
    return [(-.1,-.1,z),(.1,-.1,z),(.1,.1,z),(-.1,.1,z)]


def paint(obj,name,indices):
    obj.vertex_groups.new(name=name).add(indices,1.,'REPLACE')


def save(path):
    bpy.ops.wm.save_as_mainfile(filepath=str(path))


def fixture(template):
    reset()
    obj=mesh(quad(0)+quad(.05),[(0,1,2,3),(4,5,6,7)],('Sleeve','Hip'))
    obj.data.polygons[1].material_index=1
    paint(obj,'sleeve',list(range(4)))
    paint(obj,'hip',list(range(4,8)))
    rig=bpy.data.armatures.new('Rig')
    arm=bpy.data.objects.new('Armature',rig)
    bpy.context.scene.collection.objects.link(arm)
    bpy.context.view_layer.objects.active=arm
    arm.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    for name,z in [('sleeve',0),('hip',.05)]:
        bone=rig.edit_bones.new(name)
        bone.head=(0,0,z)
        bone.tail=(0,.1,z)
    bpy.ops.object.mode_set(mode='OBJECT')
    save(template)


def run(work,tag,slot='Sleeve',z=.032,authored=False):
    template=work/'template.blend'
    donor=work/f'{tag}.blend'
    reset()
    obj=mesh(quad(z),[(0,1,2,3)],(slot,))
    if authored:
        paint(obj,'sleeve',[0,1,2,3])
    save(donor)
    rows=[]
    for enabled in (False,True):
        out=work/f'{tag}-{enabled}.blend'
        report=out.with_suffix('.json')
        cmd=[bpy.app.binary_path,'-b','--factory-startup','-t','2','--python-exit-code','1',
             '--python',str(ROOT/'atelier/blender/replacement_to_blend.py'),'--',str(template),
             str(donor),str(out),str(report),'{}','{}',json.dumps({'section_fit_experiment':enabled})]
        options={'creationflags':subprocess.CREATE_NO_WINDOW} if os.name=='nt' else {}
        done=subprocess.run(cmd,capture_output=True,text=True,timeout=80,**options)
        assert done.returncode==0,done.stdout+done.stderr
        bpy.ops.wm.open_mainfile(filepath=str(out),load_ui=False,use_scripts=False)
        obj=bpy.data.objects['SkeletalMesh']
        imported=[v for v in obj.data.vertices if abs(v.co.z-z)<1e-5]
        assert len(imported)==4,len(imported)
        bones=[{obj.vertex_groups[g.group].name:g.weight for g in v.groups} for v in imported]
        # Attach the saved rig exactly for this pose probe; the production
        # pipeline subsequently exports the weights and cooks the asset.
        rig=bpy.data.objects['Armature']
        bone=rig.pose.bones['sleeve']
        bone.rotation_mode='XYZ'
        bone.rotation_euler.x=.6
        modifier=obj.modifiers.new('Pose probe','ARMATURE')
        modifier.object=rig
        bpy.context.view_layer.update()
        posed=obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).data.vertices
        moved=[(posed[v.index].co-v.co).length for v in imported]
        rows.append((bones,json.loads(report.read_text(encoding='utf-8')),moved))
    return rows


with tempfile.TemporaryDirectory(prefix='atelier-section-fit-fixture-') as td:
    work=Path(td)
    fixture(work/'template.blend')
    before,after=run(work,'misbound')
    assert before[0]==[{'hip':1.}]*4,before
    assert after[0]==[{'sleeve':1.}]*4,after
    assert after[1]['section_fit_changed']==4,after
    assert max(before[2])<1e-6 and min(after[2])>.04,(before,after)
    assert before[1]['preserved_parts']==after[1]['preserved_parts']==['Hip']
    for tag,options in [('authored',{'authored':True}),('unverified',{'slot':'Unknown'}),
                        ('too_distant',{'z':.105})]:
        left,right=run(work,tag,**options)
        assert left[0]==right[0] and right[1]['section_fit_changed']==0,(tag,left,right)
print('PASS real Blender: corrected all 4 misbound vertices; authored, unknown and distant cases unchanged')
