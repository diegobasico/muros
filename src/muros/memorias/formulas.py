"""Síntesis simbólica de las hipótesis de cálculo; sin datos numéricos de diseño."""
from typing import TypedDict


class GrupoFormula(TypedDict):
    titulo: str
    descripcion: str
    formulas: list[str]


GRUPOS: tuple[GrupoFormula, ...] = (
    {
        "titulo": "Empujes de tierras y sobrecarga",
        "descripcion": "Se emplearon los coeficientes de Rankine, sin términos cohesivos en los diagramas. La sobrecarga de tránsito se expresó como altura equivalente de relleno. Se integraron las presiones y sus momentos respecto de la base.",
        "formulas": [
            r"K_a=\tan^2\!\left(45^\circ-\frac{\varphi'_r}{2}\right),\qquad K_p=\tan^2\!\left(45^\circ+\frac{\varphi_f}{2}\right)",
            r"\sigma'_v(z)=\int_z^H\gamma'_r(\zeta)\,\mathrm d\zeta,\qquad q=\gamma_r h_{eq}",
            r"p_s=K_a\sigma'_v,\qquad p_q=K_a q",
            r"P=\int p(z)\,\mathrm dz,\qquad M=\int z\,p(z)\,\mathrm dz",
        ],
    },
    {
        "titulo": "Acciones hidráulicas",
        "descripcion": "Se consideraron los niveles de agua en el trasdós y frente al muro. La subpresión se representó mediante una distribución lineal entre los extremos de la base.",
        "formulas": [
            r"p_w(z)=\gamma_w\max(H_w-z,0)",
            r"u(x)=u_0+(u_B-u_0)\frac{x}{B},\qquad U=\int_0^B u(x)\,\mathrm dx",
        ],
    },
    {
        "titulo": "Acción sísmica pseudoestática",
        "descripcion": "Se aplicó el método pseudoestático de Mononobe–Okabe para el incremento de empuje activo, considerando la corrección del ángulo de inercia por agua y las fuerzas de inercia horizontales.",
        "formulas": [
            r"A_s=F_{\mathrm{PGA}}\,\mathrm{PGA},\qquad \theta_E=\arctan\!\left(k_{hE}\frac{A_{\mathrm{suelo}}+P_{wr}}{A_{\mathrm{suelo}}}\right)",
            r"A_{\mathrm{suelo}}=\int_0^H\sigma'_v(z)\,\mathrm dz,\qquad \Delta P_E=(K_{AE}-K_a)A_{\mathrm{suelo}}",
            r"I_h=k_h\sum W_i",
        ],
    },
    {
        "titulo": "Estabilidad externa",
        "descripcion": "Se consideraron pesos, sobrecargas y brazos de momento. Se verificó el deslizamiento mediante fricción basal y resistencia pasiva movilizada, y el volteo respecto de la puntera.",
        "formulas": [
            r"\mu=\tan\delta_b,\qquad N=\sum W_i-U",
            r"FS_{\mathrm{des}}=\frac{\mu N+\eta P_p+P_{wf}}{P_s+h_qP_q+P_{wr}+\Delta P_E+I_h}",
            r"FS_{\mathrm{vol}}=\frac{\sum M_{\mathrm{est}}}{\sum M_{\mathrm{des}}}",
        ],
    },
    {
        "titulo": "Contacto y capacidad portante",
        "descripcion": "Se determinó la posición de la resultante vertical y su excentricidad. Se adoptó una distribución lineal para contacto completo y triangular para contacto parcial, sin tracción en la fundación. La presión máxima se contrastó con la presión admisible.",
        "formulas": [
            r"x_R=\frac{\sum M_{\mathrm{est}}-\sum M_{\mathrm{des}}}{N},\qquad e=\frac B2-x_R",
            r"q_{\max}=\begin{cases}\dfrac NB\left(1+\dfrac{6|e|}{B}\right),&|e|\le B/6\\[5pt]\dfrac{2N}{3\min(x_R,B-x_R)},&|e|>B/6\end{cases}",
            r"q_{\max}\le q_{\mathrm{adm}}",
        ],
    },
    {
        "titulo": "Asentamientos y módulos de balasto",
        "descripcion": "Se estimó el asentamiento inmediato mediante una solución elástica con presión equivalente y factor de influencia geométrica. Los módulos de reacción de la fundación se determinaron a partir de la rigidez del terreno y las dimensiones de la cimentación.",
        "formulas": [
            r"B_{\mathrm{ef}}=B-2|e|,\qquad q_{\mathrm{eq}}=\begin{cases}N/B,&|e|\le B/6\\N/B_{\mathrm{ef}},&|e|>B/6\end{cases}",
            r"s=\frac{q_{\mathrm{eq}}B(1-\nu^2)}{E_s}I_f,\qquad G=\frac{E_s}{2(1+\nu)}",
            r"s\le s_{\mathrm{adm}}",
        ],
    },
    {
        "titulo": "Resistencia por cortante",
        "descripcion": "Se compararon las demandas mayoradas de cortante con la resistencia de diseño del concreto, en función del ancho de paño y peralte efectivo.",
        "formulas": [
            r"V_r=\phi V_c",
            r"D/C=\frac{V_u}{V_r}\le 1",
        ],
    },
)

DENTELLON: GrupoFormula = {
    "titulo": "Resistencia pasiva y dentellón",
    "descripcion": "Se integró la presión pasiva frente a la zapata y el dentellón. Se incluyó el espesor de la zapata en el empuje sobre el dentellón y el factor de movilización en cada combinación.",
    "formulas": [
        r"P_{pf}=\int_0^t K_p\gamma'_f(t-z)\,\mathrm dz",
        r"P_{pk}=\int_0^{d_k} K_p\gamma'_f(t+y)\,\mathrm dy,\qquad P_p=P_{pf}+P_{pk}",
    ],
}


def formulaciones(dentellon: bool) -> list[GrupoFormula]:
    grupos = [GrupoFormula(titulo=g['titulo'], descripcion=g['descripcion'], formulas=g['formulas'].copy()) for g in GRUPOS]
    if dentellon:
        grupos.insert(2, DENTELLON)
    else:
        grupos.insert(2, {"titulo": "Resistencia pasiva", "descripcion": "Se consideró la presión pasiva frente a la zapata, afectada por el factor de movilización de cada combinación.", "formulas": [DENTELLON['formulas'][0], r"P_p=P_{pf}"]})
    return grupos
