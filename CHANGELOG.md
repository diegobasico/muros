# Cambios

## 1.1.2

- Cotas nativas AutoCAD en `COTAS_ASSEMBLY`, estilo `MUROS_ASSEMBLY`, 0.10 m de texto, metros con dos decimales. Se leen vértices generados y se comprueba `Measurement` contra el manifiesto; no se sobrescriben los valores.
- Distribución dinámica considerando cotas y etiquetas; se omiten cotas de dentellón y profundidad máxima duplicada cuando no hay dentellón.
- Copia de trabajo aislada en el directorio temporal del sistema; solo `assemblies.dwg` en la carpeta de resultados. Si sigue abierta, la copia temporal se conserva hasta que el usuario cierre el dibujo y pueda eliminarla.
- Manifiesto esquema 3 y registro de medidas nativas. No se modifica el maestro ni la geometría estructural.

## 1.1.1

- Objetivo .NET 10 por defecto (Civil 3D 2026.2.2 / AutoCAD 2026.1.2); `--framework net8.0-windows` para instalaciones anteriores.
- Localización de AecBaseMgd.dll en ACA, raíz o C3D, con búsqueda adicional y opción `--aec-base`.
- Mostrar errores del compilador y conservar build.log completo.
- Sin cambios a geometría, plantilla ni código C# de generación. Compilación y ejecución nativa pendientes de validación en Windows.

## 1.1.0

- Nuevo comando `uv run civil3d`, CSV de optimización como fuente y DWG maestro versionado.
- Geometría y cuadrícula dinámicas, etiquetas MTEXT y tratamiento de dentellones opcionales.
- Complemento .NET y validaciones de plantilla, geometría y conexiones.
- Pruebas unitarias y exclusiones de artefactos de compilación y archivos temporales CAD.
- Sin cambios al optimizador, Mathcad, SAP2000 o Revit.

## 1.0.0

- Versión base recibida del proyecto.
