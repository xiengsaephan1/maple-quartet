"""Explicit, read-only import of owner-authorized movement/combat source.

Never imports/runs the original controller and never copies profiles or state.
Only named pure modules and selected Hunter methods are copied. Original
publisher, input workers, memory-writing helpers and updater are excluded.
"""
import argparse
import ast
import copy
import hashlib
import json
from pathlib import Path

MODULES=('hunt_patrol','hunt_windows','hunt_motion','rope_routes','rope_input','hunt_stability','spell_targeting','input_scheduler','area_geometry','rope_navigation','background_input')
METHODS={'settle','walk','pulse','run_to_launch','approach_transition','flow_walkoff','grab_rope','use_portal','shift_for_drop','drop_to','dismount_rope_top','finish_climb','climb_and_jump_sideways','transfer_ropes','jump_to','jump_to_landing','execute','follow','vertical_launch','live_launch','live_drop','recover_rope_transfer','recover_ground','fight_target','immediate_melee_range','spell_target_in_range','target_in_attack_range','local_spell_goal','platform_target_allowed'}
BRIDGE={'__init__','position','tick','keys','checkpoint','mob','navigation_opportunity','refresh_monster_combat','record_movement','movement_context','jump_learning_plan','target_jump_pending','selection_region','routing_map','save','status','check_platform_home','refresh_player_stats','discover','choose','platform_keys','aoe_choice','warrior_skill_choice','inspect_current_map'}
METHODS.update({'choose','path','routing_map','selection_region','movement_context','record_movement','jump_learning_plan'})
BRIDGE-=METHODS
RENAMES={name:name for name in MODULES}|{'melee_chase':'chase','current_build':'bindings','map_geometry':'map_geometry','report_io':'report_io'}


class LocalImports(ast.NodeTransformer):
    def visit_ImportFrom(self,node):
        if node.level==0 and node.module in RENAMES:
            node.module=RENAMES[node.module];node.level=1
        return node


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--owner',type=Path,required=True);args=parser.parse_args()
    owner=args.owner.resolve();source=owner/'research-reconstruction'
    root=Path(__file__).resolve().parent.parent;out=root/'quartet/owner';out.mkdir(exist_ok=True)
    records=[]
    def read(relative):
        path=owner/relative;data=path.read_bytes();records.append(dict(source=relative,sha256=hashlib.sha256(data).hexdigest()))
        return ast.parse(data.decode('utf-8-sig'))
    def write(name,tree):
        tree=LocalImports().visit(tree);ast.fix_missing_locations(tree)
        (out/(name+'.py')).write_text('# Owner-authorized source port. See docs/OWNER-REUSE.md and owner-source.json.\n'+ast.unparse(tree)+'\n',encoding='utf-8')
    for name in MODULES:write(name,read('research-reconstruction/'+name+'.py'))
    write('routes',read('research/fm_geometry/routes.py'))
    chase=read('research-reconstruction/melee_chase.py')
    write('chase',ast.Module(body=[ast.Import(names=[ast.alias(name='math')])]+[n for n in chase.body if isinstance(n,ast.ClassDef) and n.name=='Chase'],type_ignores=[]))
    original=read('research-reconstruction/map_hunter.py')
    hunter=next(n for n in original.body if isinstance(n,ast.ClassDef) and n.name=='Hunter')
    methods={n.name:n for n in hunter.body if isinstance(n,ast.FunctionDef)}
    selected=set(METHODS);pending=list(selected)
    while pending:
        name=pending.pop()
        for node in ast.walk(methods[name]):
            if isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute) and isinstance(node.func.value,ast.Name) and node.func.value.id=='self':
                needed=node.func.attr
                if needed in methods and needed not in BRIDGE and needed not in selected:selected.add(needed);pending.append(needed)
    header=ast.parse('''import math, json, struct, time, random
from . import routes
from .rope_input import grab_keys
from .input_scheduler import read_animation
from .hunt_stability import switch_allowed, route_wait_expired, jump_never_launched
from .hunt_windows import jump_reach, transition_windows, closest_entry
from .spell_targeting import spell_in_range, spell_cast_spacing, SpellChase, casting_position, CastProgress
from .variants import ROPE_VARIANTS, JUMP_VARIANTS
READ_ERRORS=(OSError,RuntimeError,ValueError,OverflowError,struct.error)
MOB_FIELD_SHIFT=8
''').body
    helper=[copy.deepcopy(n) for n in original.body if isinstance(n,(ast.ClassDef,ast.FunctionDef)) and n.name in {'MotionFailed','RetargetNeeded','RoutePending','PlatformReturnNeeded','PlatformReturnComplete','compact_walks'}]
    for relative,names in [('research-reconstruction/horizontal_vac.py',{'same_identity'}),('research-reconstruction/track_mob_aggro.py',{'has_death_markers'})]:
        helper.extend(copy.deepcopy(n) for n in read(relative).body if isinstance(n,ast.FunctionDef) and n.name in names)
    cls=ast.ClassDef(name='OwnerEngine',bases=[],keywords=[],body=[copy.deepcopy(methods[n]) for n in methods if n in selected],decorator_list=[])
    write('engine',ast.Module(body=header+helper+[cls],type_ignores=[]))
    learning=read('research-reconstruction/movement_learning.py')
    assignments=[n for n in learning.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id in {'ROPE_VARIANTS','JUMP_VARIANTS'} for t in n.targets)]
    write('variants',ast.Module(body=assignments,type_ignores=[]))
    follow=read('research-reconstruction/follow_player.py')
    follower=next(n for n in follow.body if isinstance(n,ast.ClassDef) and n.name=='Follower')
    follow_names={'await_movement_idle','approach_transition','arm_flowing_jump','jump_to','grounded','dismount_rope_top','drop_to','grab_rope','finish_climb','execute','route'}
    follow_header=ast.parse('''import time,json
from .engine import OwnerEngine,MotionFailed,RetargetNeeded,routes
from .input_scheduler import read_animation
class RoutePending(MotionFailed):pass
''').body
    follow_cls=ast.ClassDef(name='OwnerFollower',bases=[ast.Name(id='OwnerEngine',ctx=ast.Load())],keywords=[],body=[copy.deepcopy(n) for n in follower.body if isinstance(n,ast.FunctionDef) and n.name in follow_names],decorator_list=[])
    write('follower',ast.Module(body=follow_header+[follow_cls],type_ignores=[]))
    party=read('research-reconstruction/party_activity.py')
    party_cls=next(n for n in party.body if isinstance(n,ast.ClassDef) and n.name=='PartyActivity')
    portal_names={'ground_point','cross_portal','enter_portal','try_portal_here'}
    portal_header=ast.parse('''import time,math
from .engine import MotionFailed
class PortalApproachFailed(MotionFailed):pass
class UnreachableExit(MotionFailed):pass
class MapConfirmationFailed(MotionFailed):pass
''').body
    portal_cls=ast.ClassDef(name='PartyActivity',bases=[],keywords=[],body=[copy.deepcopy(n) for n in party_cls.body if isinstance(n,ast.FunctionDef) and n.name in portal_names],decorator_list=[])
    class WorldAccess(ast.NodeTransformer):
        def visit_Attribute(self,node):
            if isinstance(node.value,ast.Name) and node.value.id=='self' and node.attr=='world':node.attr='portal_world'
            return self.generic_visit(node)
    portal_cls=WorldAccess().visit(portal_cls)
    write('portal',ast.Module(body=portal_header+[copy.deepcopy(n) for n in party.body if isinstance(n,ast.FunctionDef) and n.name=='portal_in_range']+[portal_cls],type_ignores=[]))
    geom=read('research-reconstruction/map_geometry.py')
    geo_nodes=[n for n in geom.body if isinstance(n,ast.FunctionDef) and n.name in {'flatten','geometry_signature'}]
    geo_nodes+=ast.parse('''def geometry_cache_path(map_id):
    from ..store import settings_dir
    return settings_dir()/'navigation-cache'/f'{int(map_id)}.json'
''').body
    write('map_geometry',ast.Module(body=geo_nodes,type_ignores=[]))
    reports=read('research-reconstruction/report_io.py')
    write('report_io',ast.Module(body=ast.parse('from pathlib import Path\nimport tempfile\n').body+[n for n in reports.body if isinstance(n,ast.FunctionDef) and n.name=='atomic_write'],type_ignores=[]))
    startup=read('research-reconstruction/startup_cache.py')
    write('map_matching',ast.Module(body=[n for n in startup.body if isinstance(n,ast.FunctionDef) and n.name=='match_shapes'],type_ignores=[]))
    (out/'__init__.py').write_text('"""Isolated ports of owner-authorized controller algorithms; no old runtime dependency."""\n')
    (out/'bindings.py').write_text('"""Read-only animation bindings reused from the supported owner engine."""\nACTION_OFFSET=0x7f0\nFRAME_OFFSET=0xb78\n')
    # Explicit algorithm data only. This file contains no local character state.
    manifest=dict(owner_authorized=True,source_files=records,ported_methods=sorted(selected),bridge_methods=sorted(BRIDGE),excluded=['original publisher','original updater','MissSession','memory writers','original input workers','profiles','logs','learned movement'])
    (out/'owner-source.json').write_text(json.dumps(manifest,indent=2)+'\n')
    calls=sorted({n.func.attr for name in selected for n in ast.walk(methods[name]) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and isinstance(n.func.value,ast.Name) and n.func.value.id=='self'}-selected)
    attrs=sorted({n.attr for name in selected for n in ast.walk(methods[name]) if isinstance(n,ast.Attribute) and isinstance(n.value,ast.Name) and n.value.id=='self'})
    print(json.dumps(dict(methods=len(selected),bridge_calls=calls,attributes=attrs),indent=2))
    for record in records:
        if hashlib.sha256((owner/record['source']).read_bytes()).hexdigest()!=record['sha256']:raise RuntimeError('Original source changed during import')


if __name__=='__main__':main()
