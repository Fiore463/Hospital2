# Manual técnico – Expedientes Digitales del Personal

Hospital de Diagnóstico · Fundamentos de Programación

Este manual describe cómo está construida la aplicación, cómo se instala, cómo se configura y cómo se mantiene. Para el uso diario del sistema, ver `Manual_usuario.md`.

---

## 1. Arquitectura

| Capa | Tecnología | Archivo |
|---|---|---|
| Servidor web | Flask (Python) | `app.py` |
| Base de datos | MySQL / MariaDB (XAMPP en local, TiDB en producción) | `crear_bd.sql`, `migracion_*.sql` |
| Plantillas | Jinja2 con `base.html` como plantilla madre | `templates/` |
| Estilos | CSS con variables (`--azul`, `--ambar`, etc.) | `static/style.css` |
| Inicio de sesión | Usuario y contraseña, y Microsoft (MSAL) | `app.py` (`/login`, `/login/microsoft`, `/callback`) |

Los archivos de los expedientes (PDF, Word, imágenes) se guardan como `LONGBLOB` dentro de la base de datos. Cada subida crea una nueva fila en `archivos` (o `solicitudes`, si es un cambio pendiente) con un número de versión.

---

## 2. Instalación

### 2.1 Requisitos

- Python 3.10 o superior.
- XAMPP con MySQL activo (o cualquier servidor MySQL 8 / TiDB).
- Dependencias de `requirements.txt`: `flask`, `mysql-connector-python`, `msal`, `gunicorn`.

### 2.2 Base de datos

1. Crear la base y sus tablas base con `crear_bd.sql`. Este archivo usa `DROP TABLE` en las tablas de expedientes: **no lo ejecutes sobre una base con datos reales**.
2. Aplicar las migraciones en orden, una sola vez cada una:
   - `migracion_portal.sql`: agrega `usuarios.empleado_id`.
   - `migracion_roles_solicitudes.sql`: cambia `usuarios.rol` a `VARCHAR(20)`, y crea `solicitudes_acceso` y `solicitudes`.
3. Las cuentas de usuario se insertan con un hash de contraseña. **Los hashes no van al repositorio**, porque el repositorio es público.

### 2.3 Variables de entorno

La conexión a la base y Microsoft se configuran con variables de entorno. No se escriben en el código.

| Variable | Valor por defecto | Uso |
|---|---|---|
| `DB_HOST` | `localhost` | Servidor MySQL |
| `DB_PORT` | `3306` | Puerto MySQL |
| `DB_USER` | `root` | Usuario MySQL |
| `DB_PASSWORD` | vacío | Contraseña MySQL |
| `DB_NAME` | `hospital` | Nombre de la base |
| `MS_CLIENT_ID` | (obligatorio para Microsoft) | ID de aplicación en Azure |
| `MS_CLIENT_SECRET` | (obligatorio para Microsoft) | Secreto de cliente en Azure |
| `MS_TENANT_ID` | (obligatorio para Microsoft) | Tenant de Azure |
| `MS_REDIRECT_URI` | `http://localhost:5000/callback` | Debe coincidir con la URI registrada en Azure |

Si `MS_CLIENT_ID` no está definido, el botón de Microsoft devuelve el error `AADSTS900144`. El inicio de sesión con usuario y contraseña sigue funcionando.

### 2.4 Ejecución

```
pip install -r requirements.txt
python app.py
```

La aplicación escucha en `http://127.0.0.1:5000`. En producción se ejecuta con `gunicorn app:app`.

---

## 3. Roles y control de acceso

Los roles están en `usuarios.rol` y en `ROLES_VALIDOS` de `app.py`.

| Rol | Puede | No puede |
|---|---|---|
| `visor` | Consultar expedientes, vencimientos y documentos | Modificar nada |
| `editor` | Todo: registrar, subir, aprobar solicitudes, administrar cuentas, ver la bitácora | — |
| `profesional` | Ver su propio expediente, pedir cambios de documentos y de datos | Ver a otros colaboradores (responde 403) |

Mecanismos:

- `app.before_request` (`portal_obligatorio`) exige sesión en todas las rutas, excepto las de `RUTAS_PUBLICAS`.
- `control_profesional(ruta)` deja pasar al profesional solo a sus propias rutas. `documento_es_mio()` y `archivo_es_mio()` consultan la base para confirmar que el documento o archivo pertenece a su expediente.
- Los decoradores `@solo_editor` y `@solo_profesional` protegen las vistas por rol.

---

## 4. Flujo de solicitudes

Un profesional no modifica expedientes directamente. Crea una solicitud y un editor la aprueba o rechaza.

1. **Cambio de documento** (`/documentos/<id>/solicitar`): el profesional sube un archivo nuevo. Se guarda en `solicitudes` con `tipo = 'documento'`, `estado = 'Pendiente'`.
2. **Cambio de datos** (`/datos/solicitar`): el profesional envía los datos nuevos como JSON en `solicitudes.datos_nuevos`.
3. **Aprobación** (`/solicitudes/<id>/aprobar`, solo editor): para documentos, se crea la versión en `archivos` y se marca el documento como Completo. Para datos, se actualiza `empleados`.
4. **Rechazo** (`/solicitudes/<id>/rechazar`): guarda el motivo en `solicitudes.respuesta`.

Las solicitudes de **acceso** nuevas entran por `/acceso/solicitar` (público) y quedan en `solicitudes_acceso`. Un editor las revisa en `/solicitudes-acceso`, y puede crear la cuenta desde `/cuentas/nueva?solicitud=<id>`.

---

## 5. Reglas de archivos

- Extensiones: `.pdf`, `.doc`, `.docx`. El Título acepta además `.png`, `.jpg` y `.jpeg`.
- Tamaño máximo: 500 KB (`TAMANO_MAXIMO`). Está por debajo de `max_allowed_packet` (1 MB en XAMPP).
- Las imágenes se validan por firma real del archivo (`\x89PNG` o `\xff\xd8`), no solo por extensión.
- Vencimiento obligatorio para los documentos de `DOCUMENTOS_CON_VENCIMIENTO` (por ahora, el DUI).

---

## 6. Bitácora

Las acciones importantes se registran con `registrar(accion, detalle)` en la tabla `bitacora`. La vista `/bitacora` es solo para editores.

---

## 7. Dashboard y vencimientos

- `resumen()` calcula los avisos: documentos vencidos y documentos que vencen en 30 días, además de las solicitudes y accesos pendientes.
- `vencimientos()` lista las versiones vigentes con `fecha_vencimiento <= CURDATE() + 30 días`, con los días restantes y el estado (Vencido o Por vencer).

---

## 8. Despliegue (pendiente)

Para publicar la aplicación en internet:

1. Crear la base en TiDB y aplicar `crear_bd.sql` (una sola vez), `migracion_portal.sql` y `migracion_roles_solicitudes.sql`.
2. Definir en el servicio de hosting (por ejemplo Render) las variables `DB_*` y `MS_*`. `MS_REDIRECT_URI` debe ser `https://<dominio>/callback`.
3. Registrar la misma URI en Azure, en *Authentication → Redirect URIs*.
4. Comando de arranque: `gunicorn app:app`.

Nunca subir al repositorio archivos con contraseñas, secretos o hashes.

---

## 9. Mantenimiento

- Cambios de esquema: solo `ALTER TABLE ... ADD` o `CREATE TABLE IF NOT EXISTS`. Nunca `DROP` sobre datos reales.
- Antes de cualquier migración, exportar la base desde phpMyAdmin (Exportar).
- Para añadir un documento a un perfil, insertar en `checklist` y crear las filas faltantes en `documentos` para los empleados de ese perfil.
