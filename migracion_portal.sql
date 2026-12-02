-- Migración para el portal de inicio de sesión (guía 8.2 y 5.2).
-- Ejecutar UNA sola vez en la base hospital (XAMPP y TiDB). No borra datos.
-- ADD COLUMN no admite IF NOT EXISTS en MySQL: si sale "Duplicate column", ya está aplicado.
ALTER TABLE usuarios ADD COLUMN empleado_id INT NULL,
    ADD CONSTRAINT fk_usuario_empleado FOREIGN KEY (empleado_id)
    REFERENCES empleados(id) ON DELETE SET NULL;
