# Cambios

## 1.5.1

- Centralizar entradas generales y particulares, combinaciones, criterios y controles de optimización en `config/parametros.toml`. Adoptar 210 kgf/cm² del maestro recibido. Regenerar hojas Mathcad conservando dimensiones adoptadas sin reoptimizar; validar FS y relaciones D/C de cortante con Python en la geometría actual antes de sustituir hojas. No comparar con resultados históricos del CSV.

- Unificar el flujo completo de `uv run memorias`: regenerar y validar Mathcad con las entradas maestras, sin optimizar, generar memorias, imprimir anexos recién generados y consolidar intercalados en A4. `--mathcad` queda como alias. Cancelar ante errores y conservar el consolidado anterior. Las ejecuciones individuales no reemplazan el consolidado completo.

- Consolidar únicamente `memoria.pdf` con todas las páginas en A4 vertical, centradas y escaladas proporcionalmente sin rasterizar. Retirar los individuales obsoletos de los muros consolidados después de publicar; preservar los PDF fuente.

- Incorporar opcionalmente la captura PNG homónima de SAP2000 (`output/sap2000/MXX.png`) bajo el título de cada memoria, centrada y con altura máxima de 48 mm. Advertir por muro si falta o no se puede leer; generar sin captura. Mantener el flujo de impresión y consolidación.

## 1.5.0

- Corregir la creación de temporales con ACL heredadas en Windows/Python 3.13+, serializar PDF en memoria antes de publicar y liberar referencias COM antes de limpiar temporales. Interrumpir el lote ante errores de publicación.

- Publicar `mathcad --print` en `output/mathcad/print/`; reescribir los PDF mediante PyMuPDF en archivos nuevos del destino, sin trasladar los permisos del productor. Validar estructura, páginas y renderizado antes de publicar.
- Incorporar `memorias --mathcad` para consolidar las memorias y las impresiones nativas recién generadas por muro y generar `output/memorias/entregable/memoria.pdf` en orden natural. Invocar internamente el mismo procedimiento que `mathcad --print`; cancelar si falla alguna impresión, sin reutilizar anexos antiguos. Rechazar entradas ausentes o inválidas antes de publicar.
- Sin nuevas dependencias. Pruebas nativas de Mathcad y permisos en Windows pendientes.

- Incorporar `uv run mathcad --print` para exportar los MCDX de `output/mathcad/` a PDF mediante la API COM nativa de Mathcad Prime; admite `--limit`.
- Exportar desde copias temporales, preservar los originales y validar los PDF con PyMuPDF antes de sustituir salidas anteriores. Registrar errores por archivo e interrumpir si no se puede cerrar la copia.
- Mantener el recálculo y la validación cruzada existentes sin cambios de metodología. Sin dependencias Python nuevas. Requiere Microsoft Print to PDF; prueba nativa en Windows pendiente.

## 1.4.10

- Heredar la clasificación gráfica de los bastones desde los conjuntos principales de pantalla y zapata: `Elemento` (Pantalla o Zapata) y `Sentido de Refuerzo` (Longitudinal), conservando los valores exactos del maestro y comprobando la clasificación esperada.
- Comprobar parámetros de instancia de texto y validar la asignación antes y después del commit; registrar referencia y valores en el JSON. No modificar filtros, armaduras existentes, geometría ni restricciones. Prueba nativa pendiente.

## 1.4.9

- Unificar separación vertical de títulos de las seis vistas de modelo con la vista de acero superior de zapata de la plantilla. Mantener coordenada horizontal, longitud de línea, centro, escala y rotación; no modificar leyendas ni otras vistas.
- Conservar ajustes de recorte de 1.4.8 y generación de 1.4.7. Prueba nativa pendiente.

## 1.4.8

- Excluir el solado de los recortes de elevaciones de trasdós e intradós, suponiendo que la plantilla lo oculta por filtro de tipo. Reducir su margen inferior de 5 a 2 cm de modelo.
- Mantener recortes de zapata, corte transversal, SectionBox, centros de viewports, títulos y lógica de generación de 1.4.7. Prueba nativa pendiente.

## 1.4.7

- Simplificar reconstrucción de solados: borrar una vez y permitir dependencias auxiliares; proteger elementos principales y láminas.
- Registrar cambios de etiquetas y pérdidas de cotas como revisión documental sin bloquear el guardado; conservar verificaciones técnicas y rollback de errores reales.
- Corregir bloqueos observados en el lote nativo 1.4.6. Ejecución nativa de 1.4.7 pendiente.

## 1.4.6

- Admitir la cascada de eliminación de los símbolos de dirección de vano de pisos estructurales, exclusivamente si son dependencias lógicas del solado y de la categoría y clases verificadas en los informes nativos de 1.4.5. Registrar los IDs eliminados; no recrear explícitamente estos símbolos.
- Mantener la protección de otros elementos, la reversión de errores y la secuencia previa al redimensionamiento. Añadir prueba de regresión para los casos de talón y puntera. Prueba nativa pendiente.

## 1.4.5

- Corregir secuencia de solados: retirar los afectados antes de mover niveles y grillas; conservar los que cumplen y reconstruir tras ajustar la geometría.
- Liberar alineaciones ocultas vinculadas al solado, auditar borrado reversible y distinguir dependencias de croquis y cotas del solado de referencias ajenas. Registrar elementos eliminados y cotas por reponer.
- Registrar fallos de transacción y solicitar rollback sin resolución automática; mantener protecciones de concreto, acero y documentación. Prueba nativa pendiente.

## 1.4.4

- Validar solados por geometría y cota superior absoluta, sin imponer nivel Dentellón ni offset cero. Conservar el nivel real de la plantilla y recalcular el offset tras redimensionar; el continuo hereda el nivel del talón.
- Conservar Structural y controles geométricos, de volumen y de dependencias. Añadir pruebas de niveles y offsets alternativos; ejecución nativa pendiente.

## 1.4.3

- Admitir solados con Structural activado o desactivado; conservar el valor individual al reconstruir mediante la sobrecarga explícita de Floor.Create y comprobarlo antes y después del commit.
- Para solado continuo, exigir coincidencia de Structural entre talón y puntera. Mantener separación del metrado de concreto armado, geometría, composición y demás módulos.
- Pruebas unitarias sin Revit; ejecución nativa pendiente.

## 1.4.2

- Incorporar los solados no estructurales de 10 cm del maestro. Con dentellón: tres solados; sin dentellón: un solado continuo bajo zapata, sin sobreancho.
- Conservar elementos sin cambios; reconstruir únicamente contornos incompatibles con `Floor.Create`, rechazando pérdidas de referencias externas. Validar geometría, volumen y restauración en test.
- Ampliar recortes de elevaciones, corte y SectionBox para incluir el solado sin modificar centros, escalas, títulos ni composición. Registrar metrado de solado independiente y revisar inclusión en la tabla de concreto.
- Sin cambios en armaduras, bastones, cálculo, lanzador ni otros módulos. Ejecución nativa pendiente.

## 1.4.1

- Actualizar el maestro predeterminado `templates/revit/plantilla.rvt` y su IFC de referencia con el M01 revisado.
- Conservar la composición manual de todas las láminas, centros, escalas, rotaciones, títulos, cajetines y tablas. No dividir ni redistribuir hojas; registrar solapes y desbordamientos para revisión manual.
- Mantener CropBox, View Range, SectionBox y la restauración de centros de viewports; no modificar el cálculo, las restricciones de armaduras ni la generación de bastones.
- Admitir `uv run revit --template` (selector RVT en la carpeta del maestro) y `uv run revit "ruta/al/maestro.rvt"`. El comando sin argumentos conserva el maestro predeterminado.
- Vincular la plantilla seleccionada con los datos y la salida del proyecto, también fuera del repositorio, sin copiar ni modificar el RVT original. Mantener la validación de compatibilidad del maestro.
- Unificar la revisión del generador con la versión del paquete. Pruebas unitarias sin Revit; ejecución nativa pendiente.

## 1.4.0

- Reemplazar la conversión PDF→SVG de `dvisvgm`/Poppler por PyMuPDF, administrado por `uv`, sin dependencia de Ghostscript ni MSYS2 para las fórmulas.
- Compilar las expresiones únicas de ambas variantes en una sola ejecución de LuaLaTeX; validar los SVG y detener el lote ante un error común.
- Conservar la formulación simbólica y los estilos de cumplimiento de la corrección anterior. No se alteran cálculos, parámetros ni bibliografía local.

## 1.3.8

- Incorporar `uv run memorias` con generación de HTML y PDF y entrada individual `--archivo`.
- Citar AASHTO LRFD, 10.ª edición (2024), y presentar las hipótesis y resultados en redacción técnica impersonal.
- Validar consistencia de parámetros, presiones, asentamientos, estados y relaciones de cortante; aceptar coincidencia con el maestro solo si también coinciden las expresiones y referencias de resultado.
- Sin cambios en los cálculos ni otros módulos. No se requiere metrado ni lectura del EMS.

## 1.3.7

- Limitar `movimiento-tierras` a exportar los reportes nativos de listas existentes y consolidar XML a CSV.
- Eliminar `--actualizar-modelo`, reconstrucción, SaveAs, consulta de `IsOutOfDate` y bloqueo por errores de intersección de taludes en consola.
- Mantener la copia temporal sin guardar, filtros genéricos, selector, formato CSV y validaciones de integridad de los datos; no certificar ni intervenir el modelo.

## 1.3.6

- Eliminar `--nueve-muros`, patrones de nombres y restricciones de una región o grupo homónimo por corredor. Descubrir grupos por tipos de materiales e inventario nativo.
- Validar fuentes muestreadas mediante ObjectId, admitir grupos homónimos en distintos ejes y preservar los CSV existentes cuando los nombres son únicos.
- `--group` (alias `--wall`) y `--alignment` son filtros opcionales. `--actualizar-modelo` reconstruye todos los corredores solo si se solicita.
- Conservar listas exclusivas Cut/Fill, XML directo, selector y precisión de cantidades. Sin cambios en otros módulos. Prueba nativa pendiente.

## 1.3.5

- Mantener detección de múltiples alineamientos; ordenar por muro y verificar corredor homónimo, baseline y extremos de Sample Lines (tolerancia 1 cm).
- `--nueve-muros` exige los nueve tramos del proyecto, sin filtros; `--actualizar-modelo` reconstruye los corredores Mxx y publica un DWG nuevo junto al original después de validar los XML. No modifica el original ni crea materiales faltantes.
- Rechazar colisiones de progresivas al redondear y reportes de un mismo grupo asociados a distintos alineamientos.
- Conservar el selector, el parser XML directo, las columnas A:K y los restantes módulos. Prueba nativa de la nueva versión pendiente en Civil 3D 2026.

## 1.3.4

- Redondear únicamente la progresiva de los CSV de corte y relleno a tres decimales, con acarreo al kilómetro siguiente cuando corresponda; conservar áreas, volúmenes, XML y validaciones internas sin cambios.

## 1.3.3

- Leer directamente los atributos de cantidades de AeccEarthworkXML, sin XSL, HTML ni PowerShell; conservar precisión nativa y encabezados A:K.
- Recuperar ejecuciones anteriores con `--from-reports`, sin abrir Civil 3D.
- Validar unidades, identidad del grupo y alineamiento, tipos de material, progresivas y acumulados; mantener advertencias de curvatura.
- Contrastar 18 XML reales con sus HTML (2,952 valores numéricos coincidentes a dos decimales). Sin cambios en la extracción C# ni en el generador de ensamblajes.

## 1.3.2

- Separar la generación XML nativa de la transformación HTML. Ejecutar Earthwork.xsl en Windows PowerShell 5.1 (.NET Framework), sin habilitar scripts en .NET 10.
- Conservar el manifiesto de reportes y XML antes de transformar; registrar diagnóstico separado. Scripts únicamente para la hoja Autodesk instalada en su ruta estándar; sin cambios en seguridad de Civil 3D.
- Conservar CSV, selector Tkinter, ejecución headless y validaciones de cantidades. Pendiente prueba de transformación nativa en Windows.

## 1.3.1

- Ruta DWG opcional en `uv run movimiento-tierras`: selector Tkinter de archivos DWG, cancelación limpia y ruta explícita conservada para automatización.
- Sin cambios a la extracción nativa ni al generador de ensamblajes.

## 1.3.0

- Nuevo comando independiente `uv run movimiento-tierras "ruta\model.dwg"`: exporta reportes nativos de corte y relleno de los grupos de Sample Lines existentes, con CSV compatibles con las tablas de metrado.
- Ejecución headless reutilizando Core Console y TRUSTEDPATHS, copia temporal del DWG, verificación SHA-256, detección dinámica de listas Cut/Fill y validación de progresivas y acumulados.
- Conserva XML y HTML Earthwork para auditoría; no recalcula cantidades ni descuenta sólidos. Filtros de grupo/alineamiento y alternativa gráfica.
- Sin cambios a la generación de ensamblajes, plantilla ni demás módulos. Pruebas del parser y consolidación; compilación y ejecución Autodesk pendientes de prueba local.

## 1.2.1

- Conservar la pendiente nativa de los taludes proyectados (2H:1V) de la plantilla, sin normalizarla a la pendiente de excavación.
- Ajustar la envolvente nominal del layout y registrar las pendientes nativas copiadas; comprobar que no cambien al regenerar.
- Sin cambios a la plantilla, geometría de excavación ni criterios restantes.

## 1.2.0

- Plantilla maestra de 16 componentes con plataforma, relleno sobre puntera y encuentros con TN; 14 componentes sin dentellón.
- Referencia volumétrica dentro de pantalla, compatible con espesores variables; área de sólidos bajo referencia para control del relleno, sin asumir que es un descuento universal.
- Validación de códigos y conexiones nuevas, normalización de taludes proyectados 1:1, Cut and Fill; tres cotas adicionales por muro.
- Esquema 4; se conserva el lanzador headless, TRUSTEDPATHS, el CSV y el modelo estructural.
- Procedimiento de validación piloto de corte y relleno en README; pendiente ejecución nativa del complemento actualizado.

## 1.1.3

- Core Console por defecto, inicialización Civil 3D y compilación sin referencia directa a AcMgd.dll; `--gui` mantiene el modo gráfico y `--manual` permite depurar manualmente.
- Conserva la ruta de compilación por ejecución de 1.1.2. README documenta autorización recursiva única de la raíz del proyecto mediante TRUSTEDPATHS, sin cambios automáticos de seguridad. Core Console registra los valores efectivos antes de NETLOAD.
- Registro de Core Console, argumentos de lanzamiento, tiempo máximo, comprobación del resultado y limpieza del temporal tras salida correcta; conserva el temporal ante errores.
- Sin cambios a geometría, cotas, plantilla ni optimizador. Ejecución y compilación headless pendientes de prueba nativa en Civil 3D.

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
