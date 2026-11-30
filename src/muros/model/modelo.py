"""Malla de shells, apoyos de área y acciones de las plantillas Mathcad."""
from collections import defaultdict
from math import ceil, isclose
from types import SimpleNamespace

from .mathcad import Hoja
from .tablas import materiales, referencia


def comprobar(a, b, nombre):
    if not isclose(a, b, abs_tol=2e-6, rel_tol=2e-7):
        raise ValueError(f'{nombre}: modelo {a:.9g}, hoja {b:.9g}')


def datos(hoja):
    leer = hoja.valor
    d = SimpleNamespace()
    for k in ('Hp','bp','bf1','bf2','bh','bk','t','dk','bw','B','H','Hwr','Hwf','zE'):
        setattr(d, k, leer(k, 'm'))
    if min(d.Hp,d.bf1,d.bf2,d.bh,d.t,d.bw) <= 0 or min(d.bp,d.bk,d.dk,d.Hwr,d.Hwf)<0:
        raise ValueError('Dimensiones o niveles de agua fuera del dominio')
    if (d.bk == 0) != (d.dk == 0) or d.bk > d.bp+d.bf1:
        raise ValueError('Dimensiones incompatibles del dentellón')
    comprobar(d.B, d.bp+d.bf1+d.bh, 'B')
    comprobar(d.H, d.t+d.Hp, 'H')
    d.back = d.bp+d.bf1
    d.axis = d.back-d.bf1/2
    d.key = d.back-d.bk/2
    d.gamma, d.sat, d.water, d.conc = [leer(k,'(kN/m^3)') for k in ('γrell','γsat','γw','γc')]
    d.fc, d.fy, d.q = [leer(k,'kPa') for k in ("f'c","f'y",'q')]
    d.ka = leer('Ka')
    d.kv = leer('ks','(kN/m^3)')
    d.kx = leer('kh_base','(kN/m^3)')
    d.kk = leer('kh_dent','(kN/m^3)') if d.dk else 0
    if min(d.kv,d.kx,d.fc,d.fy)<=0 or (d.dk and d.kk<=0):
        raise ValueError('Rigidez o resistencia no positiva')
    d.bar = leer('ϕbarra','m')
    d.cover = {'pantalla': d.bf1-leer('dpantalla','m'), 'zapata': d.t-leer('dtalón','m')}
    if d.dk:
        d.cover['dentellón'] = d.bk-leer('ddentellón','m')
    d.pe = leer('PE','(kN/m)')
    d.kh, d.hq, d.vq = [hoja.vector(k) for k in ('kh','hq','vq')]
    if any(len(v)!=4 for v in (d.kh,d.hq,d.vq)) or d.kh[:2] != [0,0] or leer('kvE') != 0:
        raise ValueError('Cambió la definición de los cuatro escenarios de la plantilla')
    return d


def niveles(puntos):
    cortes = sorted(set(round(x,10) for x in puntos))
    puntos = [cortes[0]]
    for a,b in zip(cortes,cortes[1:]):
        n = max(1,ceil(round((b-a)/0.50,9)))
        puntos.extend(a+(b-a)*i/n for i in range(1,n+1))
    return puntos


def integral(a,b,funcion,cortes=()):
    # Regla de Gauss de dos puntos. Exacta para las funciones por tramos usadas aquí.
    puntos = [a]+sorted({z for z in cortes if a<z<b})+[b]
    total = 0.
    for lo,hi in zip(puntos,puntos[1:]):
        m, r = (lo+hi)/2,(hi-lo)/2
        total += r*(funcion(m-r/3**0.5)+funcion(m+r/3**0.5))
    return total


class Modelo:
    def __init__(self, ruta, antiguas):
        self.hoja = Hoja(ruta.read_bytes())
        self.d = datos(self.hoja)
        self.ref, self.base, heredadas = referencia(antiguas,ruta.stem)
        self.tablas = defaultdict(list, heredadas)
        self.nudos = {}
        self.patrones = {}
        self.fuerzas = defaultdict(lambda: [0.,0.])
        self.secciones = {}
        d = self.d
        materiales(self.tablas,d.fc,d.fy,d.conc)
        self.construir()
        self.casos()

    def add(self,tabla,**fila):
        self.tablas[tabla].append(fila)

    def nudo(self,x,y,z):
        xyz = tuple(round(v,10) for v in (x,y,z))
        if xyz not in self.nudos:
            n = len(self.nudos)+1
            self.nudos[xyz] = n
            self.add('JOINT COORDINATES', Joint=n, CoordSys='GLOBAL', CoordType='Cartesian',
                     XorR=xyz[0],Y=xyz[1],Z=xyz[2],SpecialJt='No')
        return self.nudos[xyz]

    def shell(self,tipo,espesor,nudos,offset=0):
        clave = (tipo,round(espesor,10))
        if clave not in self.secciones:
            nombre = tipo if not any(t==tipo for t,_ in self.secciones) else f'{tipo}_{len(self.secciones)}'
            self.secciones[clave] = nombre
            props = next(r.copy() for r in self.base['AREA SECTION PROPERTIES'] if r['Section']==tipo)
            for k in ('GUID','Notes'):
                props.pop(k,None)
            props.update(Section=nombre,Thickness=espesor,BendThick=espesor)
            self.add('AREA SECTION PROPERTIES',**props)
            c = self.d.cover[tipo]
            c1,c2 = (c,c+self.d.bar) if tipo=='zapata' else (c+self.d.bar,c)
            if c<=0 or espesor <= 2*max(c1,c2):
                raise ValueError(f'{nombre}: no caben las capas de refuerzo')
            self.add('AREA SECTION PROPERTY DESIGN PARAMETERS',Section=nombre,RebarMat='rebar',
                     RebarOpt='Two Layers',CoverTop1=c1,CoverBot1=c1,CoverTop2=c2,CoverBot2=c2)
        a = len(self.tablas['CONNECTIVITY - AREA'])+1
        self.add('CONNECTIVITY - AREA',Area=a,**{f'Joint{i}':n for i,n in enumerate(nudos,1)})
        self.add('AREA SECTION ASSIGNMENTS',Area=a,Section=self.secciones[clave],MatProp='Default')
        self.add('AREA DESIGN PROCEDURES',Area=a,DesignProc='Concrete Shell Design')
        if offset:
            self.add('AREA OVERWRITES - JOINT OFFSETS',Area=a,OffsetOver='Object',
                     **{f'Offset{i}':offset for i in range(1,5)})
        return a

    def resorte(self,a,k,eje,bilateral=False):
        self.add('AREA SPRING ASSIGNMENTS',Area=a,Type='Simple',Stiffness=k,
                 SimpleType='Tension and Compression' if bilateral else 'Compression Only',
                 Face='Bottom',Dir1Type='User Vector',CoordSys='GLOBAL',
                 VecX=int(eje=='X'),VecY=0,VecZ=int(eje=='Z'))

    def uniforme(self,a,patron,eje,p):
        if p:
            self.add('AREA LOADS - UNIFORM',Area=a,LoadPat=patron,CoordSys='GLOBAL',Dir=eje,UnifLoad=p)

    def presion(self,a,nudos,patron,cara,valores):
        if any(valores):
            for n,v in zip(nudos,valores):
                self.patrones[n,patron] = v
            self.add('AREA LOADS - SURFACE PRESSURE',Area=a,LoadPat=patron,Face=cara,Pressure=1,JtPattern=patron)

    def fuerza(self,n,patron,fx,my=0):
        f = self.fuerzas[n,patron]
        f[0] += fx
        f[1] += my

    def construir(self):
        d = self.d
        for eje, cotas in [('X', [0, d.axis, d.B]), ('Y', [0, d.bw]),
                           ('Z', [-d.dk, 0, d.t, d.H])]:
            for cota in sorted(set(cotas)):
                opciones = dict(AllVisible='Yes', BubbleSize=1) if eje == 'X' and cota == 0 else {}
                self.add('GRID LINES', CoordSys='GLOBAL', AxisDir=eje, XRYZCoord=cota,
                         LineType='Primary', LineColor='Gray8Dark', Visible='Yes',
                         BubbleLoc='End', **opciones)
        ys = niveles([0,d.bw])
        xs = niveles([0,d.B,d.bp,d.back,d.axis]+([d.key] if d.dk else []))
        zs = niveles([d.t,d.H]+[z for z in (d.Hwr,d.Hwf,d.zE) if d.t<z<d.H])
        def esp(z):
            return d.bf1+(d.bf2-d.bf1)*(z-d.t)/d.Hp
        def suelo(z):
            mojado = max(0,min(d.Hwr,d.H)-z)
            return d.ka*(d.gamma*(d.H-z)+(d.sat-d.water-d.gamma)*mojado)
        def agua(nivel,z):
            return d.water*max(nivel-z,0)
        def u(x):
            return d.water*(d.Hwf+(d.Hwr-d.Hwf)*x/d.B)
        def gamma(z):
            return d.sat if z < d.Hwr else d.gamma
        wr = integral(d.t,d.H,gamma,[d.Hwr])
        zr = integral(d.t,d.H,lambda z:z*gamma(z),[d.Hwr])/wr
        for y in ys:
            n0,n1 = self.nudo(d.axis,y,0),self.nudo(d.axis,y,d.t)
            link = len(self.tablas['CONNECTIVITY - LINK'])+1
            self.add('CONNECTIVITY - LINK',Link=link,JointI=n0,JointJ=n1)
            self.add('LINK PROPERTY ASSIGNMENTS',Link=link,LinkProp='link',LinkFDProp='None',PropMod=1)
        for y0,y1 in zip(ys,ys[1:]):
            dy = y1-y0
            for lo,hi in zip(xs,xs[1:]):
                coords = [(lo,y0,0),(hi,y0,0),(hi,y1,0),(lo,y1,0)]
                ns = [self.nudo(*v) for v in coords]
                a = self.shell('zapata',d.t,ns,d.t/2)
                self.resorte(a,d.kv,'Z')
                self.resorte(a,d.kx,'X',True)
                self.presion(a,ns,'Subpresion','Bottom',[u(x) for x,y,z in coords])
                # Inercias por unidad de kh, trasladadas con su momento a z=0.
                for n in ns:
                    f = -(hi-lo)*dy/4*d.t*d.conc
                    self.fuerza(n,'Iprop',f,f*d.t/2)
                if (hi+lo)/2>d.back:
                    self.uniforme(a,'Relleno','Z',-wr)
                    self.uniforme(a,'SCarga','Z',-d.q)
                    for n in ns:
                        f = -(hi-lo)*dy/4
                        self.fuerza(n,'Irell',f*wr,f*wr*zr)
                        self.fuerza(n,'Itraf',f*d.q,f*d.q*d.H)
            for lo,hi in zip(zs,zs[1:]):
                coords = [(d.axis,y0,lo),(d.axis,y1,lo),(d.axis,y1,hi),(d.axis,y0,hi)]
                ns = [self.nudo(*v) for v in coords]
                b0,b1 = esp(lo),esp(hi)
                bm = (b0+b1)/2
                # Centroide horizontal exacto de la franja con trasdós vertical.
                xc = d.back-(b0*b0+b0*b1+b1*b1)/(6*bm)
                if isclose(b0,b1,abs_tol=1e-12,rel_tol=0):
                    a = self.shell('pantalla',bm,ns,xc-d.axis)
                else:
                    # Espesor y offset por esquina; el trasdós queda en x=back.
                    espesores = (b0,b0,b1,b1)
                    offsets = tuple(d.back-d.axis-b/2 for b in espesores)
                    if min(espesores) <= 2*(d.cover['pantalla']+d.bar):
                        raise ValueError('No caben las capas de refuerzo de pantalla')
                    a = self.shell('pantalla',bm,ns)
                    self.add('AREA OVERWRITES - THICKNESS',Area=a,ThickOver='Object',
                             **{f'Thick{i}':b for i,b in enumerate(espesores,1)})
                    self.add('AREA OVERWRITES - JOINT OFFSETS',Area=a,OffsetOver='Object',
                             **{f'Offset{i}':o for i,o in enumerate(offsets,1)})
                self.presion(a,ns,'Pact','Top',[suelo(z) for x,y,z in coords])
                self.uniforme(a,'Qact','X',-d.ka*d.q)
                for pat,cara,nivel in [('AguaR','Top',d.Hwr),('AguaF','Bottom',d.Hwf)]:
                    self.presion(a,ns,pat,cara,[agua(nivel,z) for x,y,z in coords])
                for n,coef in zip(ns,(2*b0+b1,2*b0+b1,b0+2*b1,b0+2*b1)):
                    self.fuerza(n,'Iprop',-d.conc*dy*(hi-lo)*coef/12)
            if d.dk:
                zk = niveles([-d.dk,0])
                for lo,hi in zip(zk,zk[1:]):
                    ns = [self.nudo(d.key,y,z) for y,z in [(y0,lo),(y1,lo),(y1,hi),(y0,hi)]]
                    a = self.shell('dentellón',d.bk,ns)
                    self.resorte(a,d.kk,'X')
                    self.uniforme(a,'Iprop','X',-d.conc*d.bk)
            # Presiones sobre los cantos de zapata. Resultante y par exactos en z=0.
            for pat,x,funcion in [('Pact',d.B,lambda z:-suelo(z)),('Qact',d.B,lambda z:-d.ka*d.q),
                                  ('AguaR',d.B,lambda z:-agua(d.Hwr,z)),('AguaF',0,lambda z:agua(d.Hwf,z))]:
                f = integral(0,d.t,funcion,[d.Hwf,d.Hwr])*dy/2
                m = integral(0,d.t,lambda z:z*funcion(z),[d.Hwf,d.Hwr])*dy/2
                for y in (y0,y1):
                    self.fuerza(self.nudo(x,y,0),pat,f,m)
            # Incremento M-O definido por PE y zE; se reparte sobre el ancho.
            cota = d.zE if d.t < d.zE < d.H else min(max(d.zE,d.t),d.H)
            for y in (y0,y1):
                f = -d.pe*dy/2
                self.fuerza(self.nudo(d.axis,y,cota),'PE',f,f*(d.zE-cota))
        for (n,p),valor in self.patrones.items():
            self.add('JOINT PATTERN ASSIGNMENTS',Joint=n,Pattern=p,Value=valor)
        for p in sorted({p for n,p in self.patrones}):
            self.add('JOINT PATTERN DEFINITIONS',Pattern=p)
        for (n,p),(f,m) in self.fuerzas.items():
            if f or m:
                self.add('JOINT LOADS - FORCE',Joint=n,LoadPat=p,CoordSys='GLOBAL',F1=f,F2=0,F3=0,M1=0,M2=m,M3=0)
        self.monitor = self.nudo(d.axis,min(ys,key=lambda y:abs(y-d.bw/2)),0)
        self.add('JOINT RESTRAINT ASSIGNMENTS',Joint=self.monitor,U1='No',U2='Yes',U3='No',R1='No',R2='No',R3='No')

    def casos(self):
        d = self.d
        gravedad = dict(Pprop=1,Pact=1,AguaR=1,AguaF=1,Relleno=1,Subpresion=1)
        ult = dict.fromkeys([*gravedad,'SCarga','Qact'],1.7)
        ult['Pprop'] = 1.4
        casos = {'E060': ult}
        for i,nombre in enumerate(('EST_0','Servicio','SIS_0','SIS_Q')):
            casos[nombre] = dict(gravedad,SCarga=d.vq[i],Qact=d.hq[i],PE=int(d.kh[i]!=0),
                                 Iprop=d.kh[i],Irell=d.kh[i],Itraf=d.kh[i]*d.vq[i])
        patrones = sorted(set().union(*casos.values()))
        for p in patrones:
            self.add('LOAD PATTERN DEFINITIONS',LoadPat=p,DesignType='Dead' if p=='Pprop' else 'Other',
                     SelfWtMult=int(p=='Pprop'))
            fila = next(f.copy() for f in self.base['LOAD CASE DEFINITIONS'] if f['Case']=='Pact')
            fila.pop('GUID',None)
            fila.update(Case=p, DesignType='Dead' if p=='Pprop' else 'Other')
            self.add('LOAD CASE DEFINITIONS',**fila)
            self.add('CASE - STATIC 1 - LOAD ASSIGNMENTS',Case=p,LoadType='Load pattern',LoadName=p,LoadSF=1)
        for nombre,factores in casos.items():
            for tabla in ['LOAD CASE DEFINITIONS','CASE - STATIC 2 - NONLINEAR LOAD APPLICATION',
                          'CASE - STATIC 4 - NONLINEAR PARAMETERS']:
                fila = next(f.copy() for f in self.base[tabla] if f['Case']=='E060')
                fila.pop('GUID',None)
                if 'MonitorJt' in fila:
                    fila['MonitorJt'] = self.monitor
                fila['Case'] = nombre
                self.add(tabla,**fila)
            for p,sf in factores.items():
                if sf:
                    self.add('CASE - STATIC 1 - LOAD ASSIGNMENTS',Case=nombre,LoadType='Load pattern',LoadName=p,LoadSF=sf)
        self.add('COMBINATION DEFINITIONS',ComboName='DIS_E060',ComboType='Linear Add',AutoDesign='No',
                 CaseName='E060',ScaleFactor=1)
        self.add('AREA DESIGN REQUESTS',Request='ACERO',Group='All',LoadCombo='DIS_E060')
