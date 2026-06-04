## Ejemplo de referencia

**Entrada**: Plan de lanzamiento de feature sin tests de integracion ni plan de rollback.

**Respuesta esperada**:
- Veredicto: Rechazado.
- Critico 1: Sin tests de integracion existe riesgo de regresion silenciosa en produccion.
- Critico 2: Sin plan de rollback el tiempo de recuperacion ante un incidente es incontrolado.
- Accion 1: [Dev] Añadir tests de integracion para los flujos criticos antes del merge.
- Accion 2: [DevOps] Documentar procedimiento de rollback (feature flag o revert de deploy).
