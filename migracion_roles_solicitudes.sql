-- Migración 2: roles profesional, solicitudes de cambio y solicitudes de acceso (guía 5.2 y 8.5-8.6).
-- Ejecutar UNA vez después de migracion_portal.sql, en XAMPP y en TiDB. No borra datos.
ALTER TABLE usuarios MODIFY rol VARCHAR(20) NOT NULL DEFAULT 'visor';

CREATE TABLE IF NOT EXISTS solicitudes_acceso (
    id INT AUTO_INCREMENT PRIMARY KEY,
    nombre VARCHAR(120) NOT NULL,
    correo VARCHAR(120) NOT NULL,
    profesion VARCHAR(80) NULL,
    motivo VARCHAR(255) NOT NULL,
    estado VARCHAR(12) NOT NULL DEFAULT 'Pendiente',
    fecha_solicitud TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS solicitudes (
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
) ENGINE=InnoDB;
