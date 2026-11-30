import csv
from pathlib import Path

from . import optimizer, mathcad

# ============================================================
# MUROS A OPTIMIZAR
# ============================================================

muros = [
    dict(nombre="M01", Hp=2.20, phi=32.00, qadm=1.70, Es=192),
    dict(nombre="M02", Hp=2.15, phi=32.60, qadm=1.90, Es=206),
    dict(nombre="M03", Hp=2.30, phi=30.60, qadm=1.20, Es=180),
    dict(nombre="M04-A", Hp=3.25, phi=32.90, qadm=2.00, Es=213),
    dict(nombre="M04-B", Hp=3.85, phi=36.90, qadm=3.50, Es=340),
    dict(nombre="M05-A", Hp=4.50, phi=40.30, qadm=4.80, Es=420),
    dict(nombre="M05-B", Hp=3.95, phi=38.50, qadm=4.10, Es=376),
    dict(nombre="M06", Hp=2.10, phi=35.10, qadm=2.80, Es=263),
    dict(nombre="M07", Hp=2.15, phi=35.90, qadm=3.10, Es=315),
]


# ============================================================
# BATCH OPTIMIZATION
# ============================================================


def main():
    resultados = []

    for muro in muros:
        mejor = optimizer.main(
            nombre=str(muro["nombre"]),
            altura=float(muro["Hp"]),
            friccion=float(muro["phi"]),
            capacidad=float(muro["qadm"]),
            modulo=int(muro["Es"]),
        )

        mathcad.generar(muro, mejor)

        resultados.append(
            {
                "Muro": muro["nombre"],
                "Hp": muro["Hp"],
                **(mejor if mejor is not None else {}),
            }
        )

    # Columnas del resumen

    cols = [
        "Muro",
        "Hp",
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

    # Mostrar tabla resumen
    print(f"\n{'=' * 60}")
    print("RESUMEN DE SECCIONES ÓPTIMAS")
    print(f"{'=' * 60}\n")

    print(" ".join(f"{c:>9}" for c in cols))

    for d in resultados:
        print(
            " ".join(
                f"{d[c]:9.3f}" if c in d and c != "Muro" else f"{d.get(c, '-'):>9}"
                for c in cols
            )
        )

    # Exportar resumen a CSV
    ruta = Path(__file__).resolve().parents[2] / "output" / "optimizer" / "resumen_DE.csv"

    ruta.parent.mkdir(parents=True, exist_ok=True)

    with ruta.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=cols,
            delimiter=";",
            extrasaction="ignore",
        )

        writer.writeheader()

        for d in resultados:
            writer.writerow(d)

    print(f"\nResumen exportado: {ruta}")


def cli():
    main()
