# Muros

Herramienta para la optimización geométrica, verificación geotécnica y modelado estructural de muros de contención de concreto armado en voladizo, con pantalla rectangular o trapezoidal, zapata y dentellón opcional. Integra Python, Mathcad Prime, SAP2000 y Revit.

## Requisitos e instalación

- Windows, Python 3.13 o superior y [uv](https://docs.astral.sh/uv/).
- Mathcad Prime 12 para el recálculo mediante COM.
- SAP2000 v26 para importar, analizar y diseñar los modelos S2K.
- Revit 2026 con Dynamo y motor CPython3 para el modelado de concreto y armaduras.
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
│   │   ├── revit_run.py      # Apertura de la plantilla RVT
│   │   └── model/             # Generación y validación de modelos S2K
│   └── revit/
│       ├── datos.py          # Lectura y validación de Excel y Mathcad
│       ├── generador.py      # Motor de modelado Revit
│       └── generador.dyn     # Grafo Dynamo (CPython3)
├── templates/
│   ├── mathcad/plantilla.mcdx
│   ├── sap2000/M01/M01.s2k   # Referencia de modelado
│   ├── revit/plantilla.rvt   # Maestro sin bastones
│   └── distribucion_acero.xlsx
└── output/                   # Resultados locales; excluidos de Git
    ├── optimizer/
    ├── mathcad/
    ├── s2k/
    └── revit/
        ├── _launcher/           # Grafos temporales, puente y resultado del lanzamiento
        ├── Muros_Pruebas_.../     # JSON por muro y resumen
        └── Muros_Generados_.../   # RVT y JSON por muro; resumen en raíz del lote
```

## Comandos y flujo de trabajo

| Comando | Descripción |
|---|---|
| `uv run optimize` | Optimiza un muro individual según los parámetros de `optimizer.py`. |
| `uv run batch-optimize` | Optimiza los muros de `batch.py` y genera las hojas MCDX. |
| `uv run mathcad` | Recalcula y guarda las hojas, y contrasta sus factores de seguridad con Python. |
| `uv run model` | Genera y verifica los modelos S2K a partir de las hojas Mathcad recalculadas. |
| `uv run revit` | Abre la plantilla RVT mediante Windows. |

### 1. Optimización y verificación geotécnica

Configurar los parámetros generales, límites geométricos, materiales, acciones, hipótesis geotécnicas y criterios de estabilidad en `src/muros/optimizer.py`. Para un lote, editar la lista `muros` en `src/muros/batch.py` (nombre, altura, fricción, capacidad admisible y módulo de elasticidad del suelo). No existe un límite fijo de muros.

El optimizador utiliza evolución diferencial con variables discretizadas, múltiples semillas y restricciones de estabilidad y resistencia. Conserva las alternativas factibles encontradas, ordenadas por el objetivo y el volumen de concreto. El resultado es el mejor candidato encontrado, no una garantía de óptimo global. La función objetivo permite incluir el costo del movimiento de tierras; en la configuración actual esta contribución está desactivada.

```powershell
uv run batch-optimize
uv run mathcad
```

`batch-optimize` modifica las entradas de la plantilla MCDX y genera una hoja por muro factible. `mathcad` ejecuta el recálculo completo mediante COM, guarda las hojas y compara los ocho factores de seguridad con `output/optimizer/resumen_DE.csv`. Resolver cualquier discrepancia antes de generar modelos. Para una prueba acotada se admite `uv run mathcad --limit 1`.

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

Requiere el maestro `templates/revit/plantilla.rvt` guardado, sin bastones, con las familias, conjuntos de armadura, restricciones, vistas y cotas esperados por el generador. El script utiliza identificadores de elementos y vistas de este maestro; otra plantilla requiere adaptar y comprobar esas referencias.

1. Ejecutar `uv run revit` para abrir `templates/revit/plantilla.rvt` en Revit 2026.
2. Abrir `src/revit/generador.dyn` en Dynamo, en modo Manual.
3. Comprobar la entrada predeterminada `"BATCH|apply";` (o cambiarla para desarrollo) y pulsar Run.

| Entrada del nodo | Operación |
|---|---|
| `"M05-A\|test";` | Prueba un muro, revierte los cambios y guarda sus informes JSON. |
| `"M05-A\|apply";` | Genera y guarda un RVT independiente y sus informes JSON. |
| `"BATCH\|test";` | Prueba todos los muros de Excel, con reversión después de cada muro. |
| `"BATCH\|apply";` | Genera y guarda todos los RVT independientes y sus informes. |

La sintaxis es `MURO|test`, `MURO|apply`, `BATCH|test` o `BATCH|apply`. El primer término selecciona un muro o todos los muros (`BATCH`); el segundo determina si se prueba o se guarda. Sustituir M05-A por el nombre de la hoja correspondiente. Los antiguos modos `MURO|batch`, `height` y `delete` ya no se admiten. Tanto para `test` como para `apply`, abrir el maestro guardado; `apply` crea y abre copias temporales internamente, guarda los resultados independientes y conserva el maestro. No abrir ni crear copias `_GEN` manualmente. Se admite un maestro alternativo `_TEST` o `_MASTER` dentro del proyecto.

#### Lanzador desde terminal

```powershell
uv run revit
```

Abre `templates/revit/plantilla.rvt` mediante la asociación de archivos de Windows (`os.startfile`). No requiere complementos, SDK de .NET, journals ni configuración adicional. Windows y Revit determinan si se abre una nueva sesión o se utiliza una existente. El comando no confirma que el documento haya terminado de abrirse.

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

#### Vistas y documentación

En la vista de acero superior de zapata, el View Range queda referido al nivel Zapata: Top = `t + 0.10 m`, Cut Plane = `t - 0.05 m`, Bottom y View Depth = `t - 0.10 m`.

Los recortes rectangulares de elevaciones (incluido el dentellón si existe), plantas de zapata y corte transversal se ajustan con 20 cm horizontales (`CROP_HORIZONTAL_MARGIN_M = 0.20`) y 5 cm verticales (`CROP_VERTICAL_MARGIN_M = 0.05`) en los ejes locales de la vista. Se sustituye el margen inferior especial de 70 cm del corte transversal por 5 cm; con `z = 0` en el fondo de zapata, los límites verticales son `t + Hp + 0.05` y `-dk - 0.05`. El SectionBox del isométrico utiliza 20 cm en X/Y y 5 cm en Z globales, incluye todo el concreto, desactiva el Crop Region 2D heredado y conserva la cámara.

En una sola lámina se conservan inicialmente los centros originales de los viewports. Los títulos se alinean al borde izquierdo sin separación adicional (`TITLE_GAP_M = 0.0`). Las seis vistas de modelo quedan a escala 1:20 (`MODEL_VIEW_SCALE = 20`); no se reduce la escala. La leyenda conserva su escala original. No se alteran la profundidad de corte ni Annotation Crop.

**Distribución de láminas.** Si las envolventes reales de los viewports y títulos se solapan entre sí, invaden la leyenda o exceden la zona útil, el generador crea dos láminas en el mismo RVT:

- `<muro>-01`: acero superior e inferior de zapata apilados a la izquierda; isometría a la derecha.
- `<muro>-02`: elevaciones de acero trasdós e intradós apiladas a la izquierda; corte transversal a la derecha.

La segunda hoja se crea con el mismo cajetín que la lámina maestra. La Legend existente se coloca en ambas hojas con sus coordenadas y tipo originales. Si la composición inicial cabe, se conserva una sola lámina `<muro>`. Se permite contacto entre las envolventes de viewports y títulos sin separación adicional (`SHEET_SPACING_M = 0.0`), no solapes. La zona útil conserva el margen exterior de 15 mm (`SHEET_FRAME_MARGIN_M`) y la envolvente original expandida 20 mm (`SHEET_TEMPLATE_EXPANSION_M`). Puede especificarse mediante `SHEET_USABLE_BOUNDS_M = (xmin, ymin, xmax, ymax)` en metros de papel; no se detectan gráficamente los límites interiores del cajetín.

Las dos columnas se centran con espacios libres equivalentes cuando las dimensiones lo permiten. La columna derecha se ajusta a las envolventes medidas y a la leyenda fija. Si persiste un conflicto a 1:20, se conserva la distribución de dos láminas para revisión manual (`sheet_layout.status = review_fit`). Si falla la API, se revierte la redistribución y se registra el error. No se crean terceras láminas ni se reducen escalas. Verificar los planos visualmente antes de emitirlos.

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

Revisar `review_reasons`, `constraint_issues`, `constraint_diagnostics`, `centerline_issues`, `footing_cover_issues`, `unexpected_lost_dimension_ids`, `new_warnings`, `bastones_created`, `bastones_interferences`, `view_adjustments`, `view_adjustment_issues`, `viewports_before`, `viewports_after`, `viewport_overlaps` y `sheet_layout` (modo, número de hojas, límites útiles, distribución, escalas, desbordamientos y viewports de cada hoja) cuando estén disponibles. Se registran las restricciones por etapas (geometría, acero, regeneración y commit), y se comprueba el recubrimiento de las capas principales de zapata. Los modos de prueba revierten sus cambios; los ID de los bastones creados durante la prueba son transitorios.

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

Versión del paquete: **1.0.0**. Generador Revit: revisión **06.3** (cambios posteriores al release inicial, sin nuevo tag). Las operaciones que dependen de las aplicaciones propietarias deben comprobarse en sus entornos nativos, en particular los ajustes de vistas y el resultado final de las armaduras y sus anclajes. Los parámetros y las hipótesis de cálculo deben adaptarse y verificarse para cada proyecto.
