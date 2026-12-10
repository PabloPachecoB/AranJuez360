"""Pruebas Django con PostgreSQL efímero en Docker LOCAL; nunca usa la base configurada del ERP.

Uso: python scripts/probar_postgres_local.py [etiquetas de pruebas Django]
Requiere Docker local iniciado, imagen postgres:16-alpine y backend/.venv preparado.
"""
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time
import uuid

RAIZ = Path(__file__).resolve().parents[1]
PYTHON = RAIZ / "backend/.venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
NOMBRE = "aranjuez-cuf-test-" + uuid.uuid4().hex[:12]
CONTEXTO = "desktop-linux" if os.name == "nt" else "default"
DOCKER = ["docker", "--context", CONTEXTO]


def docker(*args):
    r = subprocess.run(DOCKER + list(args), capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError("Falló Docker local: " + args[0])
    return r.stdout.strip()


def main():
    endpoint = docker("context", "inspect", CONTEXTO, "--format", "{{.Endpoints.docker.Host}}")
    if not endpoint.startswith(("unix://", "npipe://")):
        raise RuntimeError("Se requiere Docker local; se rechazan contextos TCP/SSH")
    docker("image", "inspect", "postgres:16-alpine", "--format", "{{.Id}}")
    if not PYTHON.is_file():
        raise RuntimeError("Prepara backend/.venv antes de ejecutar las pruebas")
    entorno = os.environ.copy()
    password = secrets.token_urlsafe(32)
    entorno.update(POSTGRES_PASSWORD=password, POSTGRES_USER="cuf_test", POSTGRES_DB="cuf_test")
    creado = False
    try:
        r = subprocess.run(DOCKER + ["run", "--rm", "-d", "--name", NOMBRE,
            "--label", "aranjuez.pruebas=cuf", "--memory", "512m", "--cpus", "1",
            "--tmpfs", "/var/lib/postgresql/data:rw,size=536870912", "-p", "127.0.0.1::5432",
            "-e", "POSTGRES_PASSWORD", "-e", "POSTGRES_USER", "-e", "POSTGRES_DB", "postgres:16-alpine"],
            env=entorno, capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError("No se pudo iniciar PostgreSQL temporal")
        creado = True
        puertos = json.loads(docker("inspect", NOMBRE, "--format", "{{json .NetworkSettings.Ports}}"))
        puerto = puertos["5432/tcp"][0]["HostPort"]
        print("PostgreSQL temporal local iniciado; sin volúmenes ni credenciales de producción.", flush=True)
        for _ in range(30):
            listo = subprocess.run(DOCKER + ["exec", NOMBRE, "pg_isready", "-U", "cuf_test", "-d", "cuf_test"],
                                   capture_output=True)
            if listo.returncode == 0:
                break
            time.sleep(1)
        else:
            raise RuntimeError("PostgreSQL temporal no quedó listo")
        entorno.update(USE_LOCAL_DB="False", DATABASE_URL=f"postgresql://cuf_test:{password}@127.0.0.1:{puerto}/cuf_test",
            DEBUG="True", USAR_HTTPS="False", SECRET_KEY=secrets.token_urlsafe(40), PYTHONIOENCODING="utf-8",
            EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
        with tempfile.TemporaryDirectory(prefix="aranjuez-cuf-pruebas-") as carpeta:
            entorno["SORTEO_COMPROBANTES_DIR"] = carpeta
            programa = """
import os, sys
os.environ['DJANGO_SETTINGS_MODULE'] = 'paseo_erp.settings'
import django
django.setup()
from django.core.management import call_command
from django.test import override_settings
from django.db import connection
if connection.vendor != 'postgresql':
    raise RuntimeError('La prueba requiere PostgreSQL')
with override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'],
                       MEDIA_ROOT=os.environ['SORTEO_COMPROBANTES_DIR'], SORTEO_CORREO_RECEPCION=()):
    call_command('test', *sys.argv[1:], interactive=False)
"""
            etiquetas = sys.argv[1:] or ["sorteo.tests.test_cuf", "sorteo.tests.test_tickets.TicketsConcurrenciaTests"]
            return subprocess.run([str(PYTHON), "-c", programa, *etiquetas], cwd=RAIZ / "backend", env=entorno).returncode
    finally:
        if creado:
            # Nombre propio aleatorio y etiqueta comprobada; nunca selecciona contenedores ajenos.
            etiqueta = docker("inspect", NOMBRE, "--format", '{{index .Config.Labels "aranjuez.pruebas"}}')
            if not NOMBRE.startswith("aranjuez-cuf-test-") or etiqueta != "cuf":
                raise RuntimeError("El recurso no corresponde a estas pruebas; se cancela la limpieza")
            docker("rm", "-f", NOMBRE)
            print("PostgreSQL temporal eliminado.", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
