# Muros

Herramienta para la optimización geométrica, verificación geotécnica y modelado estructural de muros de contención de concreto armado en voladizo, con pantalla rectangular o trapezoidal, zapata y dentellón opcional. Integra Python, Mathcad Prime, SAP2000, Revit y Civil 3D.

## Requisitos e instalación

- Windows, Python 3.13 o superior y [uv](https://docs.astral.sh/uv/).
- Mathcad Prime 12 para el recálculo y la exportación PDF mediante COM. Activar **Microsoft Print to PDF** en Windows para `mathcad --print`.
- SAP2000 v26 para importar, analizar y diseñar los modelos S2K.
- Revit 2026 con Dynamo y motor CPython3 para el modelado de concreto y armaduras.
- Civil 3D 2026 y .NET SDK 8 (x64) para el generador de ensamblajes.
- Excel para actualizar y guardar la distribución de acero con sus fórmulas recalculadas.

Desde la raíz del repositorio:

```powershell
uv sync
```

Las dependencias de Python (`numpy`, `scipy`, `pywin32`) se gestionan mediante `pyproject.toml` y `uv.lock`. Las aplicaciones de ingeniería se instalan y licencian por separado.

## Estructura del proyecto

```text
muros/
├── pyproject.toml
├── uv.lock
├── src/
│   ├── muros/
│   │   ├── optimizer.py       # Optimización individual
│   │   ├── batch.py           # Optimización por lotes
│   │   ├── mathcad.py         # Generación de hojas MCDX
│   │   ├── mathcad_run.py     # Recálculo COM y verificación
│   │   ├── mathcad_print.py   # Exportación PDF nativa por COM
│   │   ├── civil3d.py        # CSV, geometría y lanzamiento Civil 3D
│   │   ├── movimiento_tierras.py # Exportación de reportes de cantidades
│   │   ├── revit_run.py      # Apertura de la plantilla RVT
│   │   └── model/             # Generación y validación de modelos S2K
│   ├── civil3d/             # Complemento .NET para Civil 3D
│   └── revit/
│       ├── datos.py          # Lectura y validación de Excel y Mathcad
│       ├── generador.py      # Motor de modelado Revit
│       └── generador.dyn     # Grafo Dynamo (CPython3)
├── templates/
│   ├── civil3d/plantilla.dwg # Ensamblaje maestro muro y estilo Muros
│   ├── mathcad/plantilla.mcdx
│   ├── sap2000/M01/M01.s2k   # Referencia de modelado
│   ├── revit/plantilla.rvt   # Maestro sin bastones
│   └── distribucion_acero.xlsx
└── output/                   # Resultados locales; excluidos de Git
    ├── optimizer/
    ├── mathcad/
    ├── s2k/
    ├── civil3d/              # DWG, manifiesto y logs por lote
    ├── movimiento-tierras/   # CSV consolidados y reportes nativos
    └── revit/
        ├── _launcher/           # Grafos temporales, puente y resultado del lanzamiento
        ├── Muros_Pruebas_.../     # JSON por muro y resumen
        └── Muros_Generados_.../   # RVT y JSON por muro; resumen en raíz del lote
```

## Comandos y flujo de trabajo

| Comando | Descripción |
|---|---|
| `uv run optimize` | Optimiza el muro indicado en `config/parametros.toml`. |
| `uv run batch-optimize` | Optimiza los muros de `config/parametros.toml` y genera las hojas MCDX. |
| `uv run mathcad` | Regenera, recalcula y valida las hojas a partir de las entradas maestras y dimensiones adoptadas, sin optimizar. |
| `uv run mathcad --print` | Exporta las hojas existentes de `output/mathcad/` a PDF nativo en `output/mathcad/print/`, sin guardar cambios en los MCDX. |
| `uv run model` | Genera y verifica los modelos S2K a partir de las hojas Mathcad recalculadas. |
| `uv run revit` | Abre el maestro predeterminado mediante Windows. |
| `uv run revit --template` | Selecciona un maestro RVT en un diálogo de archivos. |
| `uv run revit "ruta/al/maestro.rvt"` | Abre el RVT indicado. |
| `uv run civil3d` | Genera un DWG con los ensamblajes nativos a partir del CSV y el maestro. |
| `uv run movimiento-tierras` | Exporta las listas de corte y relleno existentes a dos CSV consolidados. |

### 1. Optimización y verificación geotécnica

Editar exclusivamente `config/parametros.toml` para los parámetros generales, límites de optimización, materiales, acciones y datos geotécnicos de cada muro. Las unidades están indicadas en las claves y comentarios. `optimize` utiliza `optimizacion.muro_individual`; `batch-optimize` utiliza `[muros]`.

El optimizador utiliza evolución diferencial con variables discretizadas, múltiples semillas y restricciones de estabilidad y resistencia. Conserva las alternativas factibles encontradas, ordenadas por el objetivo y el volumen de concreto. El resultado es el mejor candidato encontrado, no una garantía de óptimo global. La función objetivo permite incluir el costo del movimiento de tierras; en la configuración actual esta contribución está desactivada.

```powershell
uv run batch-optimize
uv run mathcad
```

`batch-optimize` genera las hojas y el resumen de geometrías optimizadas. `mathcad` reconstruye las hojas desde la plantilla, aplica las entradas maestras, conserva las dimensiones de cada MCDX existente (si no existe, las recupera de `output/optimizer/resumen_DE.csv`), recalcula mediante COM y compara factores de seguridad y relaciones demanda/capacidad por cortante con una evaluación Python de las mismas dimensiones. No ejecuta Differential Evolution ni modifica el CSV histórico. Si falta la geometría, falla sin sustituir las hojas. Para una prueba acotada se admite `uv run mathcad --limit 1`.

#### Impresión de hojas Mathcad a PDF

```powershell
uv run mathcad --print --limit 1
uv run mathcad --print
```

`--print` sustituye el modo de recálculo: recorre los archivos `.mcdx` directamente en `output/mathcad/`, ordenados por nombre, y genera un PDF homónimo en `output/mathcad/print/` (`M01.mcdx` → `print/M01.pdf`). No necesita el CSV del optimizador, no llama al recálculo explícito ni guarda cambios en los MCDX originales. Mathcad puede recalcular al abrir una hoja; imprimir las hojas definitivas previamente recalculadas y guardadas. Los PDF conservan el formato de impresión nativo de la hoja (no son las memorias de `uv run memorias`).

Se utiliza `IMathcadPrimeWorksheet3.SaveAs(ruta_pdf)` a través de COM, con una copia temporal del MCDX y la carpeta original como directorio de trabajo. Se verifica el contenido original mediante SHA-256. La carpeta temporal única se crea con permisos heredados (no con `mkdtemp`, que aplica permisos restringidos en Windows desde Python 3.13). La impresora **Microsoft Print to PDF** debe estar activada; no se cambia la impresora predeterminada. No se necesita LaTeX ni MSYS2 para este comando. Ejecutar desde una terminal normal y una carpeta de proyecto con permisos de escritura del usuario; no es necesario elevar permisos. Los permisos existentes de la carpeta y de archivos antiguos no se modifican. Se reutiliza PyMuPDF para comprobar estructura y renderizado y serializar el PDF en memoria (`tobytes`), sin pasarle un archivo abierto de Windows. Python escribe los bytes en un archivo nuevo creado en la carpeta de destino, sin trasladar las ACL ni atributos del archivo generado por la impresora, antes de sustituir la salida anterior; se descartan cambios de la copia y no se cierran otros documentos ni se fuerza el cierre de la aplicación.

Si un PDF falla, se conserva cualquier salida previa, se informa el error y se devuelve código 1 al finalizar. Si falla la publicación en destino o el cierre de una hoja, se interrumpe el lote y se conserva la copia temporal `.mathcad-print-*` para diagnóstico; cerrarla en Mathcad antes de eliminar la carpeta. Los temporales normales se limpian después de liberar COM, con reintentos; si un proceso conserva un bloqueo se informa la ruta, sin cambiar permisos ni terminar procesos. Ante permisos heredados de ejecuciones anteriores, revisar la ACL de la carpeta y ejecutar sin elevación; comprobar primero la exportación manual a una carpeta normal del usuario. El tiempo de espera de 30 s para detectar el PDF completo comienza después de retornar `SaveAs`; no es un límite de ejecución de COM. Ante un bloqueo o diálogo de Mathcad, revisar la aplicación. Si aparece `E_ABORT`, verificar que se pueda guardar manualmente un PDF desde Mathcad y que Microsoft Print to PDF esté habilitada. Antes de publicar el release, verificar el modo `--print --limit 1` en Windows y revisar visualmente el PDF.

Referencias: [API Worksheet, Prime 12](https://support.ptc.com/help/mathcad/r12.0/en/PTC_Mathcad_Help/API/Object_Worksheet.html), [exportación PDF mediante SaveAs](https://community.ptc.com/mathcad-7/programmatically-print-file-to-pdf-125200), [requisito de Microsoft Print to PDF](https://support.ptc.com/help/mathcad/r12.0/es/PTC_Mathcad_Help/about_file_formats.html).

Si cambia el lote, retirar manualmente las hojas obsoletas de `output/mathcad/` antes de continuar. Las semillas se seleccionan aleatoriamente en la configuración actual; para reproducir una búsqueda concreta, conservar su configuración y fijar las semillas.

### 2. Modelado estructural en SAP2000

```powershell
uv run model
```

El generador construye la malla de shells, espesores y offsets, apoyos, acciones y casos de análisis utilizando los parámetros de las hojas Mathcad guardadas. Para pantallas trapezoidales utiliza espesores y offsets por nudo. Valida el lote antes de reemplazar los archivos S2K publicados.

| Opción | Ruta por defecto |
|---|---|
| `--plantillas` | `output/mathcad/` (hojas recalculadas) |
| `--referencias` | `templates/sap2000/` |
| `--salida` | `output/s2k/` |

La salida de cada muro es `output/s2k/<muro>/<muro>.s2k`. El programa no ejecuta SAP2000. Importar los modelos, comprobar el análisis y realizar el diseño estructural en SAP2000. La combinación de diseño heredada `DIS_E060` corresponde al caso estático `E060`; los casos sísmicos del generador se utilizan para las verificaciones de servicio/estabilidad, no como combinaciones de diseño del acero.

### 3. Distribución de acero

Actualizar `templates/distribucion_acero.xlsx` con los resultados del diseño estructural, recalcular sus fórmulas y guardar. Revit toma de Mathcad la geometría y de Excel los diámetros, separaciones y extensiones de refuerzo. La generación no sustituye el diseño de acero.

El lector descubre dinámicamente las hojas de muro del Excel, excluyendo la hoja de diámetros, y exige correspondencia exacta de nombres y geometría con los MCDX de `output/mathcad/`. Para agregar o retirar muros, mantener sincronizados el lote, las hojas de cálculo y el Excel. Conservar el formato y las referencias de celdas de la plantilla, aunque cambie el número de muros.

### 4. Generación de modelos en Revit

Requiere un maestro RVT local, no compartido, guardado, sin bastones, con las familias, conjuntos de armadura, restricciones, vistas y cotas esperados por el generador. Por defecto utiliza `templates/revit/plantilla.rvt`. Las plantillas alternativas deben derivarse del mismo maestro y conservar los identificadores, geometría de referencia y restricciones esperadas; no se admiten RVT arbitrarios incompatibles.

1. Ejecutar `uv run revit` para abrir `templates/revit/plantilla.rvt` en Revit 2026.
2. Abrir `src/revit/generador.dyn` en Dynamo, en modo Manual.
3. Comprobar la entrada predeterminada `"BATCH|apply";` (o cambiarla para desarrollo) y pulsar Run.

| Entrada del nodo | Operación |
|---|---|
| `"M05-A\|test";` | Prueba un muro, revierte los cambios y guarda sus informes JSON. |
| `"M05-A\|apply";` | Genera y guarda un RVT independiente y sus informes JSON. |
| `"BATCH\|test";` | Prueba todos los muros de Excel, con reversión después de cada muro. |
| `"BATCH\|apply";` | Genera y guarda todos los RVT independientes y sus informes. |

La sintaxis es `MURO|test`, `MURO|apply`, `BATCH|test` o `BATCH|apply`. El primer término selecciona un muro o todos los muros (`BATCH`); el segundo determina si se prueba o se guarda. Sustituir M05-A por el nombre de la hoja correspondiente. Los antiguos modos `MURO|batch`, `height` y `delete` ya no se admiten. Tanto para `test` como para `apply`, abrir el maestro guardado; `apply` crea y abre copias temporales internamente, guarda los resultados independientes y conserva el maestro. No abrir ni crear copias `_GEN` manualmente. También se admite un maestro alternativo `_TEST` o `_MASTER` dentro del proyecto abierto directamente, o cualquier nombre y ubicación seleccionados mediante el lanzador.

#### Lanzador desde terminal

```powershell
uv run revit
uv run revit --template
uv run revit "C:\ruta\mi plantilla.rvt"
```

Sin argumentos abre `templates/revit/plantilla.rvt`. `--template` abre `tkinter.filedialog.askopenfilename` inicialmente en `templates/revit/`; cancelar no abre Revit. La ruta explícita admite archivos RVT existentes dentro o fuera del repositorio. Las opciones son excluyentes. El lanzador registra localmente la asociación entre el RVT seleccionado y la raíz del proyecto en `%LOCALAPPDATA%/muros/revit/templates/` (un JSON por ruta, sin datos de diseño). Dynamo consulta este registro para cargar Excel y Mathcad y guardar los resultados en `output/revit/` del proyecto, incluso si Revit ya estaba abierto. Si se mueve el proyecto o se cambia de maestro, ejecutar nuevamente el lanzador. No se copia ni reemplaza el maestro elegido ni se requiere un IFC alternativo para ejecutar Dynamo. El IFC predeterminado es de referencia.

Abre el maestro mediante la asociación de archivos de Windows (`os.startfile`). No requiere complementos, SDK de .NET, journals ni configuración adicional. Windows y Revit determinan si se abre una nueva sesión o se utiliza una existente. El comando no confirma que el documento haya terminado de abrirse.

En Revit, abrir Dynamo y cargar `src/revit/generador.dyn`. El grafo se distribuye en modo Manual con `"BATCH|apply";` como entrada predeterminada; pulsar Run cuando corresponda. Las pruebas y la selección individual siguen disponibles editando el nodo de entrada. El lanzador no modifica el grafo ni las plantillas.

Si se instaló el bridge anterior, cerrar Revit y retirar únicamente `MurosBridge.addin` de `%APPDATA%/Autodesk/Revit/Addins/2026/`. El código fuente `src/revit/bridge/` ya no es necesario. No se requiere desinstalar .NET.

#### Armaduras y bastones

El generador conserva los conjuntos principales y adapta sus diámetros y distribuciones. Para conjuntos Shape Driven con regla MaximumSpacing utiliza `Rebar.MaxSpacing`; mantiene el procedimiento correspondiente para Free Form. Si no existe dentellón, elimina el elemento y las armaduras y anotaciones dependientes.

Los bastones se detectan por hoja de Excel, no por nombre de muro. Se admiten actualmente los siguientes tipos:

| Tipo | Diámetro | Separación (cm) | Extensión (cm) |
|---|---|---|---|
| Pantalla, trasdós vertical | D12 | G12 | D14 |
| Zapata, superior transversal al eje del muro | D28 | G28 | D30 |

Se redondea exclusivamente la extensión hacia arriba al múltiplo de 5 cm inmediatamente superior o igual. Los valores original y redondeado se guardan como `extent_excel_m` y `extent_m`.

- **Pantalla:** extensión vertical desde `z = t`; doblez referencial hacia el talón, próximo al fondo de zapata y por encima del acero inferior. La proyección horizontal referencial es 15.5 diámetros; no constituye una comprobación de anclaje.
- **Zapata:** extensión hacia el talón desde la cara real del trasdós. Hacia la puntera se prolonga hasta el recubrimiento lateral y termina con un doblez descendente. Se ignora la longitud opuesta de Excel.

Se crean conjuntos nativos de Revit (`Rebar.CreateFromCurves`) intercalados en los intervalos del acero principal, verificando que la separación efectiva no exceda la especificada. Las configuraciones de bastones no implementadas o que no caben en el elemento producen un error explícito. El informe registra cantidades, longitudes, pesos estimados, recubrimientos e interferencias aproximadas. Comprobar manualmente los anclajes, interferencias y etiquetas antes de emitir planos.

Los bastones nuevos heredan exclusivamente los parámetros de instancia de texto `Elemento` y `Sentido de Refuerzo` de su conjunto principal de referencia (`pantalla_vertical_1` o `zapata_transversal_1`). El maestro debe tener `Elemento = Pantalla` o `Zapata` según la referencia y `Sentido de Refuerzo = Longitudinal` en ambas. Los valores se heredan y se comprueban contra esa clasificación esperada. Se conserva el texto exacto, se valida antes y después del commit y se registra en `bastones_created[].graphics`. Si faltan parámetros o son ambiguos, la generación del muro con bastones informa un error explícito. Los filtros de la vista y las barras existentes no se modifican. La exportación IFC estándar puede omitir los parámetros personalizados; comprobarlos en Revit.


#### Solado

El maestro de 1.4.10 requiere los tres pisos (estructurales o arquitectónicos) de tipo `Solado - 10 cm` (ID 1714268), material Solado, espesor 0.10 m. IDs originales: talón 1714265, puntera 1714854, dentellón 1714493. Las plantillas alternativas deben incluir estos elementos. No unirlos al concreto estructural ni bloquear el croquis a caras o grillas. Las dependencias auxiliares de los pisos, incluidos símbolos de dirección de vano, pueden desaparecer en la reconstrucción; se registran sus IDs y no se recrean explícitamente. No se modifica el maestro.

Se dimensionan según la zapata y el ancho real del dentellón (no la cara inclinada de pantalla); bajo el dentellón el solado se ajusta a su cota inferior, independientemente del nivel de referencia y offset del maestro. Se conserva el nivel real de cada solado y se recalcula el offset a partir de su elevación de proyecto; el continuo hereda el nivel del talón. Sin dentellón, se crean los límites de un único solado continuo. Se conservan los pisos que ya cumplen; los que cambian se reconstruyen con su mismo tipo y nivel de referencia, y offset recalculado, conservando Structural, Mark y Comments (Mark del continuo: Solado-Continuo). Para el solado continuo, Structural de talón y puntera debe coincidir; se conserva ese valor. Se verifica Structural antes y después del commit. Sus IDs pueden cambiar. Antes de mover niveles/grillas, se retiran solados que requieren cambios y se liberan únicamente restricciones ocultas vinculadas a ellos. El borrado se ejecuta una sola vez; se protegen los elementos principales, armaduras, grillas, niveles, vistas, viewports y láminas. Se registran las cotas perdidas y diferencias de etiquetas (`tag_changes`) sin bloquear la salida. Los errores de commit se registran y provocan rollback mediante FailuresProcessing, sin aceptar resoluciones automáticas. Las etiquetas/cotas individuales de solado y las sobreescrituras gráficas por elemento no se transfieren; usar estilos por tipo/material y añadir cotas al final si es necesario.

El JSON registra `solado_before`, `solado_expected`, `solado_operations`, `solado_precommit`, `solado_after` y volumen separado. El volumen de concreto estructural y el acero no incluyen solado. La tabla existente `Metrado - Concreto` se audita y se reporta si incluye solado (`solado_schedule_issues`); no se crean ni editan tablas de lámina. Si hace falta una tabla nativa independiente, crearla con categoría Floors y filtro por tipo `Solado - 10 cm`. Los ensayos comprueban restauración de los solados originales.

#### Vistas y documentación

En la vista de acero superior de zapata, el View Range queda referido al nivel Zapata: Top = `t + 0.10 m`, Cut Plane = `t - 0.05 m`, Bottom y View Depth = `t - 0.10 m`.

Los recortes rectangulares utilizan 20 cm horizontales (`CROP_HORIZONTAL_MARGIN_M = 0.20`) y 5 cm superiores (`CROP_VERTICAL_MARGIN_M = 0.05`) en los ejes locales de la vista. Las elevaciones de trasdós e intradós excluyen el solado de la envolvente y tienen 2 cm de margen inferior (`CROP_ELEVATION_BOTTOM_MARGIN_M = 0.02`): con `z = 0` en el fondo de zapata, sus límites verticales son `t + Hp + 0.05` y `-dk - 0.02` (`dk=0` si no hay dentellón). Se presupone que el maestro oculta el solado en esas elevaciones mediante un filtro por tipo de piso, no por ElementId; el módulo no modifica la visibilidad. Las plantas de zapata mantienen sus recortes y márgenes previos. El corte transversal incluye el solado y conserva sus márgenes de 5 cm superior/inferior: límites `t + Hp + 0.05` y `-dk - 0.10 - 0.05`. El SectionBox del isométrico utiliza 20 cm en X/Y y 5 cm en Z globales, incluye todo el concreto y solado, desactiva el Crop Region 2D heredado y conserva la cámara.

**Composición manual de láminas.** El maestro RVT seleccionado determina la cantidad de láminas, asignación de vistas, posiciones de los viewports, escalas, rotaciones, numeración de detalle y cajetines. Las leyendas pueden aparecer en varias hojas. Las seis vistas de modelo existentes deben conservar sus identificadores y estar colocadas exactamente una vez cada una; se admiten otras vistas, tablas y leyendas. No se crean, dividen, eliminan ni redistribuyen láminas automáticamente.

Tras regenerar los recortes y SectionBox, se restauran los centros de los viewports en coordenadas de papel, con tolerancia de 1 mm, incluyendo la isometría. Se conserva `LabelOffset.X` (posición horizontal relativa a la esquina inferior izquierda del viewport), `LabelLineLength`, el tipo de viewport y la escala. Para las seis vistas de modelo, `LabelOffset.Y` se toma de la planta de acero superior de zapata del maestro (o de la inferior si falta el título superior); no se modifica el título de leyendas ni de vistas auxiliares. Se registra el objetivo en `viewport_label_targets`. No se fuerza 1:20. No se alteran profundidad de corte ni Annotation Crop. Las regiones de recorte y cajas 3D continúan ajustándose a las dimensiones calculadas de cada muro con los márgenes anteriores.

Se sustituye el código independiente `M01` en el número y nombre de las láminas y en los nombres de las seis vistas de modelo, conservando los sufijos (por ejemplo, `M01-02` → `M05-B-02`). Los campos sin ese código se conservan; el JSON enumera los números sin código. Se comprueba la pertenencia a la hoja, identidad de cada viewport, cajetines y tablas.

Se registran solapes entre cajas y títulos de distintos viewports por hoja y desbordamientos respecto al Outline de papel real; estos problemas gráficos se dejan para revisión manual (`sheet_layout.status = review_fit`), sin desplazar otras vistas ni reducir escalas. No se detectan invasiones del cajetín interior o de tablas por superposición gráfica. El informe incluye `sheets_before`, `sheets_expected`, `sheet_layout.sheets`, `viewports_before` y `viewports_after`; estos dos últimos se indexan por ElementId de viewport, no por ID de vista. Se verifican las posiciones y los recortes al revertir un ensayo.

#### Validación y estados de ejecución

Probar primero un muro con bastones y luego el lote completo. Cada ejecución crea una carpeta nueva bajo `output/revit/`. En `apply`, cada muro tiene una subcarpeta con su RVT y JSON en `Muros_Generados_.../`. En `test`, los JSON se guardan también por muro en `Muros_Pruebas_.../`, sin RVT. El resumen permanece en la raíz del lote. Ejemplo:

```text
output/revit/Muros_Generados_.../
├── M01/
│   ├── M01.rvt
│   └── Muros_Revision_M01_....json
├── M05-A/
│   ├── M05-A.rvt
│   └── Muros_Revision_M05-A_....json
└── resumen_Muros_Generados_....json
```

 Los errores previos a una ejecución pueden registrarse en `Muros_Error_.../` si se localiza el proyecto. No se utiliza la antigua carpeta `output/revit/json/`; sus informes históricos pueden archivarse o eliminarse manualmente.

| Estado | Interpretación |
|---|---|
| `OK_TEST` / `OK_BATCH_TEST` | Pruebas sin incidencias registradas. |
| `REVIEW_TEST` / `REVIEW_BATCH_TEST` | Se requiere revisar los motivos registrados; no implica necesariamente un error de ejecución. |
| `OK_APPLY` / `OK_BATCH` | Aplicación o generación completada sin incidencias registradas. |
| `REVIEW_APPLY` / `REVIEW_BATCH` | Modelo generado para revisión, con observaciones pendientes. |
| `ERROR` / `INCOMPLETE_BATCH` | Error de ejecución o lote incompleto. |

Revisar `review_reasons`, `constraint_issues`, `constraint_diagnostics`, `centerline_issues`, `footing_cover_issues`, `unexpected_lost_dimension_ids`, `new_warnings`, `bastones_created`, `bastones_interferences`, `view_adjustments`, `view_adjustment_issues`, `viewports_before`, `viewports_after`, `viewport_overlaps` y `sheet_layout` (modo, número de hojas, Outline, escalas, desbordamientos y viewports de cada hoja) cuando estén disponibles. Se registran las restricciones por etapas (geometría, acero, regeneración y commit), y se comprueba el recubrimiento de las capas principales de zapata. Los modos de prueba revierten sus cambios; los ID de los bastones creados durante la prueba son transitorios.

Las incidencias técnicas de restricciones, geometría, recubrimiento o advertencias nuevas bloquean la consolidación. Los solapes estimados de bastones, anclajes referenciales, ajustes de vistas fallidos y pérdidas previstas de anotaciones dependientes del dentellón pueden quedar como observaciones de revisión. Un estado de ejecución satisfactorio no certifica el diseño ni sustituye la revisión de los planos.

## Resultados y control de versiones

| Ruta | Contenido |
|---|---|
| `output/optimizer/*_DE.csv` | Alternativas geométricas factibles. |
| `output/optimizer/resumen_DE.csv` | Secciones seleccionadas y factores de seguridad. |
| `output/mathcad/` | Hojas MCDX generadas y recalculadas. |
| `output/s2k/` | Modelos SAP2000. |
| `output/revit/Muros_Pruebas_.../` | Informes JSON de pruebas y resumen, sin modelos. |
| `output/revit/Muros_Generados_.../` | Modelos RVT independientes, informes JSON y resumen. |
| `output/revit/Muros_Error_.../` | Diagnóstico de errores previos a una ejecución, cuando es posible. |

Si se migra desde una revisión anterior a 05.6, mover manualmente los CSV antiguos de `output/` a `output/optimizer/`. No es necesario repetir la optimización únicamente por el cambio de ruta.

Git conserva el código, la documentación, el lockfile y las plantillas de entrada. Se excluyen los resultados regenerables, cachés, entornos locales, informes antiguos junto al maestro y copias de seguridad de Revit. Las plantillas binarias y el Excel pueden contener datos de proyectos reales, metadatos o información de terceros: revisar su contenido y permisos antes de publicar el repositorio. Mantener copias externas de entregables definitivos y resultados de diseño no regenerables.

## Alcance de esta versión

Versión del paquete y revisión del generador Revit: **1.4.10**. Las operaciones que dependen de las aplicaciones propietarias deben comprobarse en sus entornos nativos, en particular los ajustes de vistas y el resultado final de las armaduras y sus anclajes. Los parámetros y las hipótesis de cálculo deben adaptarse y verificarse para cada proyecto.


## Ensamblajes de movimiento de tierras en Civil 3D (v1.2.1)

El comando lee `output/optimizer/resumen_DE.csv` (UTF-8 con BOM admitido, delimitador `;`) y toma `Muro, Hp, bp, bh, bf1, bf2, t, bk, dk, B`. No depende de Mathcad, de la lista de muros de `batch.py` ni de un número fijo de filas. Si existe `volumen`, comprueba que corresponda al área estructural sin sardinel. El CSV debe corresponder a la geometría definitiva; no debe regenerarse el optimizador innecesariamente si ya se aprobaron los resultados.

La plantilla versionada `templates/civil3d/plantilla.dwg` contiene el ensamblaje `muro`, Code Set Style `Muros` y los dieciséis componentes acordados: `exc_aux`, `exc_fondo`, `exc_izq`, `exc_der`, `muro_aux`, `pantalla`, `zapata`, `solado_talon`, `solado_dentellon`, `solado_puntera`, `proy_izq`, `proy_der`, `relleno_ref`, `proy_puntera`, `proy_talud_izq`, `proy_talud_der`. Los códigos se conservan en minúsculas. Los nombres de los subensamblajes generados se prefijan con el identificador del muro para evitar colisiones (por ejemplo, `M01-exc_aux`), sin cambiar los códigos. El complemento trabaja sobre una copia del DWG, replica los componentes nativos y reconstruye sus conexiones en los vértices geométricos requeridos; valida sus códigos, parámetros y geometría. No modifica el maestro original. Si `bk=dk=0`, crea catorce componentes: fondo recto y solado continuo (`solado_talon`); no crea los dos componentes redundantes. No se usa un DWG por muro.

Hipótesis en `src/muros/civil3d.py`: trasdós +3.30 m, coronación nominal a rasante, sardinel 0.15 x 0.15 m no estructural, solado 0.10 m sin sobreancho (también bajo el dentellón), sobreancho de excavación general 0.50 m por lado, taludes exteriores y de dentellón 1:1, dentellón alineado con el trasdós. La geometría de referencia del relleno incorpora plataforma horizontal de ±3.30 m, coronación nominal a rasante y 0.50 m de relleno sobre puntera. `relleno_ref` atraviesa el interior de la pantalla (incluidas las trapezoidales); no es una superficie física. Los cuatro taludes exteriores deben tener asignada `terreno natural` como objetivo en el corredor de destino. Los dos taludes `proy_talud_*` conservan la pendiente nativa de la plantilla (2H:1V según el criterio del usuario), sin sobrescribirla, y requieren Cut and Fill. La envolvente nominal del layout utiliza 2H:1V; `resultado.json` registra los valores nativos de pendiente de las copias. No se modifica la plantilla durante la generación. Los volúmenes de movimiento de tierras se obtendrán posteriormente con la topografía, no con el DWG de ensamblajes. El talud de excavación es una hipótesis de cubicación, no una verificación de estabilidad temporal.

```powershell
uv sync
uv run civil3d --dry-run
uv run civil3d --wall M01
uv run civil3d
uv run civil3d --gui --wall M01
```

`--dry-run` solo valida el CSV y crea el manifiesto geométrico, sin ejecutar Autodesk. `--wall` acepta cualquier identificador presente en el CSV. `--csv` y `--template` permiten usar rutas alternativas; `--margin` modifica la holgura de la cuadrícula. Si el arranque automático no funciona, use `uv run civil3d --wall M01 --manual`, abra **trabajo.dwg** en la ruta temporal que muestra la consola (también `working_dwg` en el JSON) en Civil 3D 2026 y ejecute `SCRIPT` seleccionando `generar.scr`, o cargue la DLL mediante `NETLOAD` y ejecute `MUROSASSEMBLIES` introduciendo la ruta del JSON. No ejecute el comando en el dibujo de trabajo topográfico; el complemento verifica la ruta y lo rechaza. Autorice el complemento en la instalación de Autodesk conforme a sus políticas de seguridad; no desactive globalmente SECURELOAD. `--acad-dir` y `--profile` permiten seleccionar la instalación y perfil de Civil 3D; `--timeout` ajusta el tiempo máximo de espera del lanzador.

Cada ejecución crea `output/civil3d/<fecha>/assemblies.json`. Una ejecución nativa también genera `build.log`, `plugin/`, `generar.scr`, `resultado.json` y, únicamente al completarse, `assemblies.dwg`. Los ensamblajes se nombran como el CSV y se organizan en `ceil(sqrt(N))` columnas y `ceil(N/columnas)` filas, con separación calculada de sus envolventes, incluyendo cotas y un MTEXT por muro. Las cotas son entidades RotatedDimension no asociativas creadas desde los vértices nativos de los subensamblajes después de su parametrización y verificadas contra el valor esperado. Se colocan en `COTAS_ASSEMBLY` con estilo independiente `MUROS_ASSEMBLY` (dos decimales, metros, texto 0.10 m); si se modifica el ensamblaje después de generarlo, se deben regenerar las cotas. Las mediciones efectivas se registran en `resultado.json`. La copia `trabajo.dwg` se crea fuera de output, en el directorio temporal del sistema. En modo Core Console se limpia después de la salida correcta del proceso; ante un fallo se conserva para diagnóstico. En modo gráfico, si Civil 3D la conserva abierta o bloqueada, puede eliminarse después de cerrar el dibujo. Abra `assemblies.dwg` para trabajar sobre el resultado publicado. Se eliminan el maestro y las anotaciones originales solo de la copia de trabajo; si se detecta otra geometría original no reconocida, se aborta sin publicar el DWG. Los estilos de la plantilla se conservan. Si se detecta un error, consultar `resultado.json`, `build.log` y la consola F2. El modo headless espera el cierre de Core Console y comprueba resultado.json y los nombres de ensamblajes; el modo gráfico mantiene Civil 3D abierto. Para transferir los ensamblajes al DWG topográfico, usar la herramienta de importación de ensamblajes o una paleta de herramientas de Civil 3D, no el portapapeles genérico de AutoCAD sin comprobar las conexiones.

El manifiesto usa esquema 4. Las cotas se omiten cuando su longitud es cero; en muros sin dentellón la profundidad general es también la máxima, por lo que no se duplica. Las profundidades están referidas a la rasante nominal y no al terreno natural real.

Pruebas geométricas sin Autodesk: `$env:PYTHONPATH = "src"; uv run python -m unittest discover -s tests -v`. La compilación contra las bibliotecas de Autodesk y el comportamiento nativo de la copia de subensamblajes deben verificarse localmente primero con M01 y después con un caso sin dentellón. La lectura geométrica no es una prueba de ejecución de Civil 3D.

Referencias API Autodesk 2026: [CopySubassembly (origen)](https://help.autodesk.com/cloudhelp/2026/ENU/Civil3D-API/files/html/15072f16-f392-d4f9-f854-60c73fc24e65.htm), [CopySubassembly (punto)](https://help.autodesk.com/cloudhelp/2026/ENU/Civil3D-API/files/html/18d919f2-429e-75ba-f684-ae701e4b7969.htm) y [LinkMulti](https://help.autodesk.com/cloudhelp/2026/ENU/Civil3D-Subassembly-Ref/files/GUID-46ABB0A2-0755-4E85-B4D9-A77A3CB4B9C0.htm).

### Validación piloto de excavación y relleno (1.2.1)

Antes de regenerar el lote completo:

1. `uv run civil3d --dry-run`, luego `uv run civil3d --wall M01` y `uv run civil3d --wall M05-A`. Verificar 16 y 14 componentes respectivamente, conexiones, códigos, cotas, 2H:1V en los taludes proyectados y Cut and Fill. `resultado.json` registra las cotas medidas y el área de sólidos bajo la referencia. Verificar que el Code Set Style Muros oculte `relleno_ref` y muestre `proy`. No usar INSERT para transferir si se pierden las conexiones; usar Tool Palettes, probado en M01.
2. En una copia de model.dwg, crear o actualizar los corredores piloto sobre `muros`/`rasante`; M01 0+028–0+063, M05-A 0+580–0+680 (confirmar progresivas definitivas). Asignar TN a `exc_izq`, `exc_der`, `proy_talud_izq` y `proy_talud_der`. Frecuencia 1 m, incluir extremos y geometría horizontal/vertical. Comprobar todos los encuentros, cotas de empotramiento y la ausencia de invasión del canal. No utilizar otras superficies del LandXML.
3. Crear superficies de corredor `EXC` (solo `exc`) y `PROY` (`proy` + `relleno_ref`), con límites independientes, coincidentes con los respectivos bordes de cada superficie, no necesariamente con los límites de todo el corredor. Revisar triángulos, secciones y discontinuidades. PROY es una envolvente matemática para cubicación, no la superficie física del paramento. Si se requiere representación física del terreno final, usar sus enlaces por separado sin la diagonal interior.
4. Crear TIN compuestas POST-EXC (TN + EXC) y FINAL (TN + PROY) mediante Paste Surface, conservando el dominio del muro. EXC vs TN da el corte inicial. FINAL vs POST-EXC da el relleno bruto (diferencia positiva) y el corte adicional (diferencia negativa); comprobar que no haya relleno espurio en la primera comparación ni puentes entre regiones. Los extremos longitudinales y transiciones deben evaluarse explícitamente. Si hay corte adicional, el volumen de excavación total es la suma de ambos cortes, sin doble cómputo.
5. Relleno neto = relleno bruto menos la intersección volumétrica de concreto/solado con la envolvente de relleno. `relleno_control.area_solidos_bajo_ref` es un control transversal, no un descuento universal: solo se aplica completo cuando esos sólidos están contenidos en el relleno bruto. Para M01 vale 1.685 m²; método de áreas medias con 35 m de eje da 58.975 m³ como control (sin corrección de curvatura). El sardinel queda fuera. Comprobar por sección o integración espacial y no descontar dos veces. La geometría del corredor debe validarse sobre TN; el ensamblaje aislado no acredita empotramiento, estabilidad temporal ni volumen real.
6. Solo tras validar ambos pilotos generar el lote `uv run civil3d`, importar los restantes y repetir la metodología. No regenerar los otros corredores antes de cerrar estas comprobaciones. Las cotas nuevas incluyen plataforma izquierda, altura de relleno sobre puntera y su ancho efectivo.

### Ejecución headless (1.1.3)

Por defecto se ejecuta `accoreconsole.exe`, con `/product C3D`, el perfil `<<C3D_Metric>>`, `en-US` y la inicialización de `AecBase.dbx` y `AcCoreMgd.dll` recomendada por Autodesk. El complemento se compila sin referencia directa a `AcMgd.dll` y utiliza `ApplicationServices.Core.Application`. El modo `--gui` conserva el lanzador y la compilación gráfica anteriores; `--manual` prepara un script gráfico sin abrir el programa. No hay conmutación automática a la interfaz gráfica si falla el modo headless. Se guardan `launch.json` y `coreconsole.log`, además de `build.log` y `resultado.json`. `--timeout` limita el proceso (300 s por defecto). `--language` cambia el idioma de Core Console.

**Autorización única del repositorio (manual, antes de la primera ejecución):** el complemento sigue compilándose en `output/civil3d/<fecha>/plugin/Muros.Civil3D.dll`, igual que en 1.1.2. Para que el cambio de fecha no vuelva a provocar la alerta de ejecutable sin firma, autorice recursivamente la raíz del proyecto. En PowerShell, situado en la raíz, obtenga la ruta exacta:

```powershell
"$((Get-Location).Path)\..."
```

Ejemplo: `C:\Users\diego\Canotila\muros\...`. En Civil 3D, con el mismo perfil utilizado por `--profile` (`<<C3D_Metric>>` por defecto), ejecute `OPTIONS > Files > Trusted Locations > Add`, introduzca la ruta completa incluyendo `\...` y guarde los cambios. Conserve las rutas existentes. Alternativamente, consulte `TRUSTEDPATHS` desde la línea de comandos y añada la ruta al final de su valor, separada por punto y coma. Autodesk indica que el sufijo `\...` autoriza todas las subcarpetas. Si fuera necesario, añada también la raíz a `Support File Search Path` según la guía de Core Console; NETLOAD utiliza la ruta absoluta de la DLL. No cambie `SECURELOAD`. Reinicie Core Console después de guardar los cambios. Si las opciones están bloqueadas por políticas de la organización, solicite al administrador la autorización.

**Alcance de seguridad:** autorizar toda la raíz del repositorio implica confiar en cualquier ejecutable que se encuentre bajo ella, no solo en el complemento. Hágalo únicamente si controla el contenido y los permisos de esa carpeta; no guarde allí código de procedencia desconocida. El script no modifica el registro ni las variables de seguridad automáticamente; muestra la ruta requerida y, en modo headless, registra los valores efectivos de TRUSTEDPATHS y SECURELOAD antes de NETLOAD. Esta configuración se realiza una sola vez por perfil, no por lote. [Documentación TRUSTEDPATHS](https://help.autodesk.com/cloudhelp/2025/ENU/AutoCAD-Core/files/GUID-2FB4611D-F141-48D5-9B6E-460EB59351AF.htm).

Pruebe `uv run civil3d --wall M01` y luego un caso sin dentellón. Si Core Console falla, revise `coreconsole.log` y `resultado.json` (si existe); `--gui` permite comprobar si el problema es exclusivo de Core Console. Las versiones 1.1.2 (GUI) y 1.1.3 (headless) fueron validadas por el usuario. En 1.2.1 se conserva su lanzador; la nueva geometría y el complemento actualizado requieren prueba nativa. Referencias: [Core Console 2026](https://help.autodesk.com/cloudhelp/2026/ENU/AutoCAD-Core-Console/files/AUTOCAD_CORE_CONSOLE.html) y [autodesk: inicialización Civil 3D](https://www.autodesk.com/support/technical/article/caas/sfdcarticles/sfdcarticles/Accoreconsole-exe-fails-to-recognize-Civil-3D-objects-in-the-R2024-and-R2025-NET-API.html) (2024/2025; adaptación por verificar en 2026).

### Compatibilidad .NET (1.1.1)

Civil 3D 2026.2.2 y AutoCAD 2026.1.2 migraron a .NET 10. El complemento usa `net10.0-windows` por defecto; requiere SDK .NET 10. Para una instalación anterior de Civil 3D 2026 que aún usa .NET 8, indique `--framework net8.0-windows`. No mezcle DLL de diferentes actualizaciones de Autodesk. `AecBaseMgd.dll` se busca primero en ACA, raíz y C3D; puede indicarse explícitamente con `--aec-base` si es necesario. Los errores del compilador se imprimen sin duplicados y el registro completo permanece en build.log.

[Compatibilidad de AutoCAD](https://help.autodesk.com/cloudhelp/2026/ENU/AutoCAD-Customization/files/GUID-A6C680F2-DE2E-418A-A182-E4884073338A.htm) · [Compatibilidad de Civil 3D](https://help.autodesk.com/cloudhelp/2026/ENU/Civil3D-DevGuide/files/GUID-A31588E9-2A5F-4BF1-878D-DBE2564E2A99.htm).


## Exportación masiva de movimiento de tierras (v1.3.7)

El comando es independiente de `civil3d`: **no crea ensamblajes, no modifica offsets, no reconstruye corredores y no recalcula materiales**. Exporta los resultados de cantidades de la versión guardada del DWG mediante `SampleLineGroup.ReportQuantities`, la misma API de reportes XML de Civil 3D. Desde v1.3.3, Python lee directamente `AeccEarthworkXML/Alignment/CrossSects/CrossSect` mediante `xml.etree.ElementTree`. Los atributos nativos contienen áreas, volúmenes y acumulados: no se reintegran áreas ni se ejecutan XSL, HTML o PowerShell. Los CSV conservan la precisión numérica nativa de áreas y volúmenes. Desde v1.3.4, solo la columna Station se exporta en formato 0+000.000, redondeada al milímetro (mitades hacia arriba); las validaciones y los XML conservan la progresiva original. No se requieren dependencias adicionales.

### Uso

Guarde el DWG que desea metrar. La preparación y actualización del modelo son responsabilidad del usuario, no del exportador. Si está abierto, el comando lee solamente la versión guardada en disco. El dibujo debe ser autónomo, como el `model.dwg` del proyecto; si utiliza referencias externas o data shortcuts con rutas relativas, compruebe que resuelvan en la copia temporal antes de aceptar resultados.

```powershell
uv sync
uv run movimiento-tierras --group "Sector norte"
uv run movimiento-tierras
```

Si se omite la ruta, se abre el selector de archivos de Tkinter (`askopenfilename`) filtrado por `*.dwg`. Seleccione el dibujo y pulse Abrir. Si cancela, el comando termina sin crear resultados ni iniciar Civil 3D. La ventana solo sirve para seleccionar el archivo; la exportación sigue siendo headless por defecto. No requiere dependencias adicionales si Python incluye Tcl/Tk. Si Tkinter no está disponible o se ejecuta sin escritorio, indique la ruta explícitamente, por ejemplo `uv run movimiento-tierras "C:\ruta\model.dwg"`. Esta forma se conserva para automatización.

La exportación recorre todos los alineamientos y Sample Line Groups del dibujo, sin imponer nombres, cantidades de muros, número de regiones ni correspondencia nominal con corredores. `--group "Sector norte"` selecciona un grupo por su nombre real (`--wall` es un alias compatible); `--alignment "Eje principal"` limita a un alineamiento. Ambos filtros pueden combinarse. No se requiere `resumen_DE.csv` ni un corredor para calcular reportes basados en superficies independientes.

El contrato de exportación conserva dos listas exclusivas por grupo, con un único material `Cut` y otro `Fill` respectivamente. Los grupos sin materiales de tierras se enumeran como omitidos; si se seleccionan explícitamente mediante `--group`, se exige que estén configurados. Las listas incompletas, duplicadas, mixtas o de tipo `Earthwork` combinado generan error: no se intenta adivinar qué cantidades corresponden al formato de dos CSV. Los nombres de listas son libres. Los grupos homónimos en diferentes alineamientos se distinguen en el CSV mediante `alineamiento / grupo`; cuando el nombre es único se conserva literalmente. Cada grupo mantiene sus acumulados y progresivas locales. Se comprueba la cobertura contra el inventario de grupos detectados y las progresivas de sus XML, no contra una lista fija de muros. No se consulta el estado de reconstrucción de los corredores ni se bloquea la exportación por eventos geométricos del registro. Se exportan los resultados que entregue la API nativa; no se certifica que el modelo esté actualizado. No se exige que las Sample Lines cubran toda una región: un grupo puede abarcar un tramo parcial, varias regiones o solo superficies. Un grupo inexistente o sin listas no puede inferirse automáticamente; revise los grupos detectados y omitidos en `resumen.json`.

### Archivos de salida

Cada ejecución crea un directorio único:

```text
output/movimiento-tierras/<fecha>/
    corte.csv
    relleno.csv
    resumen.json
    metrado.json
    resultado.json
    reportes/           # XML nativos, dos por grupo
    build.log
    coreconsole.log     # modo headless
    launch.json
    exportar.scr
    plugin/
```

Los CSV tienen encabezados idénticos a A:K de `Metrado_Corte` y `Metrado_Relleno`:

`Muro`, `Station`, `Cut Area (Sq.m.)`, `Cut Volume (Cu.m.)`, `Reusable Volume (Cu.m.)`, `Fill Area (Sq.m.)`, `Fill Volume (Cu.m.)`, `Cum. Cut Vol. (Cu.m.)`, `Cum. Reusable Vol. (Cu.m.)`, `Cum. Fill Vol. (Cu.m.)`, `Cum. Net Vol. (Cu.m.)`.

En Excel, importe mediante **Datos → Desde texto/CSV**, codificación UTF-8, delimitador coma, configuración regional Inglés (Estados Unidos) para números con punto decimal y tipo texto para `Muro` y `Station`. Mantenga la progresiva como texto en formato `0+000.000`: solo esa columna se redondea a tres decimales. Los XML, áreas y volúmenes conservan la precisión nativa. Copie las filas de datos sin encabezados en las columnas A:K de las tablas existentes, reemplazando los registros anteriores (no anexarlos si son los mismos muros). Amplíe o reduzca las tablas para que coincida el número de filas. No sobrescriba las fórmulas de L:O en `Metrado_Relleno`. El relleno exportado es **bruto**, el descuento geométrico del muro y el solado sigue siendo responsabilidad de Excel; no se aplica dos veces. `resumen.json` registra los acumulados finales por grupo y las advertencias.

### Configuración y diagnóstico

Se reutilizan el SDK .NET, `accoreconsole.exe`, las rutas de Autodesk y el `TRUSTEDPATHS` recursivo de la raíz del repositorio ya autorizado para `uv run civil3d`. No se cambia SECURELOAD ni el registro. El DWG original nunca se abre para escritura: se utiliza una copia temporal `trabajo.dwg`, se comprueba el hash SHA-256 antes/después y no se guarda el dibujo desde el complemento. La copia se elimina después del éxito headless; ante fallos se conserva para diagnóstico. No se publica otro DWG ni se reconstruye, guarda o modifica el modelo. La opción `--actualizar-modelo` se eliminó en v1.3.7. Revise la geometría y las referencias externas como parte de su flujo manual.

- `--group "Sector norte"`: un grupo por nombre exacto (`--wall` es alias).
- `--alignment "Eje principal"`: filtrar un alineamiento.
- `--timeout 900`: modificar el límite de ejecución nativa (600 s por defecto).
- `--from-reports "output/movimiento-tierras/<fecha>"`: recuperar una ejecución anterior que ya contiene `resultado.json` y los XML nativos. No inicia Civil 3D, ni abre el selector ni requiere XSL. Publica los CSV en esa carpeta; no sobrescribe CSV existentes. No combine con DWG, filtros o `--gui`. La opción `--stylesheet` ya no se necesita ni se admite.
- `--gui`: alternativa gráfica de diagnóstico si la API de reportes no funciona en Core Console. Se abre la copia temporal; al terminar, ciérrela sin guardar y elimine esa copia manualmente.
- `--acad-dir`, `--framework`, `--aec-base`, `--profile`, `--language`: mismos criterios de instalación que `civil3d`.

El exportador valida la estructura XML nativa, unidades métricas, grupo, alineamiento, tipo de material, atributos requeridos, todas las Sample Lines, progresivas crecientes y coincidentes, acumulados coherentes con tolerancia de 0.000001 m³ y valores nulos en las columnas del tipo contrario. Rechaza ecuaciones de estación no equivalentes a las progresivas del manifiesto. Una lista con volumen total cero o Curve Tolerance activada se advierte, no se reemplaza ni corrige automáticamente. Las dos tablas se publican solo cuando se validan todas las listas detectadas. Para replicar el método de áreas medias en Excel, desactive Curve Tolerance en las listas que deban usar la distancia sobre el eje, antes de regenerar los reportes; el exportador no altera ese ajuste. Compruebe en consola y en el inventario de `resumen.json` que estén todos los grupos previstos. La cobertura automática se refiere a los grupos detectados, no a elementos que aún no existan en el dibujo. Si falla la exportación, revise `resultado.json`, `coreconsole.log`, `build.log` y los XML conservados en `reportes/`. No copie resultados parciales.

No se modifica `Commands.cs`, `civil3d.py`, la plantilla ni los criterios de diseño. Se agrega `MovimientoTierras.cs` al proyecto .NET existente mediante la inclusión automática de fuentes del SDK. La implementación y el parser se prueban sin Autodesk con `uv run python -m unittest discover -s tests`; la extracción XML nativa del complemento se verificó con los 18 reportes reales suministrados por el usuario en v1.3.2. El parser de v1.3.3 se contrastó con los 18 HTML de esa ejecución (2,952 valores numéricos coincidentes a dos decimales). En v1.3.7 se eliminan la reconstrucción opcional, la inspección de corredores y el rechazo por eventos geométricos. La compilación y ejecución nativa de esta versión están pendientes de prueba en Windows. Si falla solo el motor headless, pruebe `--gui`. No se ha validado el DWG nativo en Linux.

API: [SampleLineGroup.ReportQuantities](https://help.autodesk.com/cloudhelp/2026/ENU/Civil3D-API/files/html/81397807-61c6-932c-e86a-a29bd962f190.htm), [QTOMaterialList](https://help.autodesk.com/cloudhelp/2026/ENU/Civil3D-API/files/html/2938e64a-8db2-4a53-3732-185e9125bb69.htm), [QuantityType](https://help.autodesk.com/cloudhelp/2026/ENU/Civil3D-API/files/html/982b3b4e-6cf4-7cb8-9bd3-c5d3bc0f8c4e.htm).

## Memorias de cálculo (v1.5.1)

```powershell
uv sync
uv run memorias
uv run memorias --muro M01
uv run memorias --archivo "C:\ruta\M01.mcdx"
uv run memorias --plantillas "C:\ruta\Plantillas" --salida "C:\ruta\Memorias"
uv run memorias --demo
```

El lote completo regenera y recalcula los `.mcdx` de `output/mathcad/` desde la plantilla maestra y los parámetros vigentes; luego publica un HTML autocontenido y un PDF por muro en `output/memorias/`. Las opciones individuales de prueba consumen hojas ya guardadas. La prueba `--demo` usa exclusivamente `templates/mathcad/plantilla.mcdx`, con aviso de no validez constructiva y salida separada `output/memorias_demo/`. Se puede personalizar la identificación del proyecto y la bibliografía mediante `--config ruta.toml`; la configuración predeterminada está en `src/muros/memorias/assets/proyecto.toml`.

### Flujo completo y entregable consolidado

```powershell
uv run memorias
uv run memorias --mathcad
```

`uv run memorias` ejecuta el flujo completo: primero regenera y recalcula las hojas con los parámetros maestros y las dimensiones adoptadas, sin optimizar; valida los resultados mediante el mismo procedimiento de `uv run mathcad`; genera las memorias individuales; imprime los anexos mediante el mismo procedimiento de `uv run mathcad --print`; finalmente intercala cada memoria con su anexo recién impreso y publica `output/memorias/entregable/memoria.pdf` en A4 vertical y orden natural de muros. `--mathcad` se conserva como alias de compatibilidad y no cambia el comportamiento. Los comandos independientes de Mathcad siguen disponibles para diagnóstico o impresión aislada, pero no son necesarios antes de generar el entregable.

Si falla el recálculo, la validación cruzada, la generación o la impresión, no se reemplaza el consolidado anterior. Los PDF individuales permanecen en sus directorios de origen. Los individuales obsoletos de `entregable/` correspondientes a los muros consolidados se retiran tras publicar. Las páginas se centran y escalan proporcionalmente, sin rasterizar ni recortar; no se conservan anotaciones, enlaces ni formularios. Las opciones `--muro`, `--archivo` y `--demo` siguen siendo pruebas de generación sin recálculo ni impresión de anexos; no reemplazan el consolidado completo y no se combinan con el alias `--mathcad`. El lote completo usa los muros definidos en el TOML, incluso con `--plantillas` y `--salida` alternativas; conserva la geometría existente o recurre al CSV del proyecto si falta una hoja.

Si los PDF nativos siguen fallando, guardar manualmente una hoja como PDF en Mathcad y abrirla en Sumatra. PTC documenta problemas de impresión en Prime 12 relacionados con actualizaciones de Windows y fuentes ([incidencia CS477840 y discusión](https://community.ptc.com/mathcad-7/save-as-pdf-or-print-to-pdf-causing-unexpected-error-mathcad-prime-12-175521/index1.html)). No se modifican configuraciones de seguridad de Windows ni de Mathcad automáticamente. Si la impresión manual falla, revisar actualizaciones de PTC/Microsoft y probar una copia de la hoja con otra fuente; si solo falla el comando, conservar el PDF de prueba y el mensaje exacto para diagnóstico.

### Parámetros generales del diseño

La única fuente maestra de entradas de diseño es `config/parametros.toml`: `[generales]` contiene materiales, agua, tránsito, sismo, combinaciones y mínimos de seguridad; `[muros.MXX]` contiene `Hp`, `phi`, `qadm` y `Es`; `[optimizacion]` contiene precios, límites y controles del algoritmo. El archivo se distribuye con `fc_kgf_cm2 = 210.0` conforme al maestro recibido. Cambiarlo allí, no en Python ni en la plantilla. Los coeficientes internos de las formulaciones siguen siendo parte de la metodología, no entradas libres. Cohesiones y `kvE` deben permanecer nulos: el motor actual no implementa su efecto.

Para aplicar nuevos datos sin optimizar, cerrar Mathcad y ejecutar `uv run memorias` (o `uv run mathcad` si solo se necesitan las hojas). Se reconstruyen los MCDX desde la plantilla y se conservan `bp`, `bh`, `bf1`, `bf2`, `t`, `bk`, `dk` de las hojas existentes; si no existe una hoja, se busca una fila única en `output/optimizer/resumen_DE.csv`. No se conserva ninguna edición manual de fórmulas o presentación de las hojas individuales; para eso editar la plantilla maestra. Si el CSV y un MCDX tienen dimensiones diferentes, prevalece el MCDX existente. El CSV no se reescribe y sus factores de seguridad históricos no se usan para validar el diseño actualizado. Las hojas se calculan en un directorio temporal antes de sustituir las originales. Una discrepancia de cálculo cancela la publicación; una restricción incumplida se advierte, no se interpreta como aprobación del diseño. Los modelos SAP2000 leen los MCDX: regenerarlos con `uv run model` y revisar el armado si cambian los datos. El lote completo ejecuta COM y no depende de hojas previamente recalculadas. Las pruebas con `--archivo` o `--muro` en rutas alternativas pueden inspeccionar hojas ya guardadas sin imponer el lote maestro.

### Vista representativa de SAP2000

Exportar manualmente la vista de cada muro a PNG (SAP2000: File > Capture Picture) y guardarla en `output/sap2000/M01.png`, `M02.png`, `M04-A.png`, etc., con el mismo nombre base del MCDX. `uv run memorias` inserta la captura debajo del título y antes del numeral 1, centrada y con altura máxima de 76 mm, sin deformarla. La captura queda incrustada en el HTML y PDF. Si falta o no es legible, se emite un WARNING por muro y se genera la memoria sin captura; no se buscan otros formatos. `--demo` no incorpora capturas. El flujo completo incorpora las capturas vigentes.

### Requisitos adicionales para las memorias

- TeX Live con `latexmk`, `lualatex` y los paquetes `standalone`, `amsmath` y `amsfonts` (`amssymb.sty`). Ambos ejecutables deben estar en `PATH`.
- PyMuPDF 1.26.7, instalado automáticamente mediante `uv sync` (wheel de Windows compatible con CPython 3.14; no requiere un conversor externo). PyMuPDF se ofrece bajo AGPL-3.0 o licencia comercial; revisar sus condiciones si se redistribuye el proyecto.
- No se requieren `dvisvgm`, Ghostscript, `mutool`, Poppler ni MSYS2/UCRT64 para convertir las ecuaciones. Se mantienen los requisitos nativos de WeasyPrint para publicar el PDF final.

```powershell
uv sync
latexmk -v
lualatex --version
kpsewhich standalone.cls
uv run python -c "import pymupdf; print(pymupdf.__version__)"
```

El generador compila las fórmulas con `latexmk -lualatex -norc` (sin configuración personal de latexmk), una página por grupo, en una única ejecución por lote de memorias. PyMuPDF convierte cada página a SVG con glifos vectoriales (`text_as_path=True`), sin fuentes externas, e incrusta las imágenes en el HTML y PDF. Las dos variantes (con y sin dentellón) comparten las imágenes de los grupos comunes en una caché en memoria. Si falla el renderizado común, se interrumpe el lote sin repetir el fallo para cada muro ni sustituir sus memorias anteriores. No se modifica la metodología de cálculo.

### Procedencia y controles

- `src/muros/model/mathcad.py`: lector compartido de definiciones, resultados sincronizados, unidades y matrices de cada `.mcdx`.
- `output/mathcad/<muro>.mcdx`: dimensiones, propiedades de fundación/relleno, parámetros sísmicos, materiales, acciones, combinaciones, verificaciones y expresiones. La memoria recupera las presiones y asentamientos a partir de D/C y capacidades; el cortante del dentellón se recupera de Vu/Vr y Vr. No se altera el cálculo ni se añade diseño de armadura.
- `src/muros/memorias/formulas.py`: síntesis simbólica en LaTeX de las formulaciones generales contrastadas con M01. Los datos numéricos de diseño siguen procediendo de cada documento. Si se modifica la metodología de cálculo, revisar también esta síntesis.
- `src/muros/memorias/assets/proyecto.toml`: identificación heredada del generador anterior y referencias bibliográficas verificadas en fuentes oficiales (enlaces en la configuración). AASHTO LRFD, 10.ª ed., 2024. La referencia bibliográfica no implica una auditoría normativa ni una conversión de unidades de cálculo.
- `src/muros/memorias/assets/seccion.svg`: esquema original proporcionado, no a escala ni representativo de la condición hidráulica particular.
- `templates/distribucion_acero.xlsx` no se usa para esta memoria de comprobaciones geotécnicas y de cortante; no se confunde el diámetro considerado en la comprobación con el armado final. No se requiere `metrado.xlsx` ni se lee el EMS. La referencia general al estudio de suelos no incorpora datos adicionales ni implica un contraste documental. Se probó con el M01 suministrado.

El generador rechaza resultados ausentes/no sincronizados, cachés idénticas entre muros seleccionados o respecto del maestro si las expresiones o referencias difieren, inconsistencias geométricas básicas y parámetros fuera de dominio. Si expresiones y caché coinciden con el maestro, permite generar con aviso de verificar identificación. Se contrastan además presiones, asentamientos, estados de estabilidad y relaciones de cortante. Estos controles no sustituyen el recálculo ni la revisión de ingeniería. Si hay un error, la salida previa de ese muro puede permanecer: revisar los mensajes y el código de salida. Los HTML incorporan CSS e imagen, y no requieren rutas relativas ni conexión. En Windows, WeasyPrint requiere sus bibliotecas nativas (Pango; instalar según la documentación de WeasyPrint si falla la importación). No se distribuyen archivos de fuentes tipográficas; se usan las fuentes del sistema.
