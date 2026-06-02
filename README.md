# Job Link to Excel

Extrae datos de publicaciones de empleo y los guarda en Excel.

## Requisitos
- Python 3.10+

## Instalación
```powershell
pip install -r requirements.txt
```

## Ejecutar
```powershell
python app.py
```

## Funcionalidades

### Extracción
- Pega uno o varios links de publicaciones.
- Extrae título, empresa, salario, remoto, tipo, ubicación, descripción.
- Soporta LinkedIn, Indeed y otros sitios con datos estructurados (JSON-LD, meta tags).
- **Reintentos** ante fallos de red.
- **Caché local** para no re-descargar páginas ya visitadas.
- **Rate limiting** configurable entre peticiones.

### Interfaz
- **Progreso**: barra de progreso al procesar múltiples URLs.
- **Lote**: pega varias URLs (una por línea o en el mismo texto).
- **Vista previa y edición**: revisa y edita los datos antes de guardar.
- **Historial**: URLs usadas recientemente para reutilizar.
- **Tema**: claro, oscuro o seguir el sistema.

### Excel
- Crea el archivo si no existe.
- **Backup automático** en `.backups/` antes de modificar.
- **Detección de duplicados**: no agrega la misma URL dos veces.
- **Exportar a CSV**: guarda el Excel actual como CSV.

## Configuración

Edita `config.yaml` para ajustar:
- Tiempo de espera y reintentos.
- Caché (activar/desactivar, TTL en horas).
- Tamaño del historial.
- Columnas del Excel (si necesitas otra estructura).

## Estructura de columnas por defecto
`CV, #, Opt, Applied Website, Status, Found, Applied Date, CV, Job Description, Job Summary, Responsibilities, Requirements, Final Company, Pay/Salary Range, Remote, Type, Location, Contact, Job Post, Benefits, User, Password, Expected Salary`

**Nota:** Si ya tienes un Excel con la estructura anterior, crea uno nuevo o añade manualmente las columnas Job Summary, Responsibilities y Requirements (después de Job Description).

## Tests
```powershell
pip install pytest
python -m pytest tests/ -v
```

## Estructura del proyecto
```
├── app.py           # App principal (CustomTkinter)
├── config.yaml      # Configuración
├── src/
│   ├── config.py    # Carga de configuración
│   ├── utils.py     # Utilidades (URL, texto)
│   ├── extractors.py # Extracción de datos
│   ├── excel_utils.py # Excel, backup, CSV
│   ├── cache.py     # Caché local
│   └── history.py   # Historial de URLs
└── tests/
```

## Nota
La extracción depende de cada sitio. En páginas con contenido dinámico o bloqueos, la información puede salir incompleta.
