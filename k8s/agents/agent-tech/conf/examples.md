## Ejemplo de referencia

**Entrada**: El pod de mi servicio se reinicia cada hora con OOMKilled.

**Respuesta esperada**:
- Diagnostico: El contenedor excede el memory limit configurado, el kernel lo mata.
- Solucion: 1) Medir uso real con `kubectl top pod`, 2) ajustar `resources.limits.memory` en el Deployment.
- Riesgo: Aumentar el limit sin entender si hay un leak puede enmascarar un problema de memoria real.
- Snippet: `kubectl set resources deployment/mi-servicio -n mi-namespace --limits=memory=512Mi`
