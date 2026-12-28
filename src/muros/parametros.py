"""Carga estricta de las entradas maestras de diseño, en unidades del TOML."""
from pathlib import Path
from tomllib import load
from math import isfinite
import re

ARCHIVO = Path(__file__).resolve().parents[2] / "config" / "parametros.toml"
GEOMETRIA = ("bp", "bh", "bf1", "bf2", "t", "bk", "dk")
# Clave TOML: (región, identificador Mathcad, unidad literal)
GENERALES = {
    "bw_m": (11,"bw","m"), "hwr_m": (10,"hwr","m"), "hwf_m": (12,"hwf","m"),
    "dtraf_m": (56,"dtraf","m"), "phi_rell_deg": (25,"ϕ'rell","deg"),
    "gamma_rell_kn_m3": (20,"γrell","(kN/m^3)"), "gamma_sat_kn_m3": (23,"γsat","(kN/m^3)"),
    "gamma_w_kn_m3": (26,"γw","(kN/m^3)"), "gamma_c_kn_m3": (31,"γc","(kN/m^3)"),
    "c_kgf_cm2": (22,"c","(kgf/cm^2)"), "c_rell_kgf_cm2": (28,"c'rell","(kgf/cm^2)"),
    "nu": (37,"ν",""), "sadm_cm": (34,"sadm","cm"), "fc_kgf_cm2": (32,"f'c","(kgf/cm^2)"),
    "fy_kgf_cm2": (35,"f'y","(kgf/cm^2)"), "recubrimiento_cm": (24,"recubrimiento","cm"),
    "barra_mm": (27,"ϕbarra","mm"), "phi_cortante": (21,"ϕcortante",""),
    "PGA": (42,"PGA",""), "FPGA": (44,"FPGA",""), "kvE": (49,"kvE",""),
    "etaS": (51,"ηS",""), "etaE": (53,"ηE",""), "FSdS": (211,"FSdS",""),
    "FSvS": (212,"FSvS",""), "FSdE": (213,"FSdE",""), "FSvE": (214,"FSvE",""),
}
PARTICULARES = {"Hp": (2,"Hp","m"), "phi": (19,"ϕ","deg"), "qadm": (38,"qadm","(kgf/cm^2)"), "Es": (40,"Es","(kgf/cm^2)")}
DIMENSIONES = {k:(r,k,"m") for k,r in zip(GEOMETRIA,(3,5,7,9,4,6,8))}

def numero(x, clave):
    if isinstance(x, bool) or not isinstance(x,(float,int)) or not isfinite(x):
        raise ValueError(f"Parámetro numérico inválido: {clave}")
    return float(x)

def cargar(ruta=None):
    with Path(ruta or ARCHIVO).open("rb") as f:
        c = load(f)
    g, o, muros = (c[k] for k in ("generales","optimizacion","muros"))
    if set(g) != set(GENERALES) | {"factor_kh","vq","hq"}:
        raise ValueError("Claves de [generales] incompletas o desconocidas.")
    for k in (*GENERALES,"factor_kh"):
        numero(g[k], k)
    for k in ("bw_m","gamma_rell_kn_m3","gamma_sat_kn_m3","gamma_w_kn_m3","gamma_c_kn_m3","sadm_cm","fc_kgf_cm2","fy_kgf_cm2","barra_mm","FPGA","PGA","factor_kh","FSdS","FSvS","FSdE","FSvE"):
        if g[k] <= 0: raise ValueError(f"{k} debe ser positivo.")
    if not 0 <= g["nu"] < 0.5 or not 0 < g["phi_rell_deg"] < 90 or not 0 < g["phi_cortante"] <= 1:
        raise ValueError("Parámetros de material fuera de dominio.")
    if any(g[k] != 0 for k in ("c_kgf_cm2","c_rell_kgf_cm2","kvE")):
        raise ValueError("La metodología actual solo admite cohesiones y kvE nulos.")
    if any(g[k] < 0 for k in ("hwr_m","hwf_m","dtraf_m","recubrimiento_cm")) or any(not 0 <= g[k] <= 1 for k in ("etaS","etaE")):
        raise ValueError("Alturas, recubrimiento o movilización pasiva fuera de dominio.")
    for k in ("vq","hq"):
        if len(g[k]) != 4 or any(numero(x,k)<0 for x in g[k]): raise ValueError(f"{k}: se requieren cuatro factores no negativos.")
    if not muros or o["muro_individual"] not in muros: raise ValueError("Definir muros y muro_individual válido.")
    for n,m in muros.items():
        if not re.fullmatch(r"M\d+(?:-[A-Z]+)?",n) or set(m) != set(PARTICULARES): raise ValueError(f"Entradas inválidas: {n}")
        for k in PARTICULARES:
            if numero(m[k],f"{n}.{k}") <= 0: raise ValueError(f"{n}.{k} debe ser positivo.")
        if m["phi"] >= 90: raise ValueError(f"{n}.phi fuera de dominio.")
    return c

def muros(c=None):
    return [dict(nombre=n,**m) for n,m in (c if c is not None else cargar())["muros"].items()]
