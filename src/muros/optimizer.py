import random
import csv
from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy.optimize import differential_evolution, NonlinearConstraint


# ============================================================
# DATOS DE ENTRADA
# ============================================================

from .parametros import cargar


def configurar(nombre_muro=None, *, config=None, particular=None):
    """Configura el motor sin ejecutar Differential Evolution."""
    global n_busquedas, n_resultados, precio_concreto, precio_mov_tierras
    global limites, pantalla_rectangular, bf2_fijo, ratio_bf1, dk_min, paso
    global Hp, bw, phi, qadm, Es, phi_rell, gamma_rell, gamma_sat, gamma_w, gamma_c
    global hwr, hwf, dtraf, nu, sadm, fc, rec, barra, phi_cortante
    global PGA, FPGA, khE, etaS, etaE, vq, hq, kh, eta, fsd_min, fsv_min
    c = cargar() if config is None else config
    g, o = c["generales"], c["optimizacion"]
    m = particular if particular is not None else c["muros"][nombre_muro or o["muro_individual"]]
    n_busquedas = random.sample(range(1,101), o["numero_busquedas"])
    n_resultados = o["numero_resultados"]
    precio_concreto = o["precio_concreto"]
    precio_mov_tierras = o["precio_mov_tierras"] * o["factor_mov_tierras"]
    limites = {k:tuple(o["limites"][k]) for k in ("bp","bh","bf1","t","dk","bk")}
    pantalla_rectangular, bf2_fijo, ratio_bf1, dk_min, paso = (o[k] for k in ("pantalla_rectangular","bf2_fijo","ratio_bf1","dk_min","paso"))
    Hp, phi, qadm, Es = m["Hp"], m["phi"], m["qadm"]*98.0665, m["Es"]*98.0665
    bw, hwr, hwf, dtraf = (g[k] for k in ("bw_m","hwr_m","hwf_m","dtraf_m"))
    phi_rell = g["phi_rell_deg"]
    gamma_rell, gamma_sat, gamma_w, gamma_c = (g[k] for k in ("gamma_rell_kn_m3","gamma_sat_kn_m3","gamma_w_kn_m3","gamma_c_kn_m3"))
    nu, sadm = g["nu"], g["sadm_cm"]/100
    fc, rec, barra, phi_cortante = g["fc_kgf_cm2"]*98.0665, g["recubrimiento_cm"]/100, g["barra_mm"]/1000, g["phi_cortante"]
    PGA, FPGA = g["PGA"], g["FPGA"]
    khE = g["factor_kh"] * PGA * FPGA
    etaS, etaE = g["etaS"], g["etaE"]
    vq, hq = np.array(g["vq"]), np.array(g["hq"])
    kh, eta = np.array([0,0,khE,khE]), np.array([etaS,etaS,etaE,etaE])
    fsd_min = np.array([g["FSdS"]]*2+[g["FSdE"]]*2)
    fsv_min = np.array([g["FSvS"]]*2+[g["FSvE"]]*2)


configurar()


# ============================================================
# MOTOR DE CÁLCULO
# ============================================================


def evaluar(bp, bh, bf1, t, dk, bk, *, bf2_adoptado=None):

    # --------------------------------------------------------
    # 01-03. Dimensiones, materiales y empujes
    # --------------------------------------------------------

    # Relaciones explícitas de Mathcad

    bf2 = (bf1 if pantalla_rectangular else bf2_fijo) if bf2_adoptado is None else bf2_adoptado

    B = bp + bf1 + bh
    H = Hp + t

    Hwr = 0.0 if hwr <= 0 else hwr + t
    Hwf = 0.0 if hwf <= 0 else hwf + t

    # Se conserva gamma_sat sin agua,
    # tal como está en esta versión de Mathcad.
    gf = gamma_sat if hwf <= 0 else gamma_sat - gamma_w

    mu = np.tan(np.deg2rad(2 * phi / 3))

    a = np.deg2rad(phi_rell)

    Ka = np.tan(np.pi / 4 - a / 2) ** 2

    Kp = np.tan(np.pi / 4 + np.deg2rad(phi) / 2) ** 2

    # Sobrecarga vehicular
    h0 = 1.5 - 0.30 * (H - 1.5) if H <= 3 else max(0.6, 1.05 - 0.15 * (H - 3))

    q = gamma_rell * (h0 if dtraf < 0.30 else 0.60)

    # Integrales exactas de las funciones
    # lineales por tramos de Mathcad

    r = np.clip(Hwr, 0, H)

    dg = gamma_sat - gamma_w - gamma_rell

    def int_sigma(z):
        return gamma_rell * (H - z) ** 2 / 2 + dg * max(r - z, 0) ** 2 / 2

    Asuelo = int_sigma(0)

    Ps = Ka * Asuelo

    Ms = Ka * (gamma_rell * H**3 + dg * r**3) / 6

    Pq = Ka * q * H

    Mq = Ka * q * H**2 / 2

    # Empujes hidrostáticos

    def agua_integral(h, z=0):
        return gamma_w * (max(h - z, 0) ** 2 - max(h - H, 0) ** 2) / 2

    def agua_momento(h):
        l = min(max(h, 0), H)
        return gamma_w * (h * l * l / 2 - l**3 / 3)

    Pwr = agua_integral(Hwr)
    Pwf = agua_integral(Hwf)

    Mwr = agua_momento(Hwr)
    Mwf = agua_momento(Hwf)

    u0 = gamma_w * Hwf
    uB = gamma_w * Hwr

    U = B * (u0 + uB) / 2
    MU = B**2 * (u0 + 2 * uB) / 6

    # --------------------------------------------------------
    # 04. Pesos y centroides
    # --------------------------------------------------------

    # Zapata
    Wb = gamma_c * B * t
    xb = B / 2
    zb = t / 2

    # Pantalla trapezoidal
    Wf = gamma_c * Hp * (bf1 + bf2) / 2

    xf = bp + bf1 - (bf1**2 + bf1 * bf2 + bf2**2) / (3 * (bf1 + bf2))

    zf = t + Hp * (bf1 + 2 * bf2) / (3 * (bf1 + bf2))

    # Dentellón
    Wk = gamma_c * dk * bk
    xk = bp + bf1 - bk / 2
    zk = -dk / 2

    # Relleno
    l = max(0, min(Hwr, H) - t)

    ir = gamma_rell * Hp + (gamma_sat - gamma_rell) * l

    jr = (
        gamma_rell * (H**2 - t**2) / 2
        + (gamma_sat - gamma_rell) * ((t + l) ** 2 - t**2) / 2
    )

    Wr = bh * ir
    xr = bp + bf1 + bh / 2
    zr = jr / ir

    # Sobrecarga vertical
    Wq = q * bh
    xq = xr
    zq = H

    # Resultantes
    V0 = Wb + Wf + Wr + Wk

    Mwq = Wq * xq

    MV0 = Wb * xb + Wf * xf + Wr * xr + Wk * xk

    # --------------------------------------------------------
    # 05. Resistencia pasiva
    # --------------------------------------------------------

    Ppf = Kp * gf * t**2 / 2

    Ppk = Kp * gf * (t * dk + dk**2 / 2)

    Mpf = Kp * gf * t**3 / 6

    Mpk = Kp * gf * (t * dk**2 / 2 + dk**3 / 3)

    # --------------------------------------------------------
    # 06. Mononobe-Okabe
    # --------------------------------------------------------

    theta = np.arctan(khE * (Asuelo + Pwr) / Asuelo)

    KAE = np.cos(a - theta) ** 2 / (
        np.cos(theta) ** 2
        * (1 + np.sqrt(np.sin(a) * np.sin(a - theta) / np.cos(theta))) ** 2
    )

    PE = np.where(kh == 0, 0.0, (KAE - Ka) * Asuelo)

    # --------------------------------------------------------
    # 07-08. Casos de análisis y resultantes
    # --------------------------------------------------------

    N = V0 + vq * Wq - U

    Ih = kh * (V0 + vq * Wq)

    MI = kh * (Wb * zb + Wf * zf + Wk * zk + Wr * zr + vq * Wq * zq)

    Mest = MV0 + vq * Mwq + Mwf + eta * Mpf

    Mdes = MU + Ms + hq * Mq + Mwr + 0.60 * H * PE + MI + eta * Mpk

    # --------------------------------------------------------
    # 09. Estabilidad externa
    # --------------------------------------------------------

    fsd = (mu * N + eta * (Ppf + Ppk) + Pwf) / (Ps + hq * Pq + Pwr + PE + Ih)

    fsv = Mest / Mdes

    xR = (Mest - Mdes) / N

    e = B / 2 - xR

    Bef = B - 2 * np.abs(e)

    # --------------------------------------------------------
    # 10. Capacidad portante
    # --------------------------------------------------------

    with np.errstate(divide="ignore", invalid="ignore"):
        qmax = np.where(
            abs(e) <= B / 6,
            N / B * (1 + 6 * abs(e) / B),
            2 * N / (3 * np.minimum(xR, B - xR)),
        )

        qeq = np.where(abs(e) <= B / 6, N / B, N / Bef)

    dcport = qmax / qadm

    # --------------------------------------------------------
    # 11. Asentamientos
    # --------------------------------------------------------

    m = bw / B

    If = (
        0.85
        * 2
        / np.pi
        * (m * np.log((1 + np.sqrt(m * m + 1)) / m) + np.log(m + np.sqrt(m * m + 1)))
    )

    dcasent = qeq * B * (1 - nu**2) / Es * If / sadm

    # --------------------------------------------------------
    # 13. Resistencia por cortante
    # --------------------------------------------------------

    dp = bf1 - rec - (barra + 0.01) / 2

    dt = t - rec - (barra + 0.01) / 2

    dd = bk - rec - (barra + 0.01) / 2 if dk > 0 else 0.0

    coef = phi_cortante * 0.17 * np.sqrt(fc / 1000) * 1000 * bw

    # Cortante de pantalla
    Vu_p = 1.7 * bw * (Ka * int_sigma(t) + Ka * q * Hp + agua_integral(Hwr, t))

    # Resultantes últimas
    NU = 1.4 * (Wb + Wf + Wk) + 1.7 * (Wr + Wq - U)

    MUlt = 1.4 * (Wb * xb + Wf * xf + Wk * xk) + 1.7 * (
        Wr * xr + Mwq - Ms - Mq - Mwr - MU
    )

    eU = B / 2 - MUlt / NU

    # Cortante del talón
    xh = bp + bf1 + dt

    def pU(x):
        return (
            NU / B * (1 + 6 * eU / B * (1 - 2 * x / B))
            + 1.7 * (u0 + (uB - u0) * x / B)
            - 1.4 * gamma_c * t
            - 1.7 * (Wr / bh + q)
        )

    Vu_t = bw * abs((B - xh) * (pU(xh) + pU(B)) / 2)

    # Cortante del dentellón
    Vu_d = 1.7 * Ppk * bw

    # Relaciones demanda/capacidad
    dc_cort = np.array(
        [
            Vu_p / (coef * dp),
            Vu_t / (coef * dt),
            Vu_d / (coef * dd) if dk > 0 else 0.0,
        ]
    )

    dc_eU = 6 * abs(eU) / B

    # --------------------------------------------------------
    # Función objetivo: costo parcial estimado por metro lineal
    # --------------------------------------------------------

    # Volumen real de concreto
    volumen = B * t + Hp * (bf1 + bf2) / 2 + bk * dk

    # Función objetivo interna
    costo_objetivo = precio_concreto * volumen + precio_mov_tierras * bh * H

    # --------------------------------------------------------
    # Restricciones de optimización
    # --------------------------------------------------------

    # Todas las restricciones deben ser >= 0.
    #
    # Checkcontacto de esta hoja:
    # desigualdad estricta |e| < B/6.
    #
    # DCeU se limita a 1 para aplicar la
    # distribución lineal de presiones.
    #
    # Los últimos términos evitan evaluar
    # geometrías o estados indefinidos.

    margenes = np.r_[
        fsd / fsd_min - 1,
        fsv / fsv_min - 1,
        1 - dcport,
        1 - dcasent,
        1 - 6 * abs(e) / B - 1e-10,
        1 - dc_cort,
        1 - dc_eU,
        N / max(V0, 1),
        NU / max(V0, 1),
        dp,
        dt,
        dd,
        B - xh,
        bp + bf1 - bk + 1e-9 if dk > 0 else 0,
        dk - dk_min if dk > 0 else 0.0,
    ]

    # --------------------------------------------------------
    # Resultados
    # --------------------------------------------------------

    datos = dict(
        bp=bp,
        bh=bh,
        bf1=bf1,
        bf2=bf2,
        t=t,
        bk=bk,
        dk=dk,
        B=B,
        volumen=volumen,
        objetivo=costo_objetivo,
        DC_pantalla=dc_cort[0], DC_talon=dc_cort[1], DC_dentellon=dc_cort[2],
    )

    datos.update(
        FSds1=fsd[0],
        FSds2=fsd[1],
        FSde1=fsd[2],
        FSde2=fsd[3],
        FSvs1=fsv[0],
        FSvs2=fsv[1],
        FSve1=fsv[2],
        FSve2=fsv[3],
    )

    return datos, margenes


# ============================================================
# DIFFERENTIAL EVOLUTION
# ============================================================


def main(nombre=None, *, config=None):
    c = cargar() if config is None else config
    nombre = nombre or c["optimizacion"]["muro_individual"]
    configurar(nombre, config=c)

    # Límite de la base del muro
    limites_muro = limites.copy()

    limites_muro["bf1"] = (
        max(limites["bf1"][0], ratio_bf1 * Hp, bf2_fijo),
        limites["bf1"][1],
    )

    # Espesor mínimo de zapata en función de Hp
    t_abs = limites["t"][0]

    limites_muro["t"] = (
        max(t_abs, t_abs / 2 + Hp / 18),
        limites["t"][1],
    )

    print(f"\n{'=' * 60}")
    print(f"OPTIMIZANDO {nombre}")
    print(f"{'=' * 60}\n")

    # Cuadrícula de dimensiones discretas.
    # bf2 es una dimensión fija.
    #
    if paso <= 0:
        raise ValueError("El paso debe ser positivo.")

    bounds = [
        (
            int(np.ceil(lo / paso - 1e-9)),
            int(np.floor(hi / paso + 1e-9)),
        )
        for lo, hi in limites_muro.values()
    ]

    for variable, (lo, hi) in zip(limites_muro, bounds):
        minimo = 0 if variable in ("bp", "dk") else 1

        if lo > hi or lo < minimo:
            raise ValueError(
                f"Límites inválidos para {variable}: {limites_muro[variable]}"
            )

    punto_medio = {
        variable: ((lo + hi) // 2) * paso
        for variable, (lo, hi) in zip(limites_muro, bounds)
    }

    _, mr = evaluar(**punto_medio)

    factibles = {}

    @lru_cache(maxsize=20000)
    def calcular(n):
        try:
            d, g = evaluar(**dict(zip(limites_muro, np.array(n) * paso)))

            if not np.all(np.isfinite(g)):
                return d["objetivo"], np.full(mr.size, -1e10)

            if np.all(g >= 0):
                factibles[n] = d

            return d["objetivo"], g

        except (ValueError, ZeroDivisionError, FloatingPointError):
            return 1e10, np.full(mr.size, -1e10)

    def key(n):
        n = np.rint(n).astype(int)

        idx_dk = list(limites_muro).index("dk")
        idx_bk = list(limites_muro).index("bk")

        if n[idx_dk] == 0:
            n[idx_bk] = 0

        return tuple(n)

    def objetivo(n):
        return calcular(key(n))[0]

    def restricciones(n):
        return calcular(key(n))[1]

    # Se conservan todos los candidatos factibles

    for semilla in n_busquedas:
        sol = differential_evolution(
            objetivo,
            bounds,
            init="latinhypercube",
            constraints=NonlinearConstraint(restricciones, 0, np.inf),
            integrality=np.ones(len(bounds), dtype=bool),
            rng=np.random.default_rng(semilla),
            popsize=20,
            maxiter=300,
            tol=1e-7,
            polish=False,
        )

        print(f"DE {semilla}: {sol.message}")

    # --------------------------------------------------------
    # Exportar resultados
    # --------------------------------------------------------

    filas = sorted(
        factibles.values(),
        key=lambda d: (d["objetivo"], d["volumen"]),
    )

    if not filas:
        print("No se encontró ninguna sección factible.")
        return None

    ruta = Path(__file__).resolve().parents[2] / "output" / "optimizer" / f"{nombre}_DE.csv"

    ruta.parent.mkdir(parents=True, exist_ok=True)

    # Columnas de interés
    cols = [
        "bp",
        "bh",
        "bf1",
        "bf2",
        "t",
        "bk",
        "dk",
        "B",
        "volumen",
        "FSds1",
        "FSds2",
        "FSde1",
        "FSde2",
        "FSvs1",
        "FSvs2",
        "FSve1",
        "FSve2",
    ]

    with ruta.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["ID", *cols],
            delimiter=";",
        )

        w.writeheader()

        for i, d in enumerate(filas, 1):
            w.writerow(
                {
                    "ID": i,
                    **{c: round(float(d[c]), 8) for c in cols},
                }
            )

    # Mostrar resultados en terminal
    print(" ".join(f"{c:>9}" for c in cols))

    for d in filas[:n_resultados]:
        print(" ".join(f"{d[c]:9.3f}" for c in cols))

    print(f"{len(filas)} alternativas factibles: {ruta}")

    return {c: filas[0][c] for c in cols}


def cli():
    main()
