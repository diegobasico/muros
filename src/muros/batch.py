import csv
from pathlib import Path

from . import optimizer, mathcad

# ============================================================
# MUROS A OPTIMIZAR
# ============================================================

from .parametros import cargar, muros


# ============================================================
# BATCH OPTIMIZATION
# ============================================================


def main():
    resultados = []

    config = cargar()
    for muro in muros(config):
        mejor = optimizer.main(nombre=muro["nombre"], config=config)
        mathcad.generar(muro, mejor, config=config)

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
