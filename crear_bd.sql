CREATE DATABASE IF NOT EXISTS hospital CHARACTER SET utf8mb4;
USE hospital;

-- Tarea 3: archivos se borra primero porque apunta a documentos 
DROP TABLE IF EXISTS archivos;
DROP TABLE IF EXISTS documentos;
DROP TABLE IF EXISTS empleados;
DROP TABLE IF EXISTS checklist;

-- Qué documentos exige cada perfil
CREATE TABLE checklist (
    id INT AUTO_INCREMENT PRIMARY KEY,
    perfil VARCHAR(20) NOT NULL,
    documento VARCHAR(40) NOT NULL
);

-- Tabla principal (padre)
CREATE TABLE empleados (
    id INT AUTO_INCREMENT PRIMARY KEY,
    nombre VARCHAR(60) NOT NULL,
    perfil VARCHAR(20) NOT NULL,
    fecha_ingreso DATE NOT NULL,
    correo VARCHAR(80) NOT NULL,
    -- Parte 2 (Fiorella): nombre dividido y DUI. "nombre" guarda el nombre completo ya armado
    primer_nombre VARCHAR(50) NULL,
    segundo_nombre VARCHAR(50) NULL,
    apellidos VARCHAR(100) NULL,
    dui VARCHAR(10) NULL UNIQUE
);

-- Tabla relacionada (hija): cada documento pertenece a un empleado
CREATE TABLE documentos (
    id INT AUTO_INCREMENT PRIMARY KEY,
    empleado_id INT NOT NULL,
    documento VARCHAR(40) NOT NULL,
    estado VARCHAR(10) NOT NULL,
    FOREIGN KEY (empleado_id) REFERENCES empleados(id) ON DELETE CASCADE
);

INSERT INTO checklist (perfil, documento) VALUES
('administrativo', 'DUI'),
('administrativo', 'Título'),
('administrativo', 'Antecedentes Penal'),
('administrativo', 'Solvencia PNP'),
('medico', 'DUI'),
('medico', 'Título'),
('medico', 'Antecedentes Penal'),
('medico', 'Solvencia PNP'),
('medico', 'Colegiatura médica'),
('medico', 'Especialidad'),
('enfermeria', 'DUI'),
('enfermeria', 'Título'),
('enfermeria', 'Antecedentes Penal'),
('enfermeria', 'Solvencia PNP'),
('enfermeria', 'Junta de Vigilancia'),
-- Parte 2 (Fiorella): documentos personales para todo el personal
('administrativo', 'Pasaporte'),
('administrativo', 'Partida de nacimiento'),
('medico', 'Pasaporte'),
('medico', 'Partida de nacimiento'),
('enfermeria', 'Pasaporte'),
('enfermeria', 'Partida de nacimiento');

INSERT INTO empleados (nombre, perfil, fecha_ingreso, correo, primer_nombre, segundo_nombre, apellidos, dui) VALUES
('Ana Lucía López', 'administrativo', '2022-03-15', 'ana@hospital.com', 'Ana', 'Lucía', 'López', '01234567-8'),
('Carlos Martínez', 'medico', '2021-07-01', 'carlos@hospital.com', 'Carlos', NULL, 'Martínez', '02345678-9'),
('Maria José Hernández', 'enfermeria', '2023-01-10', 'maria@hospital.com', 'Maria', 'José', 'Hernández', '03456789-0'),
('Luis Ramírez', 'administrativo', '2024-05-20', 'luis@hospital.com', 'Luis', NULL, 'Ramírez', '04567890-1'),
('Sofia Elena Castro', 'medico', '2020-11-02', 'sofia@hospital.com', 'Sofia', 'Elena', 'Castro', '05678901-2');

INSERT INTO documentos (empleado_id, documento, estado) VALUES
(1, 'DUI', 'Completo'),
(1, 'Título', 'Completo'),
(1, 'Antecedentes Penal', 'Completo'),
(1, 'Solvencia PNP', 'Completo'),
(2, 'DUI', 'Completo'),
(2, 'Título', 'Completo'),
(2, 'Antecedentes Penal', 'Completo'),
(2, 'Solvencia PNP', 'Pendiente'),
(2, 'Colegiatura médica', 'Completo'),
(2, 'Especialidad', 'Pendiente'),
(3, 'DUI', 'Completo'),
(3, 'Título', 'Completo'),
(3, 'Antecedentes Penal', 'Completo'),
(3, 'Solvencia PNP', 'Completo'),
(3, 'Junta de Vigilancia', 'Completo'),
(4, 'DUI', 'Completo'),
(4, 'Título', 'Pendiente'),
(4, 'Antecedentes Penal', 'Pendiente'),
(4, 'Solvencia PNP', 'Pendiente'),
(5, 'DUI', 'Completo'),
(5, 'Título', 'Completo'),
(5, 'Antecedentes Penal', 'Completo'),
(5, 'Solvencia PNP', 'Completo'),
(5, 'Colegiatura médica', 'Completo'),
(5, 'Especialidad', 'Completo');

-- Parte 2 (Fiorella): Pasaporte y Partida de nacimiento en Pendiente para los empleados de ejemplo
INSERT INTO documentos (empleado_id, documento, estado)
SELECT e.id, c.documento, 'Pendiente'
FROM empleados e JOIN checklist c ON c.perfil = e.perfil
WHERE c.documento IN ('Pasaporte', 'Partida de nacimiento');

-- Tarea 3: archivos subidos (PDF, Word o imagen del Título), con versiones 
CREATE TABLE archivos ( 
id INT AUTO_INCREMENT PRIMARY KEY, 
documento_id INT NOT NULL,
tipo_documento VARCHAR(100) NOT NULL, 
nombre_original VARCHAR(255) NOT NULL, 
version INT NOT NULL, 
fecha_vencimiento DATE NULL, 
contenido LONGBLOB NOT NULL, 
fecha_subida TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
UNIQUE (documento_id, version), 
FOREIGN KEY (documento_id) REFERENCES documentos(id) ON DELETE CASCADE 
) ENGINE=InnoDB;

-- Parte 2 (Mariana): roles y bitácora
-- usuarios guarda el correo, el rol (editor o visor) y la contraseña ya cifrada (hash).
-- IF NOT EXISTS: así, volver a importar este archivo NO borra a los usuarios.
CREATE TABLE IF NOT EXISTS usuarios (
    id INT AUTO_INCREMENT PRIMARY KEY,
    correo VARCHAR(120) NOT NULL UNIQUE,
    nombre VARCHAR(100) NOT NULL,
    rol VARCHAR(20) NOT NULL DEFAULT 'visor',
    contrasena_hash VARCHAR(255) NULL,
    empleado_id INT NULL,
    CONSTRAINT fk_usuario_empleado FOREIGN KEY (empleado_id) REFERENCES empleados(id) ON DELETE SET NULL
);

-- bitácora: quién hizo qué y cuándo
CREATE TABLE IF NOT EXISTS bitacora (
    id INT AUTO_INCREMENT PRIMARY KEY,
    fecha DATETIME DEFAULT CURRENT_TIMESTAMP,
    usuario VARCHAR(120),
    accion VARCHAR(50),
    detalle VARCHAR(255)
);
-- OJO: los usuarios con su hash NO se suben a GitHub (el repositorio es público).
-- Cada persona los inserta en phpMyAdmin con su propio hash.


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
