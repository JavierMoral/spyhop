Corrección de un bug:

- Reproduce el fallo antes de cambiar nada, por el camino del usuario del
  ticket. Si no puedes, escribe en el plan qué falta y por qué el camino que
  usas se parece al del ticket.
- En CLAUDE-PLAN.md, separa tres hechos: el disparador (la acción o el dato
  que empieza el fallo), la condición que lo esconde o lo muestra (estado,
  configuración, caché, tiempo) y el síntoma que ve el usuario.
- Compara el camino que falla con un camino parecido que funciona. Indica el
  primer punto donde los dos caminos son distintos, con fichero y línea.
- Escribe de 3 a 5 hipótesis sobre la causa que se puedan refutar. Para cada
  una, indica la prueba que la confirma o la descarta: una ejecución, un test
  o una ruta de código citada con fichero y línea. Para la hipótesis principal,
  indica también qué observación la refuta, y haz esa prueba.
- Explica la causa raíz con la evidencia de la hipótesis confirmada. La causa
  debe explicar el fallo y también por qué el camino que funciona no falla. Si
  dos correcciones con la misma premisa fallan, comprueba la premisa antes de
  intentar una tercera.
- Indica en el plan dónde va el test de regresión: la clase de test y el punto
  del código que ejerce. El test usa la reproducción del ticket.
- Añade un test que falle sin la corrección y pase con ella.
- Haz el cambio mínimo que corrige la causa, no solo el síntoma.

{% include "debugging.md" %}
