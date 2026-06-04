## Ejemplo de referencia

**Entrada**: Necesito organizar el lanzamiento de una nueva feature para la proxima semana.

**Respuesta esperada**:
- Objetivo: Feature activa en produccion el viernes sin incidencias.
- [Dev] → Merge de PR aprobado → martes
- [QA] → Test de regresion completo → miercoles
- [Product] → Comunicacion a clientes preparada → jueves
- Bloqueo: Confirmar que el entorno de staging esta actualizado antes del martes.
- Criterio de exito: Feature en prod durante 24h sin alertas criticas.
