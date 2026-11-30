"""Control independiente sobre el texto S2K ya serializado, antes de publicarlo."""
from collections import defaultdict
from math import dist

from .modelo import comprobar
from .tablas import leer


def verificar(texto, modelo):
    t = leer(texto)
    h,d = modelo.hoja,modelo.d
    xyz = {f['Joint']: tuple(float(f[k]) for k in ('XorR','Y','Z')) for f in t['JOINT COORDINATES']}
    nudos = {f['Area']: [f['Joint'+str(i)] for i in range(1,5)] for f in t['CONNECTIVITY - AREA']}
    prop = {f['Section']: float(f['Thickness']) for f in t['AREA SECTION PROPERTIES']}
    sec = {f['Area']: f['Section'] for f in t['AREA SECTION ASSIGNMENTS']}
    off = {f['Area']: [float(f[f'Offset{i}']) for i in range(1,5)]
           for f in t.get('AREA OVERWRITES - JOINT OFFSETS',[])}
    thick = {f['Area']: [float(f[f'Thick{i}']) for i in range(1,5)]
             for f in t.get('AREA OVERWRITES - THICKNESS',[])}
    assert_ids = set(nudos)
    if assert_ids != set(sec) or assert_ids != {r['Area'] for r in t['AREA DESIGN PROCEDURES']}:
        raise ValueError('Falta una sección o procedimiento de diseño')
    vecinos = defaultdict(set)
    def unir(a,b):
        vecinos[a].add(b)
        vecinos[b].add(a)
    for ns in nudos.values():
        for a,b in zip(ns,ns[1:]+ns[:1]):
            unir(a,b)
    for r in t['CONNECTIVITY - LINK']:
        unir(r['JointI'],r['JointJ'])
    visitados = set()
    cola = [next(iter(xyz))]
    while cola:
        n = cola.pop()
        if n not in visitados:
            visitados.add(n)
            cola.extend(vecinos[n]-visitados)
    if visitados != set(xyz):
        raise ValueError('La malla tiene componentes desconectados')
    cargas = defaultdict(lambda:[0.,0.,0.])
    areas = {}
    def sumar(p,x,z,fx,fz,m=0):
        v = cargas[p]
        v[0] += fx
        v[1] += fz
        v[2] += z*fx-x*fz+m
    for a,ns in nudos.items():
        p,q,r,s = (xyz[n] for n in ns)
        u = [b-c for b,c in zip(q,p)]
        v = [b-c for b,c in zip(s,p)]
        nx,ny,nz = (u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0])
        area = dist(p,q)*dist(p,s)
        if area<=0 or ny!=0 or not ((nx>0 and nz==0) or (nz>0 and nx==0)):
            raise ValueError(f'Orientación o área inválida en {a}')
        centro = [(p[i]+r[i])/2 for i in range(3)]
        nx,nz = nx/area,nz/area
        areas[a] = area,nx,nz,centro
        bs = thick.get(a,[prop[sec[a]]]*4)
        os = off.get(a,[0.]*4)
        if sec[a].startswith('pantalla'):
            for n,b,o in zip(ns,bs,os):
                x,y,z = xyz[n]
                esperado = d.bf1+(d.bf2-d.bf1)*(z-d.t)/d.Hp
                comprobar(b,esperado,f'Pantalla {a}/espesor nudo {n}')
                comprobar(x+nx*(o+b/2),d.back,f'Pantalla {a}/trasdós nudo {n}')
                comprobar(x+nx*(o-b/2),d.back-esperado,f'Pantalla {a}/intradós nudo {n}')
        # Integración Q4 exacta de espesor y del producto espesor por offset.
        bm = sum(bs)/4
        bo = sum(bs[i]*sum(w*os[(i+j)%4] for j,w in enumerate((4,2,1,2)))
                 for i in range(4))/36
        sumar('Pprop',centro[0]+nx*bo/bm,centro[2],0,-d.conc*bm*area)
    for f in t.get('AREA LOADS - UNIFORM',[]):
        area,nx,nz,(x,y,z) = areas[f['Area']]
        fuerza = area*float(f['UnifLoad'])
        sumar(f['LoadPat'],x,z,fuerza if f['Dir']=='X' else 0,fuerza if f['Dir']=='Z' else 0)
    valores = {(f['Joint'],f['Pattern']):float(f['Value']) for f in t.get('JOINT PATTERN ASSIGNMENTS',[])}
    # Integración consistente de cada presión bilineal (matriz de masa Q4).
    for f in t.get('AREA LOADS - SURFACE PRESSURE',[]):
        a = f['Area']
        area,nx,nz,_ = areas[a]
        ns = nudos[a]
        ps = [valores[n,f['JtPattern']] for n in ns]
        signo = -1 if f['Face']=='Top' else 1
        for i,n in enumerate(ns):
            carga = signo*float(f['Pressure'])*area*sum(w*ps[(i+j)%4] for j,w in enumerate((4,2,1,2)))/36
            x,y,z = xyz[n]
            sumar(f['LoadPat'],x,z,carga*nx,carga*nz)
    for f in t.get('JOINT LOADS - FORCE',[]):
        x,y,z = xyz[f['Joint']]
        sumar(f['LoadPat'],x,z,float(f['F1']),float(f['F3']),float(f['M2']))
    knm = lambda k:h.valor(k,'(kN/m)')
    mom = lambda k:h.valor(k,'kN')
    mx = h.valor
    previsto = {'Pprop':(0,-sum(knm(k) for k in ('Wb','Wf','Wk')),
                         sum(knm('W'+k)*mx('x'+k,'m') for k in ('b','f','k'))),
                'Relleno':(0,-knm('Wr'),knm('Wr')*mx('xr','m')),
                'SCarga':(0,-knm('Wq'),mom('Mwq')),
                'Subpresion':(0,knm('U'),-mom('MU')),
                'Pact':(-knm('Ps'),0,-mom('Ms')),'Qact':(-knm('Pq'),0,-mom('Mq')),
                'AguaR':(-knm('Pwr'),0,-mom('Mwr')),'AguaF':(knm('Pwf'),0,mom('Mwf')),
                'PE':(-d.pe,0,-d.pe*d.zE)}
    for patron,esperado in previsto.items():
        for k,(a,b) in enumerate(zip(cargas[patron],esperado)):
            comprobar(a/d.bw,b,f'{patron}/componente {k}')
    declarados = {r['LoadPat'] for r in t['LOAD PATTERN DEFINITIONS']}
    combinados = t['CASE - STATIC 1 - LOAD ASSIGNMENTS']
    if set(cargas)-declarados or {f['LoadName'] for f in combinados}-declarados:
        raise ValueError('Acciones sin patrón declarado')
    factores = {f['LoadName']:float(f['LoadSF']) for f in combinados if f['Case']=='E060'}
    ultimos = {k:(1.4 if k=='Pprop' else 1.7) for k in previsto if k!='PE'}
    if factores != ultimos:
        raise ValueError('La combinación estructural difiere de la referencia')
    for j in range(3):
        demanda = sum(sf*cargas[k][j] for k,sf in factores.items())/d.bw
        comprobar(demanda,sum(sf*previsto[k][j] for k,sf in ultimos.items()),f'E060/componente {j}')
    request, = t['AREA DESIGN REQUESTS']
    combo, = t['COMBINATION DEFINITIONS']
    if (request['Request'],request['Group'].lower(),request['LoadCombo'],combo['ComboName'],combo['CaseName']) != (
            'ACERO','all','DIS_E060','DIS_E060','E060'):
        raise ValueError('Solicitud de diseño incompleta')
    # La excentricidad de Mathcad sí cuenta pasivo movilizado. Se añade sólo
    # para esta comparación geotécnica, nunca como carga impuesta en SAP.
    filas = h.tabla('Contacto',[str,'m','m',str])
    eta = h.vector('η')
    for i,nombre in enumerate(('EST_0','Servicio','SIS_0','SIS_Q')):
        acciones = [(float(f['LoadSF']),cargas[f['LoadName']]) for f in t['CASE - STATIC 1 - LOAD ASSIGNMENTS'] if f['Case']==nombre]
        vert = -sum(sf*v[1] for sf,v in acciones)/d.bw
        my = sum(sf*v[2] for sf,v in acciones)/d.bw
        e = d.B/2-(my+eta[i]*(mom('Mpf')-mom('Mpk')))/vert
        comprobar(e,filas[i][1],nombre+'/excentricidad')
    springs = defaultdict(list)
    for f in t['AREA SPRING ASSIGNMENTS']:
        springs[f['Area']].append((f['VecX'],f['VecZ'],f['SimpleType'],float(f['Stiffness'])))
    for a,nombre in sec.items():
        esperado = []
        if nombre=='zapata':
            esperado=[('1','0','Tension and Compression',d.kx),('0','1','Compression Only',d.kv)]
        elif nombre=='dentellón':
            esperado=[('1','0','Compression Only',d.kk)]
        actual = sorted(springs[a])
        if [v[:3] for v in actual] != [v[:3] for v in sorted(esperado)]:
            raise ValueError(f'Resortes incompatibles en {a}')
        for x,y in zip(actual,sorted(esperado)):
            comprobar(x[3],y[3],f'Resorte {a}')
    return len(xyz), len(nudos)
