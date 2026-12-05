"""Geometría, conservación de IDs y protección de referencias, sin Revit."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from test_revit_layout import namespace, ROOT

sys.path.insert(0, str(ROOT / 'src/revit'))
import datos

T = 0.10
LEVELS = {'Zapata': 30, 'Dentellón': 1668425}
IDS = {'talon':1714265, 'puntera':1714854, 'dentellon':1714493}


def ns(*names, **extra):
    return namespace(*names, SOLADO_T=T, LEVELS=LEVELS, SOLADO_IDS=IDS,
                     close=lambda a,b,tol=1e-3: abs(a-b)<=tol, **extra)



class ViewportTitleTests(unittest.TestCase):
    def setUp(self):
        self.n = namespace('viewport_label_targets', 'documentation_targets_ids',
                           VIEW_SCREEN=(1,2), VIEW_FOOTING=(3,4), VIEW_FOOTING_TOP=4,
                           VIEW_TRANSVERSE=5, VIEW_ISOMETRIC=6)

    def test_model_titles_use_upper_footing_spacing_without_mutating_master(self):
        states = {str(i): dict(view_id=i, label_offset_m=[.012+i/1000, -.02, 0],
                               label_line_length_m=.25, center_m=[.2,.3,0])
                  for i in range(1,9)}
        states['4']['label_offset_m'][1] = -.00911811
        states['3']['label_offset_m'][1] = -.00911811
        target = self.n['viewport_label_targets'](states)
        self.assertEqual(set(target), set(map(str,range(1,7))))
        for key, offset in target.items():
            self.assertEqual(offset, [states[key]['label_offset_m'][0], -.00911811, 0])
        self.assertEqual(states['1']['label_offset_m'][1], -.02)
        self.assertEqual(states['1']['label_line_length_m'], .25)

    def test_missing_upper_title_falls_back_to_lower_and_preserves_hidden_titles(self):
        states = {'1':dict(view_id=1,label_offset_m=[.012,-.022,0]),
                  '3':dict(view_id=3,label_offset_m=[.012,-.008,0]),
                  '4':dict(view_id=4), '5':dict(view_id=5)}
        self.assertEqual(self.n['viewport_label_targets'](states),
                         {'1':[.012,-.008,0], '3':[.012,-.008,0]})
        del states['3']
        self.assertEqual(self.n['viewport_label_targets'](states), {})

    def test_set_and_verify_uses_target_and_preserves_other_properties(self):
        master=dict(view_id=1, viewport_id=10,sheet_id=20,rotation='0',scale=20,
                    type_id=123,pinned=True,detail_number='5',center_m=[.2,.3,0],
                    label_offset_m=[.0125,-.022,0],label_line_length_m=.25)
        state=dict(master,center_m=[.21,.32,0])
        vp=SimpleNamespace(ViewId=SimpleNamespace(Value=1),Pinned=True,
                           LabelOffset=tuple(state['label_offset_m']),LabelLineLength=.25,
                           SetBoxCenter=lambda point:state.update(center_m=list(point)))
        def snapshot(e):
            return dict(state,pinned=e.Pinned,label_offset_m=list(e.LabelOffset),
                        label_line_length_m=e.LabelLineLength)
        n=namespace('set_documentation_viewport','verify_viewport','documentation_targets_ids',
                    VIEW_SCREEN=(1,2),VIEW_FOOTING=(3,4),VIEW_TRANSVERSE=5,
                    placed_viewports=lambda sheet:{10:vp},get=lambda i:None,
                    eid=lambda v:v.id,viewport_snapshot=snapshot,
                    DB=SimpleNamespace(XYZ=lambda *a:tuple(a)),ft=lambda x:x,
                    doc=SimpleNamespace(Regenerate=lambda:None),
                    check=lambda a,b,msg,tol:self.assertAlmostEqual(a,b,delta=tol))
        view=SimpleNamespace(id=1,CropBoxActive=False)
        r={};target=[.0125,-.00911811,0]
        n['set_documentation_viewport'](view,r,master,target)
        self.assertEqual(r['after']['label_offset_m'],target)
        self.assertEqual(r['after']['center_m'],master['center_m'])
        self.assertEqual(r['after']['label_line_length_m'],.25)
        self.assertTrue(vp.Pinned)
        self.assertEqual(master['label_offset_m'][1],-.022)
        self.assertEqual(n['verify_viewport'](view,r)['label_offset_m'],target)


class SoladoTests(unittest.TestCase):
    def test_all_nine_from_real_design(self):
        n = ns('geometric_target','solado_target')
        expected = {'M01':1.10,'M02':1.075,'M03':1.175,'M04-A':1.45,
                    'M04-B':1.70,'M05-A':1.875,'M05-B':1.75,'M06':1.05,'M07':1.05}
        targets = datos.cargar(ROOT)
        self.assertEqual(set(targets), set(expected))
        for w,target in targets.items():
            g = target['geometry']; L=target['module_m']
            e = n['geometric_target'](g,L,-.20318213,4.5,g['dk']>0)
            sol = n['solado_target'](e)
            with self.subTest(w=w):
                self.assertAlmostEqual(sum(x['volume'] for x in sol.values()),expected[w])
                self.assertEqual(set(sol),set(IDS) if g['dk'] else {'continuo'})
                parts=sorted(sol.values(),key=lambda r:r['min_m'][0])
                self.assertAlmostEqual(parts[0]['min_m'][0], e['zapata']['min_m'][0])
                self.assertAlmostEqual(parts[-1]['max_m'][0], e['zapata']['max_m'][0])
                for a,b in zip(parts,parts[1:]):
                    self.assertAlmostEqual(a['max_m'][0],b['min_m'][0])
                for x in parts:
                    self.assertAlmostEqual(x['max_m'][2]-x['min_m'][2],.10)
                    self.assertAlmostEqual(x['max_m'][1]-x['min_m'][1],L)
                self.assertAlmostEqual(min(x['min_m'][2] for x in parts),-g['dk']-.10)

    def test_taper_uses_key_not_screen(self):
        n = ns('geometric_target','solado_target')
        g = dict(Hp=4,bp=.4,bh=2,bf1=.45,bf2=.3,t=.4,bk=.3,dk=.6,B=2.85)
        e=n['geometric_target'](g,5,0,0,True)
        s=n['solado_target'](e)
        self.assertAlmostEqual(s['dentellon']['max_m'][0],.30)
        self.assertAlmostEqual(s['puntera']['max_m'][0]-s['puntera']['min_m'][0],.55)
        self.assertAlmostEqual(sum(a['volume'] for a in s.values()),1.425)

    def test_envelopes_include_solado_only_where_needed(self):
        n = ns('geometric_target','solado_target','documentation_targets','isometric_target',
               VIEW_SCREEN=(1,2), VIEW_FOOTING=(3,4), VIEW_TRANSVERSE=5)
        for dk in (.6,0):
            g=dict(Hp=4,bp=.4,bh=2,bf1=.3,bf2=.3,t=.4,bk=.3 if dk else 0,dk=dk,B=2.7)
            e=n['geometric_target'](g,5,0,0,bool(dk))
            old=n['isometric_target'](e)
            ex=dict(e,solados=n['solado_target'](e))
            lo,hi=n['isometric_target'](ex)
            self.assertEqual(lo[:2],old[0][:2]);self.assertEqual(hi,old[1]);self.assertAlmostEqual(lo[2],-dk-.1)
            views=n['documentation_targets'](ex)
            self.assertAlmostEqual(views[5][0][2],-dk-.1)
            self.assertAlmostEqual(views[1][0][2],-dk)
            self.assertAlmostEqual(views[2][0][2],-dk)
            self.assertEqual(views[1],n['documentation_targets'](e)[1])
            self.assertEqual(views[4],n['documentation_targets'](e)[4])
            self.assertEqual(views[3],n['documentation_targets'](e)[3])

    def test_elevation_bottom_margin_only(self):
        def point(x,y,z):
            return SimpleNamespace(X=x,Y=y,Z=z)
        box=SimpleNamespace(Min=point(-1,-1,-.5),Max=point(1,1,0),
            Transform=SimpleNamespace(Inverse=SimpleNamespace(OfPoint=lambda p:point(p.Y,p.Z,p.X))))
        n=ns('crop_expected',DB=SimpleNamespace(XYZ=point),ft=lambda m:m,
             eid=lambda v:v.id,VIEW_SCREEN=(1,2),CROP_HORIZONTAL_MARGIN_M=.20,
             CROP_VERTICAL_MARGIN_M=.05,CROP_ELEVATION_BOTTOM_MARGIN_M=.02)
        for vid in (1,2,3,4,5):
            lo,hi=n['crop_expected'](SimpleNamespace(id=vid,CropBox=box),[0,0,-.6],[.3,5,2.6])
            self.assertAlmostEqual(lo[0],-.20)
            self.assertAlmostEqual(lo[1],-.62 if vid in (1,2) else -.65)
            self.assertAlmostEqual(hi[0],5.20)
            self.assertAlmostEqual(hi[1],2.65)
            self.assertEqual((lo[2],hi[2]),(-.5,0))

    def test_keep_and_replace_and_merge(self):
        levels={30:0,1668425:-.6}
        n=ns('geometric_target','solado_target','solado_same','solado_reference',
             'prepare_solados','update_solados',get=lambda i: SimpleNamespace(ProjectElevation=levels[i]) if i in levels else i,
             scaled=lambda a:a,eid=lambda e:e,doc=SimpleNamespace(Regenerate=lambda:None))
        g=dict(Hp=2.2,bp=.4,bh=1.5,bf1=.3,bf2=.3,t=.4,bk=.3,dk=.6,B=2.2)
        base=n['solado_target'](n['geometric_target'](g,5,0,0,True))
        state={r:dict(level_id=LEVELS[v['level']],level_elevation_m=v['max_m'][2],offset_m=0,bbox={k:v[k] for k in ('min_m','max_m')},volume_m3=v['volume'],structural=True) for r,v in base.items()}
        events=[]
        n['release_solado_alignments']=lambda rep:events.append('unlock')
        n['remove_solado']=lambda e,rep:events.append(('delete',e))
        n['solado_record']=lambda e:state[next(r for r,i in IDS.items() if i==e)]
        def create(ref,old,role):
            self.assertEqual(ref['structural'],old['structural'])
            events.append(('create',role));return 100+len(events)
        n['create_solado']=create
        n['validate_solados']=lambda ids,expected:dict(ids=ids)
        def run(g):
            exp=n['geometric_target'](g,5,0,0,bool(g['dk']))
            rep={}; keep=n['prepare_solados'](exp,state,rep)
            events.append('geometry');levels[1668425]=-g['dk'] if g['dk'] else -.6
            result=n['update_solados'](exp,rep,state,keep)
            return result,rep
        result,rep=run(g)
        self.assertEqual(result,IDS);self.assertEqual(events,['geometry'])
        events.clear();g.update(bp=.35,B=2.15,dk=.55)
        result,rep=run(g)
        self.assertEqual(events,['unlock',('delete',IDS['puntera']),('delete',IDS['dentellon']),'geometry',('create','puntera'),('create','dentellon')])
        self.assertEqual(result['talon'],IDS['talon'])
        self.assertAlmostEqual(rep['solado_expected']['dentellon']['offset_m'],0)
        self.assertAlmostEqual(rep['solado_expected']['dentellon']['max_m'][2],-.55)
        events.clear();g.update(dk=0,bk=0)
        result,rep=run(g)
        self.assertEqual(events,['unlock']+[('delete',i) for i in IDS.values()]+['geometry',('create','continuo')])
        self.assertEqual(set(result),{'continuo'})
        events.clear();state['puntera']['structural']=False
        with self.assertRaisesRegex(RuntimeError,'Structural de talón y puntera'):
            run(g)
        self.assertEqual(events,[])
        state['talon']['structural']=False
        result,rep=run(g)
        self.assertIs(rep['solado_expected']['continuo']['structural'],False)

    def test_create_preserves_structural_flag(self):
        calls=[]
        class Loop(list):
            Append=list.append
        class GenericList(list):
            Add=list.append
        class Floor:
            @staticmethod
            def Create(*args):
                calls.append(args)
                return SimpleNamespace(Id=101)
        db=SimpleNamespace(Floor=Floor,CurveLoop=Loop,XYZ=lambda *a:a,
            Line=SimpleNamespace(CreateBound=lambda a,b:(a,b)),ElementId=lambda x:x)
        n=ns('create_solado',DB=db,List={Loop:GenericList},ft=lambda a:a,
            get=lambda a:SimpleNamespace(Id=a),doc=object(),SOLADO_TYPE_ID=1714268,
            param_set=lambda *a:None)
        ref=dict(min_m=[0,0,-.1],max_m=[1,5,0],level='Zapata',level_id=30,offset_m=0)
        for structural in (False,True):
            with self.subTest(structural=structural):
                n['create_solado'](ref,dict(structural=structural,mark='Solado-Talon',comments=None),'talon')
                self.assertEqual(calls[-1][4:],(structural,None,0.0))
                self.assertIs(calls[-1][4],structural)

    def test_record_accepts_both_structural_values(self):
        class Level:
            ProjectElevation=0
        class Floor:
            LevelId=SimpleNamespace(Value=30)
            def GetTypeId(self):return SimpleNamespace(Value=1714268)
        for flag in (0,1,None):
            n=ns('solado_record',DB=SimpleNamespace(Floor=Floor,Level=Level),doc=SimpleNamespace(GetElement=lambda _:Level()),SOLADO_TYPE_ID=1714268,
                val=lambda e,k,*a:flag if k=='FLOOR_PARAM_IS_STRUCTURAL' else 0,
                eid=lambda e:1,type_info=lambda e:{},bbox=lambda e:{},scaled=lambda *a:0,FT_M=.3048)
            if flag is None:
                with self.assertRaisesRegex(RuntimeError,'No se pudo leer Structural'):
                    n['solado_record'](Floor())
            else:self.assertIs(n['solado_record'](Floor())['structural'],bool(flag))

    def test_validate_rejects_changed_structural_flag(self):
        ref=dict(min_m=[0,0,-.1],max_m=[1,5,0],level='Zapata',volume=.5,structural=True)
        rec=dict(level_id=30,level_elevation_m=0,offset_m=0,bbox={k:ref[k] for k in ('min_m','max_m')},volume_m3=.5,structural=False)
        f=SimpleNamespace(GetTypeId=lambda:SimpleNamespace(Value=1714268))
        n=ns('validate_solados',solado_snapshot=lambda ids:{'continuo':rec},collect=lambda cls:[f],
            DB=SimpleNamespace(Floor=object),eid=lambda e:1,SOLADO_TYPE_ID=1714268,
            check=lambda a,b,*args: self.assertAlmostEqual(a,b))
        with self.assertRaisesRegex(RuntimeError,'Structural del solado no conservado'):
            n['validate_solados']({'continuo':1},{'continuo':ref})
        rec['structural']=True
        self.assertEqual(n['validate_solados']({'continuo':1},{'continuo':ref})['total_volume_m3'],.5)

    def test_alternative_level_and_offset_baseline(self):
        ref=dict(min_m=[0,0,-.7],max_m=[.3,5,-.6],level='Dentellón',volume=.15)
        f=SimpleNamespace(GetTypeId=lambda:SimpleNamespace(Value=1714268))
        for level_id,elevation,offset in ((30,0,-.6),(1668425,-.6,0),(30,0,-.5)):
            rec=dict(level_id=level_id,level_elevation_m=elevation,offset_m=offset,
                     bbox={k:ref[k] for k in ('min_m','max_m')},volume_m3=.15,structural=True)
            n=ns('validate_solados',solado_snapshot=lambda ids:{'dentellon':rec},
                 collect=lambda cls:[f],DB=SimpleNamespace(Floor=object),eid=lambda e:1,
                 SOLADO_TYPE_ID=1714268,check=lambda a,b,*args: self.assertAlmostEqual(a,b))
            if offset == -.5:
                with self.assertRaises(AssertionError):
                    n['validate_solados']({'dentellon':1},{'dentellon':ref})
            else:
                self.assertAlmostEqual(n['validate_solados']({'dentellon':1},{'dentellon':ref})['total_volume_m3'],.15)

    def test_offset_after_level_changes(self):
        n=ns('solado_reference','solado_same')
        for level_id,elevation,offset in ((30,0,-.55),(1668425,-.55,0),(1668425,-.6,.05)):
            ref=dict(min_m=[0,0,-.65],max_m=[.3,5,-.55],level='Dentellón',volume=.15)
            old=dict(level_id=level_id,level_elevation_m=elevation,structural=True)
            n['solado_reference'](ref,old)
            self.assertEqual(ref['level_id'],level_id)
            self.assertAlmostEqual(ref['offset_m'],offset)
            self.assertTrue(ref['structural'])
            got=dict(old,offset_m=offset,bbox={k:ref[k] for k in ('min_m','max_m')},volume_m3=.15)
            self.assertTrue(n['solado_same'](got,ref))
            got['offset_m']=-.6
            self.assertFalse(n['solado_same'](got,ref))

    def test_create_uses_actual_level_and_offset(self):
        calls=[]; params=[]
        class Loop(list):
            Append=list.append
        class GenericList(list):
            Add=list.append
        class Floor:
            @staticmethod
            def Create(*args):
                calls.append(args)
                return SimpleNamespace(Id=101)
        db=SimpleNamespace(Floor=Floor,CurveLoop=Loop,XYZ=lambda *a:a,
            Line=SimpleNamespace(CreateBound=lambda a,b:(a,b)),ElementId=lambda x:x)
        n=ns('create_solado',DB=db,List={Loop:GenericList},ft=lambda a:a/.3048,
            get=lambda a:SimpleNamespace(Id=a),doc=object(),SOLADO_TYPE_ID=1714268,
            param_set=lambda *a:params.append(a))
        ref=dict(min_m=[0,0,-.65],max_m=[.3,5,-.55],level='Dentellón',level_id=30,offset_m=-.55)
        n['create_solado'](ref,dict(structural=True,mark=None,comments=None),'dentellon')
        self.assertEqual(calls[-1][3],30)
        self.assertEqual(params[-1][1],'FLOOR_HEIGHTABOVELEVEL_PARAM')
        self.assertAlmostEqual(params[-1][2],-.55/.3048)

    def test_delete_once_allows_annotation_dependencies(self):
        calls = []
        def delete(ident):
            calls.append(ident)
            return [SimpleNamespace(Value=i) for i in (ident,1714978,1714979,1715170)]
        n = ns('remove_solado', eid=lambda e:e, protected_model_ids=lambda:{1714854,1669681},
               doc=SimpleNamespace(Delete=delete), DB=SimpleNamespace(ElementId=lambda n:n))
        rep={}; n['remove_solado'](1714854,rep)
        self.assertEqual(calls,[1714854]); self.assertEqual(len(rep['solado_deleted_ids']),4)
        n['doc'].Delete=lambda ident:[SimpleNamespace(Value=i) for i in (ident,1669681)]
        with self.assertRaisesRegex(RuntimeError,'elementos principales'):
            n['remove_solado'](1714854,{})

    def test_annotation_changes_are_reportable(self):
        n=ns('annotation_changes')
        self.assertEqual(n['annotation_changes']({'1':[10], '2':[20]}, {'1':[10], '3':[30]}),
                         {'2':{'before':[20],'after':None}, '3':{'before':None,'after':[30]}})
        self.assertEqual(n['annotation_changes']({'1':[10]},{'1':[10]}),{})

    def test_transaction_errors_logged_and_rolled_back(self):
        events=[]
        target=SimpleNamespace()
        def fail(sev):
            return SimpleNamespace(GetSeverity=lambda:sev,GetDescriptionText=lambda:'Constraints are not satisfied',GetFailingElementIds=lambda:[SimpleNamespace(Value=1715271)])
        opt=SimpleNamespace(SetClearAfterRollback=lambda v:events.append(('clear',v)))
        fa=SimpleNamespace(GetDocument=lambda:SimpleNamespace(Equals=lambda d:d is target),
            GetFailureMessages=lambda:[fail('Warning'),fail('Error')],GetFailureHandlingOptions=lambda:opt,
            SetFailureHandlingOptions=lambda v:events.append('options'))
        args=SimpleNamespace(GetFailuresAccessor=lambda:fa,SetProcessingResult=lambda v:events.append(v))
        n=ns('failure_callback',DB=SimpleNamespace(FailureProcessingResult=SimpleNamespace(ProceedWithRollBack='rollback')))
        rep={};n['failure_callback'](target,rep,args)
        self.assertEqual(events,[('clear',True),'options','rollback'])
        self.assertEqual(rep['transaction_failures'][-1]['ids'],[1715271])
        events.clear();rep={};fa.GetFailureMessages=lambda:[fail('Warning')]
        n['failure_callback'](target,rep,args)
        self.assertEqual(events,[]);self.assertEqual(len(rep['transaction_failures']),1)
        rep={};n['failure_callback'](object(),rep,args);self.assertEqual(rep,{})

    def test_preparation_precedes_level_and_grid_changes(self):
        src=(ROOT/'src/revit/generador.py').read_text()
        body=src[src.index('def generate(wall, mode):'):src.index('def digest(path):')]
        self.assertLess(body.index('prepare_solados(planned'),body.index('set_level("Dentellón"'))
        self.assertLess(body.index('prepare_solados(planned'),body.index('deletion_probe(report'))
        self.assertLess(body.index('set_level("Dentellón"'),body.index('update_solados(exp'))

if __name__=='__main__':unittest.main()
