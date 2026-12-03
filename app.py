# app.py - Expedientes Digitales, Hospital de Diagnóstico (Desafío 2: MySQL)
import io 
import json
import re
import zipfile
import mysql.connector 
from datetime import datetime, date 
from flask import Flask, render_template, request, redirect, send_file, abort, session
import os
import msal
from werkzeug.security import check_password_hash, generate_password_hash
from functools import wraps


app = Flask(__name__)
# En producción define SECRET_KEY. Si falta, se genera una clave aleatoria
# (las sesiones se cierran al reiniciar la app, pero nunca se usa una clave pública).
app.secret_key = os.environ.get("SECRET_KEY") or os.urandom(32)
MS_CLIENT_ID = os.environ.get("MS_CLIENT_ID")
MS_CLIENT_SECRET = os.environ.get("MS_CLIENT_SECRET")
MS_TENANT_ID = os.environ.get("MS_TENANT_ID", "common")
MS_REDIRECT_URI = os.environ.get("MS_REDIRECT_URI", "http://localhost:5000/callback")


# ---- Configuración de archivos (Tarea 3) ---- 
EXTENSIONES_PERMITIDAS = (".pdf", ".doc", ".docx") 
# El documento "Título" también acepta imágenes y se abre en una página con la imagen 
EXTENSIONES_IMAGEN = (".png", ".jpg", ".jpeg") 
DOCUMENTOS_CON_IMAGEN = ("Título",) 
# 500 KB: queda por debajo del max_allowed_packet de 1M que trae XAMPP. 
# Si suben max_allowed_packet a 16M en my.ini, pueden cambiarlo a 5 * 1024 * 1024. 
TAMANO_MAXIMO = 500 * 1024 
# Documentos que exigen fecha de vencimiento (confirmar con la ficha del Socio Formador)
DOCUMENTOS_CON_VENCIMIENTO = ("DUI",) 
def extension_valida(nombre, documento=""):
    # .lower() para que .PDF y .pdf cuenten igual
    permitidas = EXTENSIONES_PERMITIDAS
    if documento in DOCUMENTOS_CON_IMAGEN:
        # El Título acepta también .png y .jpg
        permitidas = EXTENSIONES_PERMITIDAS + EXTENSIONES_IMAGEN
    return nombre.lower().endswith(permitidas)


def es_imagen(nombre):
    return nombre.lower().endswith(EXTENSIONES_IMAGEN)


def estado_version(version, ultima, vencimiento):
    # Decide el estado de una versión de un archivo
    if version != ultima:
        return "Versión anterior"
    elif vencimiento is not None and vencimiento < date.today():
        return "Vencido"
    else:
        return "Vigente"



# ---------------------------------------------------------------
# MARIANA SALAZAR: conexión a MySQL (XAMPP: usuario root, sin contraseña)
# ---------------------------------------------------------------
def conectar():
    opciones = {}
    # TiDB Cloud exige TLS: en producción define DB_SSL=true
    if os.environ.get("DB_SSL", "false").lower() == "true":
        opciones = {"ssl_disabled": False, "ssl_verify_cert": True}
    return mysql.connector.connect(
        host=os.environ.get("DB_HOST", "localhost"),
        user=os.environ.get("DB_USER", "root"),
        password=os.environ.get("DB_PASSWORD", ""),
        database=os.environ.get("DB_NAME", "hospital"),
        port=int(os.environ.get("DB_PORT", "3306")),
        **opciones,
    )


def obtener_perfiles(cursor):
    cursor.execute("SELECT perfil FROM checklist GROUP BY perfil ORDER BY MIN(id)")
    lista = []
    for fila in cursor.fetchall():
        lista.append(fila["perfil"])
    return lista

# ---------------------------------------------------------------
# MARIANA SALAZAR: roles. Solo el rol "editor" puede cambiar datos; un visor recibe 403
# ---------------------------------------------------------------
def solo_editor(f):
    @wraps(f)
    def envoltura(*args, **kwargs):
        if session.get("rol") != "editor":
            abort(403)
        return f(*args, **kwargs)
    return envoltura


@app.errorhandler(mysql.connector.Error)
def error_base_datos(error):
    # Si MySQL está apagado, la página sigue viva y avisa en vez de romperse
    # Registra el motivo real en los logs (sin contraseñas) para diagnosticar
    print(f"[BD] Error de conexión: errno={getattr(error, 'errno', None)} msg={error}", flush=True)
    return render_template("error_bd.html"), 503

# Portal obligatorio: sin sesión, solo se puede ver estas páginas
RUTAS_PUBLICAS = ("/login", "/login/microsoft", "/callback", "/salir", "/manual", "/acceso/solicitar")
ROLES_VALIDOS = ("visor", "editor", "profesional")

@app.before_request
def portal_obligatorio():
    ruta = request.path
    if ruta.startswith("/static/") or ruta in RUTAS_PUBLICAS:
        return None
    if not session.get("correo"):
        return redirect("/login")
    if session.get("rol") == "profesional":
        control_profesional(ruta)
    return None


def control_profesional(ruta):
    # Un profesional solo ve su propio expediente, sus documentos y sus solicitudes
    mi_id = session.get("empleado_id")
    if mi_id is None:
        abort(403)
    if ruta in ("/", "/mi-expediente", "/datos/solicitar"):
        return None
    m = re.match(r"^/empleados/(\d+)(/descargar)?$", ruta)
    if m:
        if int(m.group(1)) == mi_id:
            return None
        abort(403)
    m = re.match(r"^/documentos/(\d+)(/versiones|/solicitar|/imagen)$", ruta)
    if m:
        if documento_es_mio(int(m.group(1))):
            return None
        abort(403)
    m = re.match(r"^/archivos/(descargar|ver)/(\d+)$", ruta)
    if m:
        if archivo_es_mio(int(m.group(2))):
            return None
        abort(403)
    m = re.match(r"^/archivos/(\d+)/solicitar-eliminar$", ruta)
    if m:
        if archivo_es_mio(int(m.group(1))):
            return None
        abort(403)
    abort(403)


def solo_profesional(f):
    @wraps(f)
    def envoltura(*args, **kwargs):
        if session.get("rol") != "profesional":
            abort(403)
        return f(*args, **kwargs)
    return envoltura


def documento_es_mio(doc_id):
    conexion = conectar()
    cursor = conexion.cursor(dictionary=True)
    cursor.execute("SELECT 1 AS ok FROM documentos WHERE id = %s AND empleado_id = %s",
                   (doc_id, session.get("empleado_id")))
    existe = cursor.fetchone() is not None
    cursor.close()
    conexion.close()
    return existe


def archivo_es_mio(archivo_id):
    conexion = conectar()
    cursor = conexion.cursor(dictionary=True)
    cursor.execute("SELECT 1 AS ok FROM archivos a JOIN documentos d ON d.id = a.documento_id "
                   "WHERE a.id = %s AND d.empleado_id = %s", (archivo_id, session.get("empleado_id")))
    existe = cursor.fetchone() is not None
    cursor.close()
    conexion.close()
    return existe


@app.route("/")
def inicio():
    # El profesional no ve el dashboard general: va a su expediente
    if session.get("rol") == "profesional":
        return redirect("/mi-expediente")
    return resumen()



# ---------------------------------------------------------------
# FIORELLA FUNES: registrar empleado (con validación) y eliminar
# ---------------------------------------------------------------
@app.route("/empleados/nuevo", methods=["GET", "POST"])
@solo_editor
def nuevo():
    conexion = conectar()
    cursor = conexion.cursor(dictionary=True)
    perfiles = obtener_perfiles(cursor)
    error = ""
    datos = {"primer_nombre": "", "segundo_nombre": "", "apellidos": "", "dui": "",
             "perfil": "", "fecha_ingreso": "", "correo": ""}

    if request.method == "POST":
        # Parte 2: el nombre llega en tres partes y el DUI es un campo nuevo
        primer = request.form.get("primer_nombre", "").strip()
        segundo = request.form.get("segundo_nombre", "").strip()
        apellidos = request.form.get("apellidos", "").strip()
        dui = request.form.get("dui", "").strip()
        perfil = request.form.get("perfil", "")
        fecha = request.form.get("fecha_ingreso", "").strip()
        correo = request.form.get("correo", "").strip()
        datos = {"primer_nombre": primer, "segundo_nombre": segundo, "apellidos": apellidos, "dui": dui,
                 "perfil": perfil, "fecha_ingreso": fecha, "correo": correo}
        # La columna "nombre" se queda con el nombre completo ya armado (listas y búsquedas la usan)
        nombre = " ".join(p for p in [primer, segundo, apellidos] if p)

        fecha_valida = True
        try:
            datetime.strptime(fecha, "%Y-%m-%d")
        except ValueError:
            fecha_valida = False

        cursor.execute("SELECT id FROM empleados WHERE correo = %s", (correo,))
        correo_repetido = cursor.fetchone() is not None
        # El DUI es UNIQUE en la base: se revisa antes para mostrar un mensaje y no un error de MySQL
        cursor.execute("SELECT id FROM empleados WHERE dui = %s", (dui,))
        dui_repetido = cursor.fetchone() is not None
        if len(primer) < 3:
            error = "El primer nombre debe tener al menos 3 letras."
        elif not apellidos:
            error = "Los apellidos son obligatorios."
        elif len(nombre) > 60:
            error = "El nombre completo no puede pasar de 60 letras."
        elif not re.match(r"^\d{8}-\d$", dui):
            error = "El DUI debe tener el formato 00000000-0."
        elif dui_repetido:
            error = "Ya existe un colaborador con ese DUI."
        elif perfil not in perfiles:
            error = "Elige un perfil de la lista."
        elif not fecha_valida:
            error = "La fecha debe tener el formato AAAA-MM-DD (ejemplo: 2024-05-20)."
        elif "@" not in correo or "." not in correo:
            error = "Escribe un correo válido (ejemplo: nombre@hospital.com)."
        elif correo_repetido:
            error = "Ya existe un colaborador con ese correo."
        else:
            cursor.execute(
                "INSERT INTO empleados (nombre, perfil, fecha_ingreso, correo, primer_nombre, segundo_nombre, apellidos, dui) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                (nombre, perfil, fecha, correo, primer, segundo or None, apellidos, dui))
            emp_id = cursor.lastrowid
            cursor.execute("SELECT documento FROM checklist WHERE perfil = %s", (perfil,))
            for r in cursor.fetchall():
                cursor.execute(
                    "INSERT INTO documentos (empleado_id, documento, estado) VALUES (%s, %s, %s)",
                    (emp_id, r["documento"], "Pendiente"))
            conexion.commit()
            registrar("Registrar colaborador", nombre)
            cursor.close()
            conexion.close()
            return redirect("/empleados")

    # NUEVO: tabla de requisitos
    cursor.execute("SELECT perfil, documento FROM checklist ORDER BY id")
    requisitos = {}
    for r in cursor.fetchall():
        requisitos.setdefault(r["perfil"], []).append(r["documento"])

    cursor.close()
    conexion.close()
    return render_template("nuevo.html", error=error, perfiles=perfiles, datos=datos, requisitos=requisitos)


@app.route("/empleados/eliminar/<int:emp_id>", methods=["POST"])
@solo_editor
def eliminar(emp_id):
    conexion = conectar()
    cursor = conexion.cursor(dictionary=True)

    # Regla nueva: solo se elimina un empleado "vacío":
    # todos sus documentos en Pendiente y sin ningún archivo subido
    cursor.execute("SELECT nombre FROM empleados WHERE id = %s", (emp_id,))
    emp = cursor.fetchone()
    if emp is None:
        cursor.close()
        conexion.close()
        return redirect("/empleados")
    cursor.execute(
        "SELECT d.estado, COUNT(a.id) AS archivos FROM documentos d "
        "LEFT JOIN archivos a ON a.documento_id = d.id "
        "WHERE d.empleado_id = %s GROUP BY d.id, d.estado", (emp_id,))
    docs = cursor.fetchall()
    con_avance = 0
    for d in docs:
        if d["estado"] != "Pendiente" or d["archivos"] > 0:
            con_avance = con_avance + 1
    if con_avance > 0:
        cursor.close()
        conexion.close()
        # El motivo también sale en la ventana "Revisa este dato" (base.html)
        error = "No se puede eliminar a " + emp["nombre"] + ": tiene documentos con avance."
        return render_template("no_eliminar.html", emp=emp, con_avance=con_avance, error=error), 409

    # ON DELETE CASCADE borra solo los documentos del empleado (no quedan huérfanos)
    cursor.execute("DELETE FROM empleados WHERE id = %s", (emp_id,))
    conexion.commit()
    registrar("Eliminar colaborador", emp["nombre"])
    cursor.close()
    conexion.close()
    return redirect("/empleados")


# ---------------------------------------------------------------
# FIORELLA FUNES: subir un archivo (PDF, Word o imagen del Título) con validaciones y versiones
# ---------------------------------------------------------------
@app.route("/documentos/<int:doc_id>/subir", methods=["GET", "POST"])
@solo_editor
def subir(doc_id):
    conexion = conectar()
    cursor = conexion.cursor(dictionary=True)
    cursor.execute(
        "SELECT d.id, d.documento, d.estado, e.nombre FROM documentos d "
        "JOIN empleados e ON e.id = d.empleado_id WHERE d.id = %s", (doc_id,))
    doc = cursor.fetchone()
    if doc is None:
        cursor.close()
        conexion.close()
        abort(404)

    con_imagen = doc["documento"] in DOCUMENTOS_CON_IMAGEN
    error = ""
    if request.method == "POST":
        archivo = request.files.get("archivo")
        vencimiento = request.form.get("fecha_vencimiento", "").strip()
        fecha_venc = None
        contenido = b""

        # 1) Validar el archivo: elegido, extensión, vacío, tamaño y (si es imagen) que sea imagen de verdad
        if archivo is None or archivo.filename == "":
            error = "Elige un archivo para subir."
        elif not extension_valida(archivo.filename, doc["documento"]):
            if con_imagen:
                error = "Solo se permiten archivos .pdf, .doc, .docx, .png o .jpg."
            else:
                error = "Solo se permiten archivos .pdf, .doc o .docx."
        else:
            contenido = archivo.read()
            if len(contenido) == 0:
                error = "El archivo está vacío."
            elif len(contenido) > TAMANO_MAXIMO:
                error = "El archivo supera el tamaño máximo de " + str(TAMANO_MAXIMO // 1024) + " KB."
            elif es_imagen(archivo.filename) and not (contenido.startswith(b"\x89PNG") or
                                                      contenido.startswith(b"\xff\xd8")):
                error = "El archivo no es una imagen válida (PNG o JPG)."

        # 2) Validar la fecha de vencimiento (obligatoria para el DUI)
        if error == "":
            if vencimiento != "":
                try:
                    fecha_venc = datetime.strptime(vencimiento, "%Y-%m-%d").date()
                except ValueError:
                    error = "La fecha de vencimiento debe tener el formato AAAA-MM-DD."
            elif doc["documento"] in DOCUMENTOS_CON_VENCIMIENTO:
                error = "La fecha de vencimiento es obligatoria para este documento."

        # 3) Si todo está bien: calcular la versión siguiente y guardar
        if error == "":
            cursor.execute("SELECT MAX(version) AS ultima FROM archivos WHERE documento_id = %s", (doc_id,))
            ultima = cursor.fetchone()["ultima"]
            if ultima is None:
                nueva = 1
            else:
                nueva = ultima + 1
            cursor.execute(
                "INSERT INTO archivos (documento_id, tipo_documento, nombre_original, version, "
                "fecha_vencimiento, contenido) VALUES (%s, %s, %s, %s, %s, %s)",
                (doc_id, doc["documento"], archivo.filename, nueva, fecha_venc, contenido))
            cursor.execute("UPDATE documentos SET estado = %s WHERE id = %s", ("Completo", doc_id))
            conexion.commit()
            registrar("Subir documento", doc["nombre"] + ": " + doc["documento"] + " (versión " + str(nueva) + ")")
            cursor.close()
            conexion.close()
            if es_imagen(archivo.filename):
                return redirect("/documentos/" + str(doc_id) + "/imagen")
            return redirect("/documentos/" + str(doc_id) + "/versiones")

    cursor.close()
    conexion.close()
    requiere_fecha = doc["documento"] in DOCUMENTOS_CON_VENCIMIENTO
    return render_template("subir.html", doc=doc, error=error, tamano_kb=TAMANO_MAXIMO // 1024,
                           requiere_fecha=requiere_fecha, con_imagen=con_imagen)


# ---------------------------------------------------------------
# FERNANDA POCASANGRE: consultar con JOIN
# ---------------------------------------------------------------
@app.route("/empleados")
def listar():
    # MEJORA INDIVIDUAL: el texto escrito en el buscador (?q=...) filtra por nombre o perfil
    q = request.args.get("q", "").strip()
    # NUEVO: ?perfil=medico muestra solo ese perfil (una tabla más corta)
    perfil = request.args.get("perfil", "").strip()
    conexion = conectar()
    cursor = conexion.cursor(dictionary=True)

    # Si hay perfil, solo salen las columnas de los documentos que ese perfil exige
    if perfil != "":
        cursor.execute("SELECT documento FROM checklist WHERE perfil = %s ORDER BY id", (perfil,))
    else:
        cursor.execute("SELECT documento FROM checklist GROUP BY documento ORDER BY MIN(id)")
    todos = []
    for fila in cursor.fetchall():
        todos.append(fila["documento"])

    # Consulta con JOIN: cada empleado junto con sus documentos
    consulta = ("SELECT e.id, e.nombre, e.perfil, d.id AS doc_id, d.documento, d.estado "
                "FROM empleados e LEFT JOIN documentos d ON d.empleado_id = e.id ")
    if q != "":
        # Ahora también busca por nombre de archivo subido
        consulta = consulta + ("WHERE e.nombre LIKE %s OR e.perfil LIKE %s OR EXISTS "
                               "(SELECT 1 FROM archivos a JOIN documentos d2 ON d2.id = a.documento_id "
                               "WHERE d2.empleado_id = e.id AND a.nombre_original LIKE %s) ")
        patron = "%" + q + "%"
        cursor.execute(consulta + "ORDER BY e.id, d.id", (patron, patron, patron))
    else:
        cursor.execute(consulta + "ORDER BY e.id, d.id")
    registros = cursor.fetchall()
    cursor.close()
    conexion.close()

    # Se agrupan las filas del JOIN por empleado
    empleados = {}
    for r in registros:
        if r["id"] not in empleados:
            empleados[r["id"]] = {"emp": r, "docs": {}}
        if r["documento"] is not None:
            empleados[r["id"]]["docs"][r["documento"]] = r

    filas = []
    for emp_id in empleados:
        info = empleados[emp_id]
                # Si se pidió un perfil, se saltan los empleados de otros perfiles
        if perfil != "" and info["emp"]["perfil"] != perfil:
            continue
        celdas = []
        pendientes = 0
        for nombre_doc in todos:
            if nombre_doc in info["docs"]:
                d = info["docs"][nombre_doc]
                if d["estado"] == "Pendiente":
                    pendientes = pendientes + 1
                celdas.append({"estado": d["estado"], "id": d["doc_id"],
                               "imagen": nombre_doc in DOCUMENTOS_CON_IMAGEN})
            else:
                celdas.append({"estado": "No aplica", "id": None})

        if pendientes == 0:
            expediente = "Completo"
        else:
            expediente = "Incompleto"
        filas.append({"emp": info["emp"], "celdas": celdas, "expediente": expediente})
    return render_template("empleados.html", filas=filas, documentos=todos, q=q, perfil=perfil)



# MARIANA SALAZAR (mejora): página de detalle de un empleado 
# --------------------------------------------------------------
@app.route("/empleados/<int:emp_id>")
def detalle(emp_id):
    conexion = conectar()
    cursor = conexion.cursor(dictionary=True)
    cursor.execute("SELECT * FROM empleados WHERE id = %s", (emp_id,))
    emp = cursor.fetchone()
    if emp is None:
        cursor.close()
        conexion.close()
        return redirect("/empleados")
    # Cada documento con cuántas versiones tiene (sin traer el LONGBLOB)
    cursor.execute(
        "SELECT d.id, d.documento, d.estado, COUNT(a.id) AS versiones, MAX(a.version) AS ultima "
        "FROM documentos d LEFT JOIN archivos a ON a.documento_id = d.id "
        "WHERE d.empleado_id = %s GROUP BY d.id, d.documento, d.estado ORDER BY d.id", (emp_id,))
    docs = cursor.fetchall()
    # Solicitudes del colaborador: las pendientes marcan el documento y el historial se muestra completo
    cursor.execute(
        "SELECT s.id, s.tipo, s.estado, s.respuesta, s.motivo, s.fecha_solicitud, s.archivo_nombre, "
        "s.documento_id, d.documento FROM solicitudes s "
        "LEFT JOIN documentos d ON d.id = s.documento_id "
        "WHERE s.empleado_id = %s ORDER BY s.fecha_solicitud DESC LIMIT 20", (emp_id,))
    historial = cursor.fetchall()
    cursor.close()
    conexion.close()
    # El documento "Título" se abre en la página de imagen; los demás, en la de versiones
    for d in docs:
        d["imagen"] = d["documento"] in DOCUMENTOS_CON_IMAGEN
    doc_pendientes = []
    for h in historial:
        if h["estado"] == "Pendiente" and h["tipo"] == "documento":
            doc_pendientes.append(h["documento_id"])
    return render_template("detalle.html", emp=emp, docs=docs, historial=historial, doc_pendientes=doc_pendientes)


@app.route("/mi-expediente")
@solo_profesional
def mi_expediente():
    return detalle(session.get("empleado_id"))


# ---------------------------------------------------------------
# EXTRA: descargar todo el expediente de un empleado en un solo ZIP
# ---------------------------------------------------------------
def nombre_seguro(texto):
    # Quita caracteres que Windows no acepta en nombres de archivo o carpeta
    return re.sub(r'[\\/:*?"<>|]', "_", str(texto)).strip() or "archivo"


@app.route("/empleados/<int:emp_id>/descargar")
def descargar_expediente(emp_id):
    conexion = conectar()
    cursor = conexion.cursor(dictionary=True)
    cursor.execute("SELECT * FROM empleados WHERE id = %s", (emp_id,))
    emp = cursor.fetchone()
    if emp is None:
        cursor.close()
        conexion.close()
        abort(404)
    cursor.execute("SELECT id, documento, estado FROM documentos WHERE empleado_id = %s ORDER BY id", (emp_id,))
    docs = cursor.fetchall()
    # Aquí sí se trae el contenido (LONGBLOB) porque se va a meter en el ZIP
    cursor.execute(
        "SELECT a.documento_id, a.nombre_original, a.version, a.fecha_vencimiento, a.fecha_subida, a.contenido "
        "FROM archivos a JOIN documentos d ON d.id = a.documento_id "
        "WHERE d.empleado_id = %s ORDER BY a.documento_id, a.version", (emp_id,))
    archivos = cursor.fetchall()
    cursor.close()
    conexion.close()

    # Se arma el ZIP en memoria (io.BytesIO), igual que la descarga de un solo archivo
    memoria = io.BytesIO()
    with zipfile.ZipFile(memoria, "w", zipfile.ZIP_DEFLATED) as zipf:
        resumen = ["EXPEDIENTE DIGITAL - HOSPITAL DE DIAGNÓSTICO", "",
                   "Nombre: " + str(emp["nombre"]),
                   "Perfil: " + str(emp["perfil"]).capitalize(),
                   "Fecha de ingreso: " + str(emp["fecha_ingreso"]),
                   "Correo: " + str(emp["correo"]),
                   "Descargado: " + datetime.now().strftime("%Y-%m-%d %H:%M"), "",
                   "DOCUMENTOS"]
        for d in docs:
            suyos = [a for a in archivos if a["documento_id"] == d["id"]]
            ultima = suyos[-1]["version"] if suyos else 0
            resumen.append("- " + d["documento"] + ": " + d["estado"] + " (" + str(len(suyos)) + (" versión)" if len(suyos) == 1 else " versiones)"))
            for a in suyos:
                # Carpeta por documento; cada versión con su número delante
                ruta = nombre_seguro(d["documento"]) + "/v" + str(a["version"]) + "_" + nombre_seguro(a["nombre_original"])
                zipf.writestr(ruta, a["contenido"])
                estado = estado_version(a["version"], ultima, a["fecha_vencimiento"])
                vence = " · vence " + str(a["fecha_vencimiento"]) if a["fecha_vencimiento"] else ""
                resumen.append("    v" + str(a["version"]) + " " + a["nombre_original"] + " · " + estado + vence)
        zipf.writestr("resumen.txt", "\r\n".join(resumen).encode("utf-8-sig"))
    memoria.seek(0)
    return send_file(memoria, as_attachment=True, mimetype="application/zip",
                     download_name="Expediente_" + nombre_seguro(emp["nombre"]) + ".zip")


# ---------------------------------------------------------------
# MARIANA SALAZAR: tabla del checklist (qué documentos exige cada perfil)
# ---------------------------------------------------------------
@app.route("/checklist")
def ver_checklist():
    conexion = conectar()
    cursor = conexion.cursor(dictionary=True)
    cursor.execute("SELECT perfil, documento FROM checklist ORDER BY id")
    filas = cursor.fetchall()
    cursor.close()
    conexion.close()

    # Se agrupan los documentos por perfil
    perfiles = {}
    for f in filas:
        if f["perfil"] not in perfiles:
            perfiles[f["perfil"]] = []
        perfiles[f["perfil"]].append(f["documento"])
    return render_template("checklist.html", perfiles=perfiles)

# ---------------------------------------------------------------
# FERNANDA POCASANGRE: modificar el estado de un documento (con validación)
# ---------------------------------------------------------------
@app.route("/documentos/editar/<int:doc_id>", methods=["GET", "POST"])
@solo_editor
def editar(doc_id):
    conexion = conectar()
    cursor = conexion.cursor(dictionary=True)
    cursor.execute(
        "SELECT d.id, d.documento, d.estado, e.nombre FROM documentos d "
        "JOIN empleados e ON e.id = d.empleado_id WHERE d.id = %s", (doc_id,))
    doc = cursor.fetchone()
    if doc is None:
        cursor.close()
        conexion.close()
        return redirect("/empleados")

    error = ""
    if request.method == "POST":
        estado = request.form["estado"]
        if estado != "Completo" and estado != "Pendiente":
            error = "Elige un estado: Completo o Pendiente."
        else:
            cursor.execute("UPDATE documentos SET estado = %s WHERE id = %s", (estado, doc_id))
            conexion.commit()
            registrar("Cambiar estado", doc["nombre"] + ": " + doc["documento"] + " a " + estado)
            cursor.close()
            conexion.close()
            return redirect("/empleados")

    cursor.close()
    conexion.close()
    return render_template("editar.html", doc=doc, error=error)


# ---------------------------------------------------------------
# FERNANDA POCASANGRE: listado de versiones (con estado), descarga e imagen del Título
# ---------------------------------------------------------------
@app.route("/documentos/<int:doc_id>/versiones")
def versiones(doc_id):
    conexion = conectar()
    cursor = conexion.cursor(dictionary=True)
    cursor.execute(
        "SELECT d.id, d.documento, e.nombre FROM documentos d "
        "JOIN empleados e ON e.id = d.empleado_id WHERE d.id = %s", (doc_id,))
    doc = cursor.fetchone()
    if doc is None:
        cursor.close()
        conexion.close()
        abort(404)

    # Solo las columnas que se muestran: NUNCA se trae el contenido (LONGBLOB) en un listado
    cursor.execute(
        "SELECT id, nombre_original, version, fecha_vencimiento, fecha_subida "
        "FROM archivos WHERE documento_id = %s ORDER BY version DESC", (doc_id,))
    archivos = cursor.fetchall()
    cursor.close()
    conexion.close()

    ultima = 0
    if len(archivos) > 0:
        ultima = archivos[0]["version"]

    lista = []
    for a in archivos:
        estado = estado_version(a["version"], ultima, a["fecha_vencimiento"])
        if estado == "Vigente":
            clase = "completo"
        elif estado == "Vencido":
            clase = "incompleto"
        else:
            clase = "anterior"
        lista.append({"datos": a, "estado": estado, "clase": clase})
    return render_template("versiones.html", doc=doc, archivos=lista)


@app.route("/archivos/descargar/<int:archivo_id>")
def descargar(archivo_id):
    conexion = conectar()
    cursor = conexion.cursor(dictionary=True)
    cursor.execute("SELECT nombre_original, contenido FROM archivos WHERE id = %s", (archivo_id,))
    fila = cursor.fetchone()
    cursor.close()
    conexion.close()
    if fila is None:
        abort(404)
    return send_file(io.BytesIO(fila["contenido"]), as_attachment=True,
                     download_name=fila["nombre_original"])


@app.route("/archivos/ver/<int:archivo_id>")
def ver_archivo(archivo_id):
    # Muestra una imagen guardada en MySQL directamente en la página (no la descarga)
    conexion = conectar()
    cursor = conexion.cursor(dictionary=True)
    cursor.execute("SELECT nombre_original, contenido FROM archivos WHERE id = %s", (archivo_id,))
    fila = cursor.fetchone()
    cursor.close()
    conexion.close()
    if fila is None or not es_imagen(fila["nombre_original"]):
        abort(404)
    if fila["nombre_original"].lower().endswith(".png"):
        tipo = "image/png"
    else:
        tipo = "image/jpeg"
    return send_file(io.BytesIO(fila["contenido"]), mimetype=tipo)


@app.route("/documentos/<int:doc_id>/imagen")
def imagen(doc_id):
    conexion = conectar()
    cursor = conexion.cursor(dictionary=True)
    cursor.execute(
        "SELECT d.id, d.documento, e.nombre FROM documentos d "
        "JOIN empleados e ON e.id = d.empleado_id WHERE d.id = %s", (doc_id,))
    doc = cursor.fetchone()
    if doc is None:
        cursor.close()
        conexion.close()
        abort(404)
    if doc["documento"] not in DOCUMENTOS_CON_IMAGEN:
        # Solo el Título tiene página de imagen; los demás documentos van a sus versiones
        cursor.close()
        conexion.close()
        return redirect("/documentos/" + str(doc_id) + "/versiones")

    cursor.execute(
        "SELECT id, nombre_original, version, fecha_subida FROM archivos "
        "WHERE documento_id = %s ORDER BY version DESC", (doc_id,))
    archivos = cursor.fetchall()
    cursor.close()
    conexion.close()

    # De todos los archivos del Título, solo las imágenes (la más nueva queda primero)
    imagenes = []
    for a in archivos:
        if es_imagen(a["nombre_original"]):
            imagenes.append(a)
    return render_template("imagen.html", doc=doc, imagenes=imagenes)


# ---------------------------------------------------------------
# ALEJANDRA PALMA: resumen con repetición, decisión y contadores
# ---------------------------------------------------------------
@app.route("/resumen")
def resumen():
    conexion = conectar()
    cursor = conexion.cursor(dictionary=True)
    cursor.execute("SELECT * FROM empleados ORDER BY id")
    empleados = cursor.fetchall()

    completos = 0
    incompletos = 0
    sin_checklist = 0
    docs_vigentes = 0
    docs_vencidos = 0
    docs_sin_archivo = 0
    detalle = []

    for emp in empleados:
        # Última versión de cada documento requerido (sin traer el LONGBLOB)
        cursor.execute(
            # TiDB no admite subconsultas dentro del ON: la última versión sale de una tabla auxiliar
            "SELECT d.documento, a.version, a.fecha_vencimiento FROM documentos d "
            "LEFT JOIN (SELECT documento_id, MAX(version) AS ultima FROM archivos GROUP BY documento_id) m "
            "ON m.documento_id = d.id "
            "LEFT JOIN archivos a ON a.documento_id = d.id AND a.version = m.ultima "
            "WHERE d.empleado_id = %s", (emp["id"],))
        docs = cursor.fetchall()
        total = len(docs)
        vigentes = 0
        vencidos = 0
        sin_archivo = 0

        # Repetición: se recorre cada documento del empleado y se decide su estado
        for d in docs:
            if d["version"] is None:
                sin_archivo = sin_archivo + 1
            elif d["fecha_vencimiento"] is not None and d["fecha_vencimiento"] < date.today():
                vencidos = vencidos + 1
            else:
                vigentes = vigentes + 1

        # Decisión: clasificar el expediente completo
        if total == 0:
            clase = "sinchecklist"
            texto = "Sin documentos requeridos"
            sin_checklist = sin_checklist + 1
        elif vigentes == total:
            clase = "completo"
            texto = "Completo"
            completos = completos + 1
        else:
            clase = "incompleto"
            texto = "Incompleto"
            incompletos = incompletos + 1

        docs_vigentes = docs_vigentes + vigentes
        docs_vencidos = docs_vencidos + vencidos
        docs_sin_archivo = docs_sin_archivo + sin_archivo

        detalle.append({"nombre": emp["nombre"], "perfil": emp["perfil"],
                        "vigentes": vigentes, "vencidos": vencidos,
                        "sin_archivo": sin_archivo, "total": total,
                        "clase": clase, "texto": texto})

    # Avisos: versiones vigentes que ya vencieron o vencen en los próximos 30 días
    cursor.execute(
        "SELECT SUM(a.fecha_vencimiento < CURDATE()) AS vencidos, "
        "SUM(a.fecha_vencimiento >= CURDATE()) AS por_vencer "
        "FROM archivos a JOIN (SELECT documento_id, MAX(version) AS ultima FROM archivos GROUP BY documento_id) m "
        "ON m.documento_id = a.documento_id AND m.ultima = a.version "
        "WHERE a.fecha_vencimiento IS NOT NULL "
        "AND a.fecha_vencimiento <= CURDATE() + INTERVAL 30 DAY")
    fila_avisos = cursor.fetchone()
    avisos_vencidos = int(fila_avisos["vencidos"] or 0)
    avisos_por_vencer = int(fila_avisos["por_vencer"] or 0)
    cursor.execute("SELECT COUNT(*) AS n FROM solicitudes WHERE estado = 'Pendiente'")
    solicitudes_pendientes = int(cursor.fetchone()["n"])
    cursor.execute("SELECT COUNT(*) AS n FROM solicitudes_acceso WHERE estado = 'Pendiente'")
    accesos_pendientes = int(cursor.fetchone()["n"])

    cursor.close()
    conexion.close()
    if len(empleados) > 0:
        porcentaje = round(completos / len(empleados) * 100)
    else:
        porcentaje = 0
    return render_template("resumen.html", detalle=detalle, completos=completos,
                           incompletos=incompletos, sin_checklist=sin_checklist,
                           docs_vigentes=docs_vigentes, docs_vencidos=docs_vencidos,
                           docs_sin_archivo=docs_sin_archivo,
                           total=len(empleados), porcentaje=porcentaje,
                           avisos_vencidos=avisos_vencidos, avisos_por_vencer=avisos_por_vencer,
                           solicitudes_pendientes=solicitudes_pendientes, accesos_pendientes=accesos_pendientes)


# ---------------------------------------------------------------
# ALEJANDRA PALMA: tabla de documentos (todos los documentos de todos los empleados)
# ---------------------------------------------------------------
@app.route("/documentos")
def listar_documentos():
        # NUEVO: ?tipo=Solvencia PNP muestra solo ese documento de todos los empleados
    tipo = request.args.get("tipo", "").strip()
    conexion = conectar()
    cursor = conexion.cursor(dictionary=True)
    cursor.execute(
        "SELECT d.id, d.documento, d.estado, e.id AS emp_id, e.nombre, COUNT(a.id) AS versiones "
        "FROM documentos d JOIN empleados e ON e.id = d.empleado_id "
        "LEFT JOIN archivos a ON a.documento_id = d.id "
        "GROUP BY d.id, d.documento, d.estado, e.id, e.nombre ORDER BY e.nombre, d.id")
    filas = cursor.fetchall()
    cursor.close()
    conexion.close()

    # Repetición: marca cuáles son el Título y cuenta los documentos sin archivo
        
    sin_archivo = 0
    mostrar = []
    for f in filas:
        if tipo == "" or f["documento"] == tipo:
            f["imagen"] = f["documento"] in DOCUMENTOS_CON_IMAGEN
            if f["versiones"] == 0:
                sin_archivo = sin_archivo + 1
            mostrar.append(f)
    return render_template("documentos.html", filas=mostrar, total=len(mostrar), sin_archivo=sin_archivo, tipo=tipo)

# ---------------------------------------------------------------
# MARIANA SALAZAR: bitácora (quién hizo qué y cuándo) y portal de inicio
# ---------------------------------------------------------------
def registrar(accion, detalle):
    # Guarda una fila en la tabla bitacora con el usuario que tiene la sesión abierta
    conn = conectar()
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO bitacora (usuario, accion, detalle) VALUES (%s, %s, %s)",
        (session.get("correo", "desconocido"), accion, detalle),
    )
    conn.commit()
    cursor.close()
    conn.close()


@app.route("/bitacora")
@solo_editor
def ver_bitacora():
    conn = conectar()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT fecha, usuario, accion, detalle FROM bitacora ORDER BY fecha DESC")
    filas = cursor.fetchall()
    cursor.close()
    conn.close()
    return render_template("bitacora.html", filas=filas)


@app.route("/login", methods=["GET", "POST"])
def portal():
    # Si ya hay sesión, no se vuelve a mostrar el portal
    if session.get("correo"):
        return redirect("/")
    error = None
    if request.method == "POST":
        correo = request.form.get("correo", "").strip().lower()
        clave = request.form.get("clave", "")
        conn = conectar()
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            "SELECT nombre, rol, contrasena_hash, empleado_id FROM usuarios WHERE correo = %s",
            (correo,),
        )
        usuario = cursor.fetchone()
        cursor.close()
        conn.close()
        if (usuario and usuario["contrasena_hash"]
                and check_password_hash(usuario["contrasena_hash"], clave)):
            session["correo"] = correo
            session["nombre"] = usuario["nombre"]
            session["rol"] = usuario["rol"]
            session["empleado_id"] = usuario["empleado_id"]
            return redirect("/")
        error = "Correo o contraseña incorrectos."
    return render_template("login.html", error=error)


def construir_msal():
    return msal.ConfidentialClientApplication(
        MS_CLIENT_ID,
        authority=f"https://login.microsoftonline.com/{MS_TENANT_ID}",
        client_credential=MS_CLIENT_SECRET,
    )

@app.route("/login/microsoft")
def login_microsoft():
    url = construir_msal().get_authorization_request_url(
        ["User.Read"], redirect_uri=MS_REDIRECT_URI
    )
    return redirect(url)

@app.route("/callback")
def callback():
    resultado = construir_msal().acquire_token_by_authorization_code(
        request.args["code"], scopes=["User.Read"], redirect_uri=MS_REDIRECT_URI
    )
    claims = resultado.get("id_token_claims", {})
    correo = claims.get("preferred_username", "").lower()
    conn = conectar()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT nombre, rol, empleado_id FROM usuarios WHERE correo = %s", (correo,))
    usuario = cursor.fetchone()
    cursor.close()
    conn.close()
    if not usuario:
        abort(403)
    session["correo"] = correo
    session["nombre"] = usuario["nombre"]
    session["rol"] = usuario["rol"]
    session["empleado_id"] = usuario["empleado_id"]
    return redirect("/")

@app.route("/salir")
def salir():
    session.clear()
    return redirect("/")


@app.route("/manual")
def manual():
    return render_template("manual.html")


@app.route("/vencimientos")
def vencimientos():
    conn = conectar()
    cursor = conn.cursor(dictionary=True)
    # Versión vigente con fecha: vencida (hace cualquier tiempo) o que vence en 30 días o menos
    cursor.execute("""
        SELECT e.nombre, e.perfil, d.documento, a.fecha_vencimiento,
               DATEDIFF(a.fecha_vencimiento, CURDATE()) AS dias
        FROM archivos a
        JOIN documentos d ON d.id = a.documento_id
        JOIN empleados e ON e.id = d.empleado_id
        WHERE a.version = (
            SELECT MAX(version) FROM archivos
            WHERE documento_id = a.documento_id
        )
        AND a.fecha_vencimiento IS NOT NULL
        AND a.fecha_vencimiento <= CURDATE() + INTERVAL 30 DAY
        ORDER BY a.fecha_vencimiento
    """)
    filas = cursor.fetchall()
    cursor.close()
    conn.close()
    return render_template("vencimientos.html", filas=filas)


# ---------------------------------------------------------------
# SOLICITUDES DE ACCESO (guía 8.5): cualquiera pide cuenta desde el portal; el editor la aprueba o rechaza
# ---------------------------------------------------------------
@app.route("/acceso/solicitar", methods=["GET", "POST"])
def solicitar_acceso():
    error = ""
    enviado = False
    datos = {"nombre": "", "correo": "", "profesion": "", "motivo": ""}
    if request.method == "POST":
        datos = {
            "nombre": request.form.get("nombre", "").strip()[:120],
            "correo": request.form.get("correo", "").strip().lower()[:120],
            "profesion": request.form.get("profesion", "").strip()[:80],
            "motivo": request.form.get("motivo", "").strip()[:255],
        }
        if len(datos["nombre"]) < 3:
            error = "Escribe tu nombre completo."
        elif "@" not in datos["correo"] or "." not in datos["correo"]:
            error = "Escribe un correo válido (ejemplo: nombre@hospital.com)."
        elif not datos["motivo"]:
            error = "Explica brevemente por qué necesitas acceso."
        else:
            conexion = conectar()
            cursor = conexion.cursor()
            cursor.execute(
                "INSERT INTO solicitudes_acceso (nombre, correo, profesion, motivo) VALUES (%s, %s, %s, %s)",
                (datos["nombre"], datos["correo"], datos["profesion"] or None, datos["motivo"]))
            conexion.commit()
            cursor.close()
            conexion.close()
            enviado = True
    return render_template("acceso_solicitar.html", error=error, datos=datos, enviado=enviado)


@app.route("/solicitudes-acceso")
@solo_editor
def solicitudes_acceso():
    conexion = conectar()
    cursor = conexion.cursor(dictionary=True)
    cursor.execute("SELECT id, nombre, correo, profesion, motivo, fecha_solicitud FROM solicitudes_acceso "
                   "WHERE estado = 'Pendiente' ORDER BY fecha_solicitud")
    filas = cursor.fetchall()
    cursor.close()
    conexion.close()
    return render_template("solicitudes_acceso.html", filas=filas)


@app.route("/solicitudes-acceso/<int:sol_id>/rechazar", methods=["POST"])
@solo_editor
def rechazar_acceso(sol_id):
    conexion = conectar()
    cursor = conexion.cursor()
    cursor.execute("UPDATE solicitudes_acceso SET estado = 'Rechazada' WHERE id = %s AND estado = 'Pendiente'", (sol_id,))
    conexion.commit()
    cursor.close()
    conexion.close()
    registrar("Rechazar acceso", "Solicitud de acceso " + str(sol_id))
    return redirect("/solicitudes-acceso")


# ---------------------------------------------------------------
# CUENTAS DE USUARIO (guía 8.5): solo el editor crea cuentas
# ---------------------------------------------------------------
@app.route("/cuentas")
@solo_editor
def cuentas():
    conexion = conectar()
    cursor = conexion.cursor(dictionary=True)
    cursor.execute("SELECT u.id, u.correo, u.nombre, u.rol, e.nombre AS colaborador FROM usuarios u "
                   "LEFT JOIN empleados e ON e.id = u.empleado_id ORDER BY u.nombre")
    filas = cursor.fetchall()
    cursor.close()
    conexion.close()
    return render_template("cuentas.html", filas=filas)


@app.route("/cuentas/nueva", methods=["GET", "POST"])
@solo_editor
def cuenta_nueva():
    conexion = conectar()
    cursor = conexion.cursor(dictionary=True)
    cursor.execute("SELECT id, nombre FROM empleados ORDER BY nombre")
    colaboradores = cursor.fetchall()
    solicitud_id = request.values.get("solicitud", type=int)
    datos = {"correo": "", "nombre": "", "rol": "visor", "empleado_id": ""}
    if solicitud_id:
        cursor.execute("SELECT nombre, correo FROM solicitudes_acceso WHERE id = %s AND estado = 'Pendiente'",
                       (solicitud_id,))
        pedido = cursor.fetchone()
        if pedido:
            datos["nombre"] = pedido["nombre"]
            datos["correo"] = pedido["correo"]
    error = ""
    if request.method == "POST":
        datos = {
            "correo": request.form.get("correo", "").strip().lower(),
            "nombre": request.form.get("nombre", "").strip(),
            "rol": request.form.get("rol", ""),
            "empleado_id": request.form.get("empleado_id", "").strip(),
        }
        clave = request.form.get("clave", "")
        emp_id = int(datos["empleado_id"]) if datos["empleado_id"].isdigit() else None
        cursor.execute("SELECT id FROM usuarios WHERE correo = %s", (datos["correo"],))
        if "@" not in datos["correo"] or "." not in datos["correo"]:
            error = "Escribe un correo válido (ejemplo: nombre@hospital.com)."
        elif cursor.fetchone() is not None:
            error = "Ya existe una cuenta con ese correo."
        elif len(datos["nombre"]) < 3:
            error = "El nombre debe tener al menos 3 letras."
        elif datos["rol"] not in ROLES_VALIDOS:
            error = "Elige un rol de la lista."
        elif datos["rol"] == "profesional" and emp_id is None:
            error = "Un profesional debe estar ligado a un colaborador."
        elif datos["rol"] == "profesional" and not any(c["id"] == emp_id for c in colaboradores):
            error = "Ese colaborador no existe."
        elif datos["rol"] == "profesional":
            cursor.execute("SELECT id FROM usuarios WHERE empleado_id = %s", (emp_id,))
            if cursor.fetchone() is not None:
                error = "Ese colaborador ya tiene una cuenta."
        if error == "":
            if datos["rol"] != "profesional":
                emp_id = None
            hash_clave = generate_password_hash(clave) if clave else None
            cursor.execute(
                "INSERT INTO usuarios (correo, nombre, rol, contrasena_hash, empleado_id) VALUES (%s, %s, %s, %s, %s)",
                (datos["correo"], datos["nombre"], datos["rol"], hash_clave, emp_id))
            if solicitud_id:
                cursor.execute("UPDATE solicitudes_acceso SET estado = 'Aprobada' WHERE id = %s", (solicitud_id,))
            conexion.commit()
            cursor.close()
            conexion.close()
            registrar("Crear cuenta", datos["correo"] + " (" + datos["rol"] + ")")
            return redirect("/cuentas")
    cursor.close()
    conexion.close()
    return render_template("cuenta_nueva.html", error=error, datos=datos, colaboradores=colaboradores,
                           roles=ROLES_VALIDOS, solicitud_id=solicitud_id)


# ---------------------------------------------------------------
# SOLICITUDES DE CAMBIO (guía 8.6): el profesional pide, el editor aprueba o rechaza
# ---------------------------------------------------------------
@app.route("/documentos/<int:doc_id>/solicitar", methods=["GET", "POST"])
@solo_profesional
def solicitar_documento(doc_id):
    conexion = conectar()
    cursor = conexion.cursor(dictionary=True)
    cursor.execute(
        "SELECT d.id, d.documento, d.estado, d.empleado_id, e.nombre FROM documentos d "
        "JOIN empleados e ON e.id = d.empleado_id WHERE d.id = %s", (doc_id,))
    doc = cursor.fetchone()
    if doc is None:
        cursor.close()
        conexion.close()
        abort(404)
    con_imagen = doc["documento"] in DOCUMENTOS_CON_IMAGEN
    requiere_fecha = doc["documento"] in DOCUMENTOS_CON_VENCIMIENTO
    error = ""
    if request.method == "POST":
        archivo = request.files.get("archivo")
        vencimiento = request.form.get("fecha_vencimiento", "").strip()
        motivo = request.form.get("motivo", "").strip()[:255]
        fecha_venc = None
        contenido = b""
        if archivo is None or archivo.filename == "":
            error = "Elige un archivo para subir."
        elif not extension_valida(archivo.filename, doc["documento"]):
            error = "Solo se permiten archivos .pdf, .doc o .docx" + (", .png o .jpg." if con_imagen else ".")
        else:
            contenido = archivo.read()
            if len(contenido) == 0:
                error = "El archivo está vacío."
            elif len(contenido) > TAMANO_MAXIMO:
                error = "El archivo supera el tamaño máximo de " + str(TAMANO_MAXIMO // 1024) + " KB."
            elif es_imagen(archivo.filename) and not (contenido.startswith(b"\x89PNG") or
                                                      contenido.startswith(b"\xff\xd8")):
                error = "El archivo no es una imagen válida (PNG o JPG)."
        if error == "":
            if vencimiento != "":
                try:
                    fecha_venc = datetime.strptime(vencimiento, "%Y-%m-%d").date()
                except ValueError:
                    error = "La fecha de vencimiento debe tener el formato AAAA-MM-DD."
            elif requiere_fecha:
                error = "La fecha de vencimiento es obligatoria para este documento."
        if error == "":
            # La colaboradora sube directo: el archivo queda como nueva versión vigente
            cursor.execute("SELECT MAX(version) AS ultima FROM archivos WHERE documento_id = %s", (doc_id,))
            ultima = cursor.fetchone()["ultima"]
            nueva = 1 if ultima is None else ultima + 1
            cursor.execute(
                "INSERT INTO archivos (documento_id, tipo_documento, nombre_original, version, fecha_vencimiento, contenido) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (doc_id, doc["documento"], archivo.filename, nueva, fecha_venc, contenido))
            cursor.execute("UPDATE documentos SET estado = 'Completo' WHERE id = %s", (doc_id,))
            conexion.commit()
            cursor.close()
            conexion.close()
            registrar("Subir documento", doc["nombre"] + ": " + doc["documento"] + " (versión " + str(nueva) + ")")
            return redirect("/mi-expediente")
    cursor.close()
    conexion.close()
    return render_template("solicitar_documento.html", doc=doc, error=error, tamano_kb=TAMANO_MAXIMO // 1024,
                           requiere_fecha=requiere_fecha, con_imagen=con_imagen)


@app.route("/datos/solicitar", methods=["GET", "POST"])
@solo_profesional
def solicitar_datos():
    conexion = conectar()
    cursor = conexion.cursor(dictionary=True)
    cursor.execute("SELECT id, nombre, primer_nombre, segundo_nombre, apellidos, correo FROM empleados WHERE id = %s",
                   (session.get("empleado_id"),))
    emp = cursor.fetchone()
    if emp is None:
        cursor.close()
        conexion.close()
        abort(404)
    datos = {"primer_nombre": emp["primer_nombre"] or "", "segundo_nombre": emp["segundo_nombre"] or "",
             "apellidos": emp["apellidos"] or "", "correo": emp["correo"]}
    error = ""
    if request.method == "POST":
        datos = {
            "primer_nombre": request.form.get("primer_nombre", "").strip()[:50],
            "segundo_nombre": request.form.get("segundo_nombre", "").strip()[:50],
            "apellidos": request.form.get("apellidos", "").strip()[:100],
            "correo": request.form.get("correo", "").strip().lower()[:80],
        }
        motivo = request.form.get("motivo", "").strip()[:255]
        nombre = " ".join(p for p in [datos["primer_nombre"], datos["segundo_nombre"], datos["apellidos"]] if p)
        cursor.execute("SELECT 1 AS ok FROM solicitudes WHERE empleado_id = %s AND tipo = 'datos' AND estado = 'Pendiente'",
                       (emp["id"],))
        if cursor.fetchone() is not None:
            error = "Ya tienes una solicitud de datos pendiente."
        elif len(datos["primer_nombre"]) < 3:
            error = "El primer nombre debe tener al menos 3 letras."
        elif not datos["apellidos"]:
            error = "Los apellidos son obligatorios."
        elif len(nombre) > 60:
            error = "El nombre completo no puede pasar de 60 letras."
        elif "@" not in datos["correo"] or "." not in datos["correo"]:
            error = "Escribe un correo válido (ejemplo: nombre@hospital.com)."
        else:
            nuevos = dict(datos)
            nuevos["nombre"] = nombre
            cursor.execute(
                "INSERT INTO solicitudes (tipo, empleado_id, correo_solicita, datos_nuevos, motivo, estado) "
                "VALUES ('datos', %s, %s, %s, %s, 'Pendiente')",
                (emp["id"], session.get("correo"), json.dumps(nuevos, ensure_ascii=False), motivo or None))
            conexion.commit()
            cursor.close()
            conexion.close()
            registrar("Solicitar cambio de datos", nombre)
            return redirect("/mi-expediente")
    cursor.close()
    conexion.close()
    return render_template("solicitar_datos.html", error=error, datos=datos)


@app.route("/solicitudes")
@solo_editor
def solicitudes():
    conexion = conectar()
    cursor = conexion.cursor(dictionary=True)
    cursor.execute(
        "SELECT s.id, s.tipo, s.correo_solicita, s.archivo_nombre, s.fecha_vencimiento, s.motivo, "
        "s.datos_nuevos, s.fecha_solicitud, e.nombre AS colaborador, d.documento FROM solicitudes s "
        "JOIN empleados e ON e.id = s.empleado_id LEFT JOIN documentos d ON d.id = s.documento_id "
        "WHERE s.estado = 'Pendiente' ORDER BY s.fecha_solicitud")
    filas = cursor.fetchall()
    cursor.close()
    conexion.close()
    for f in filas:
        f["datos"] = json.loads(f["datos_nuevos"]) if f["datos_nuevos"] else None
    return render_template("solicitudes.html", filas=filas)


@app.route("/solicitudes/<int:sol_id>/archivo")
@solo_editor
def solicitud_archivo(sol_id):
    conexion = conectar()
    cursor = conexion.cursor(dictionary=True)
    cursor.execute("SELECT archivo_nombre, contenido FROM solicitudes WHERE id = %s AND tipo = 'documento'", (sol_id,))
    fila = cursor.fetchone()
    cursor.close()
    conexion.close()
    if fila is None or fila["archivo_nombre"] is None:
        abort(404)
    return send_file(io.BytesIO(fila["contenido"]), as_attachment=True, download_name=fila["archivo_nombre"])


@app.route("/archivos/<int:archivo_id>/solicitar-eliminar", methods=["POST"])
@solo_profesional
def solicitar_eliminar_archivo(archivo_id):
    if not archivo_es_mio(archivo_id):
        abort(403)
    motivo = request.form.get("motivo", "").strip()[:255]
    conexion = conectar()
    cursor = conexion.cursor(dictionary=True)
    cursor.execute(
        "SELECT a.id, a.nombre_original, a.version, d.id AS documento_id, d.documento, d.empleado_id, e.nombre "
        "FROM archivos a JOIN documentos d ON d.id = a.documento_id "
        "JOIN empleados e ON e.id = d.empleado_id WHERE a.id = %s", (archivo_id,))
    archivo = cursor.fetchone()
    if archivo is None:
        cursor.close()
        conexion.close()
        abort(404)
    # Solo una petición pendiente por archivo
    cursor.execute("SELECT 1 AS ok FROM solicitudes WHERE tipo = 'eliminar' AND estado = 'Pendiente' "
                   "AND datos_nuevos LIKE %s", ('%"archivo_id": ' + str(archivo_id) + '%',))
    if cursor.fetchone() is None:
        cursor.execute(
            "INSERT INTO solicitudes (tipo, empleado_id, documento_id, correo_solicita, archivo_nombre, "
            "datos_nuevos, motivo, estado) VALUES ('eliminar', %s, %s, %s, %s, %s, %s, 'Pendiente')",
            (archivo["empleado_id"], archivo["documento_id"], session.get("correo"), archivo["nombre_original"],
             json.dumps({"archivo_id": archivo_id, "version": archivo["version"]}), motivo or None))
        conexion.commit()
        registrar("Solicitar eliminar archivo", archivo["nombre"] + ": " + archivo["documento"]
                  + " (versión " + str(archivo["version"]) + ")")
    cursor.close()
    conexion.close()
    return redirect("/mi-expediente")


@app.route("/solicitudes/<int:sol_id>/aprobar", methods=["POST"])
@solo_editor
def aprobar_solicitud(sol_id):
    conexion = conectar()
    cursor = conexion.cursor(dictionary=True)
    cursor.execute("SELECT * FROM solicitudes WHERE id = %s AND estado = 'Pendiente'", (sol_id,))
    sol = cursor.fetchone()
    if sol is None:
        cursor.close()
        conexion.close()
        abort(404)
    if sol["tipo"] == "documento":
        cursor.execute("SELECT documento FROM documentos WHERE id = %s", (sol["documento_id"],))
        tipo_doc = cursor.fetchone()["documento"]
        cursor.execute("SELECT MAX(version) AS ultima FROM archivos WHERE documento_id = %s", (sol["documento_id"],))
        ultima = cursor.fetchone()["ultima"]
        nueva = 1 if ultima is None else ultima + 1
        cursor.execute(
            "INSERT INTO archivos (documento_id, tipo_documento, nombre_original, version, fecha_vencimiento, contenido) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (sol["documento_id"], tipo_doc, sol["archivo_nombre"], nueva, sol["fecha_vencimiento"], sol["contenido"]))
        cursor.execute("UPDATE documentos SET estado = 'Completo' WHERE id = %s", (sol["documento_id"],))
        accion_detalle = tipo_doc + " (versión " + str(nueva) + ")"
    elif sol["tipo"] == "eliminar":
        datos_eliminar = json.loads(sol["datos_nuevos"])
        cursor.execute("DELETE FROM archivos WHERE id = %s", (datos_eliminar["archivo_id"],))
        cursor.execute("SELECT COUNT(*) AS n FROM archivos WHERE documento_id = %s", (sol["documento_id"],))
        if cursor.fetchone()["n"] == 0:
            cursor.execute("UPDATE documentos SET estado = 'Pendiente' WHERE id = %s", (sol["documento_id"],))
        accion_detalle = "eliminar versión " + str(datos_eliminar["version"]) + " de " + str(sol["archivo_nombre"])
    else:
        nuevos = json.loads(sol["datos_nuevos"])
        cursor.execute(
            "UPDATE empleados SET nombre = %s, primer_nombre = %s, segundo_nombre = %s, apellidos = %s, correo = %s "
            "WHERE id = %s",
            (nuevos["nombre"], nuevos["primer_nombre"], nuevos["segundo_nombre"] or None, nuevos["apellidos"],
             nuevos["correo"], sol["empleado_id"]))
        accion_detalle = "datos personales"
    cursor.execute("UPDATE solicitudes SET estado = 'Aprobada', fecha_resolucion = NOW() WHERE id = %s", (sol_id,))
    conexion.commit()
    cursor.close()
    conexion.close()
    registrar("Aprobar solicitud", accion_detalle)
    return redirect("/solicitudes")


@app.route("/solicitudes/<int:sol_id>/rechazar", methods=["POST"])
@solo_editor
def rechazar_solicitud(sol_id):
    respuesta = request.form.get("respuesta", "").strip()[:255] or "Sin motivo indicado"
    conexion = conectar()
    cursor = conexion.cursor()
    cursor.execute("UPDATE solicitudes SET estado = 'Rechazada', respuesta = %s, fecha_resolucion = NOW() "
                   "WHERE id = %s AND estado = 'Pendiente'", (respuesta, sol_id))
    conexion.commit()
    cursor.close()
    conexion.close()
    registrar("Rechazar solicitud", "Solicitud " + str(sol_id) + ": " + respuesta)
    return redirect("/solicitudes")


# ---------------------------------------------------------------
# Esquema de la base: se aplica solo al arrancar, sin borrar datos.
# Solo usa ALTER y CREATE IF NOT EXISTS (equivale a migracion_portal.sql
# y migracion_roles_solicitudes.sql). Así no hace falta correr SQL a mano en TiDB.
# ---------------------------------------------------------------
SQL_ROLES_SOLICITUDES = [
    "ALTER TABLE usuarios MODIFY rol VARCHAR(20) NOT NULL DEFAULT 'visor'",
    """CREATE TABLE IF NOT EXISTS solicitudes_acceso (
        id INT AUTO_INCREMENT PRIMARY KEY,
        nombre VARCHAR(120) NOT NULL,
        correo VARCHAR(120) NOT NULL,
        profesion VARCHAR(80) NULL,
        motivo VARCHAR(255) NOT NULL,
        estado VARCHAR(12) NOT NULL DEFAULT 'Pendiente',
        fecha_solicitud TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    ) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS solicitudes (
        id INT AUTO_INCREMENT PRIMARY KEY,
        tipo VARCHAR(12) NOT NULL DEFAULT 'documento',
        empleado_id INT NOT NULL,
        documento_id INT NULL,
        correo_solicita VARCHAR(120) NOT NULL,
        archivo_nombre VARCHAR(255) NULL,
        contenido LONGBLOB NULL,
        fecha_vencimiento DATE NULL,
        motivo VARCHAR(255) NULL,
        datos_nuevos TEXT NULL,
        estado VARCHAR(12) NOT NULL DEFAULT 'Pendiente',
        respuesta VARCHAR(255) NULL,
        fecha_solicitud TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        fecha_resolucion DATETIME NULL,
        FOREIGN KEY (empleado_id) REFERENCES empleados(id) ON DELETE CASCADE,
        FOREIGN KEY (documento_id) REFERENCES documentos(id) ON DELETE CASCADE
    ) ENGINE=InnoDB""",
]


def asegurar_esquema():
    try:
        conexion = conectar()
        cursor = conexion.cursor()
        cursor.execute(
            "SELECT COUNT(*) FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'usuarios' AND COLUMN_NAME = 'empleado_id'")
        if cursor.fetchone()[0] == 0:
            # TiDB no admite columna y llave foránea en la misma sentencia: van separadas
            cursor.execute("ALTER TABLE usuarios ADD COLUMN empleado_id INT NULL")
            cursor.execute(
                "ALTER TABLE usuarios ADD CONSTRAINT fk_usuario_empleado FOREIGN KEY (empleado_id) "
                "REFERENCES empleados(id) ON DELETE SET NULL")
            print("[BD] Migración portal aplicada (empleado_id)", flush=True)
        for sentencia in SQL_ROLES_SOLICITUDES:
            try:
                cursor.execute(sentencia)
            except mysql.connector.Error as error:
                # Una tabla que ya existe o un ajuste ya hecho no debe frenar el resto
                print(f"[BD] Sentencia omitida: {error}", flush=True)
        conexion.commit()
        cursor.close()
        conexion.close()
        print("[BD] Esquema verificado", flush=True)
    except Exception as error:
        # Si la base no responde, la app arranca igual y la pantalla de error avisa
        print(f"[BD] No se pudo verificar el esquema: {error}", flush=True)


asegurar_esquema()

if __name__ == "__main__":
    app.run(debug=True)
