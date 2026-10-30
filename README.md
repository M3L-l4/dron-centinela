# Dron Centinela

Sistema de monitoreo aéreo preventivo del cultivo de tomate en casa sombra (Pampa Concordia, Arica), basado en el dron DJI Mavic 3 Multispectral. Proyecto IV, Universidad de Tarapacá, 2026.

**Integrantes:** Melisa Huanca y Katalina Oviedo.

## Tecnologías

Python, Django, PostgreSQL, Bootstrap y Chart.js.

## Instalación (Windows)

1. Instalar Python 3.13 desde python.org. En el instalador, marcar la casilla "Add python.exe to PATH".
2. Clonar este repositorio con GitHub Desktop y abrir la carpeta en Visual Studio Code.
3. Abrir una terminal en la carpeta del proyecto y ejecutar, en orden:

```
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

4. Abrir http://127.0.0.1:8000 en el navegador.

Si PowerShell bloquea la activación del entorno virtual, ejecutar una vez
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` y repetir el paso.

## Notas

- La carpeta `.venv` y la base de datos `db.sqlite3` no se suben al repositorio.
- Las fotografías del dron no se suben al repositorio; se comparten por Google Drive.
